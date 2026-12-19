#!/home/christian/Opt/PythonEnvs/myVirtualEnv/bin/python
"""Recover locally shared OneCalendar events. See README.md before use."""
import argparse
import base64
import copy
import colorsys
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET

try:
    from icalendar import Calendar
    from PIL import Image
except ImportError:
    sys.exit('Install the Python package icalendar, or use the configured virtual environment.')

HERE = Path(__file__).resolve().parent
PACKAGE = 'local.calendar.recovery'
REMOTE = f'/sdcard/Android/data/{PACKAGE}/files'
SDK = Path(os.environ.get('ANDROID_HOME', str(Path.home() / 'Android/Sdk')))
SCREEN_READER = None


def run(*args, capture=True):
    p = subprocess.run([str(x) for x in args], text=True, capture_output=capture)
    if p.returncode:
        raise RuntimeError(f'{args[0]} failed: {(p.stderr or p.stdout or "").strip()}')
    return p.stdout if capture else ''


def adb(*args):
    return run('adb', *args)


def build_and_install(work):
    if not (SDK / 'build-tools').is_dir():
        raise RuntimeError(f'Android SDK not found at {SDK}; set ANDROID_HOME')
    versions = sorted((p for p in (SDK / 'build-tools').iterdir() if p.is_dir()), reverse=True)
    platforms = sorted((p for p in (SDK / 'platforms').glob('android-*') if (p / 'android.jar').exists()), reverse=True)
    if not versions or not platforms:
        raise RuntimeError('Android SDK build tools and platform are required')
    bt, jar = versions[0], platforms[0] / 'android.jar'
    android = HERE / 'android'
    classes, dex = work / 'classes', work / 'dex'
    classes.mkdir(exist_ok=True); dex.mkdir(exist_ok=True)
    run('javac', '-source', '8', '-target', '8', '-classpath', jar, '-d', classes,
        android / 'src/local/calendar/recovery/ReceiveActivity.java')
    run('jar', 'cf', work / 'classes.jar', '-C', classes, '.')
    run(bt / 'd8', '--min-api', '26', '--output', dex, work / 'classes.jar')
    run(bt / 'aapt', 'package', '-f', '-M', android / 'AndroidManifest.xml', '-I', jar, '-F', work / 'unsigned.apk')
    # Python's zipfile appends the single generated dex without external dependencies.
    import zipfile
    with zipfile.ZipFile(work / 'unsigned.apk', 'a') as z:
        z.write(dex / 'classes.dex', 'classes.dex')
    run(bt / 'zipalign', '-f', '4', work / 'unsigned.apk', work / 'aligned.apk')
    key = work / 'temporary.jks'
    if not key.exists():
        run('keytool', '-genkeypair', '-keystore', key, '-storepass', 'temporary123', '-keypass', 'temporary123',
            '-alias', 'recovery', '-dname', 'CN=Local Calendar Recovery', '-keyalg', 'RSA', '-validity', '3650')
    run(bt / 'apksigner', 'sign', '--ks', key, '--ks-pass', 'pass:temporary123', '--key-pass', 'pass:temporary123',
        '--out', work / 'recovery.apk', work / 'aligned.apk')
    installed = adb('shell', 'pm', 'list', 'packages', PACKAGE)
    if f'package:{PACKAGE}' in installed:
        raise RuntimeError('Calendar recovery helper is already installed. Preserve its data and uninstall it manually before starting a new run.')
    adb('install', work / 'recovery.apk')


def resume_helper(work):
    apk = work / 'recovery.apk'
    if not apk.is_file(): raise RuntimeError('The original helper APK is missing from the raw folder; cannot safely resume.')
    installed = adb('shell', 'pm', 'list', 'packages', PACKAGE)
    if f'package:{PACKAGE}' not in installed:
        adb('install', apk)
        return
    paths = [line.removeprefix('package:').strip() for line in adb('shell', 'pm', 'path', PACKAGE).splitlines() if line.startswith('package:')]
    if len(paths) != 1: raise RuntimeError('Could not identify the installed recovery helper; stopping safely.')
    with tempfile.TemporaryDirectory() as temp:
        existing = Path(temp) / 'installed.apk'
        adb('pull', paths[0], existing)
        if hashlib.sha256(existing.read_bytes()).digest() != hashlib.sha256(apk.read_bytes()).digest():
            raise RuntimeError('The installed recovery helper differs from this export’s helper; keep its data and investigate before resuming.')


class FastScreenReader:
    def __init__(self, work):
        work = Path(tempfile.mkdtemp(prefix='fast-reader-', dir=work))
        platforms = sorted((p for p in (SDK / 'platforms').glob('android-*')
                            if (p / 'android.jar').exists() and (p / 'uiautomator.jar').exists()
                            and (p / 'optional/android.test.base.jar').exists()), reverse=True)
        versions = sorted((p for p in (SDK / 'build-tools').iterdir() if p.is_dir()), reverse=True)
        if not platforms or not versions: raise RuntimeError('Android UI automation SDK libraries are missing')
        platform, bt = platforms[0], versions[0]
        source = HERE / 'android/fast/src'
        classes, dex = work / 'fast-classes', work / 'fast-dex'
        classes.mkdir(); dex.mkdir()
        classpath = os.pathsep.join(str(p) for p in (platform / 'android.jar', platform / 'uiautomator.jar', platform / 'optional/android.test.base.jar'))
        run('javac', '-source', '8', '-target', '8', '-classpath', classpath, '-d', classes,
            source / 'android/test/RepetitiveTest.java', source / 'local/calendar/fast/FastAgent.java')
        run('jar', 'cf', work / 'fast-classes.jar', '-C', classes, '.')
        run(bt / 'd8', '--min-api', '26', '--output', dex, work / 'fast-classes.jar')
        run('jar', 'cf', work / 'fast-agent.jar', '-C', dex, 'classes.dex')
        token = secrets.token_hex(8)
        self.remote = '/data/local/tmp/calendar-fast-' + token + '.jar'
        self.snapshot = 'calendar-fast-' + token + '.xml'
        self.proc = None
        self.lines = queue.Queue()
        try:
            adb('shell', 'mkdir', '-p', '/data/local/tmp/local/tmp')
            adb('push', work / 'fast-agent.jar', self.remote)
            self.proc = subprocess.Popen(['adb', 'shell', 'uiautomator', 'runtest', self.remote,
                                          '-c', 'local.calendar.fast.FastAgent', '-e', 'snapshot', self.snapshot],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         text=True, bufsize=1)
            threading.Thread(target=self._read_lines, daemon=True).start()
            self._read_until('FAST_AGENT_READY')
        except Exception:
            self.close()
            raise

    def _read_lines(self):
        for line in self.proc.stdout:
            self.lines.put(line.rstrip('\r\n'))
        self.lines.put(None)

    def _read_until(self, prefix):
        deadline = time.monotonic() + 15
        while True:
            try: line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty: raise RuntimeError('Fast screen reader timed out')
            if line is None: raise RuntimeError('Fast screen reader stopped unexpectedly')
            if line.startswith('FAST_AGENT_ERROR:'): raise RuntimeError(line)
            if line.startswith(prefix): return line
            if time.monotonic() >= deadline: raise RuntimeError('Fast screen reader timed out')

    def dump(self):
        if self.proc.poll() is not None: raise RuntimeError('Fast screen reader stopped unexpectedly')
        self.proc.stdin.write('dump\n'); self.proc.stdin.flush()
        line = self._read_until('FAST_AGENT_XML:')
        try: return ET.fromstring(base64.b64decode(line.split(':', 1)[1], validate=True))
        except (ValueError, ET.ParseError) as e: raise RuntimeError('Invalid phone screen data') from e

    def close(self):
        if self.proc:
            try:
                if self.proc.poll() is None:
                    self.proc.stdin.write('quit\n'); self.proc.stdin.flush()
                    self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
            self.proc = None
        try: adb('shell', 'rm', '-f', self.remote, '/data/local/tmp/local/tmp/' + self.snapshot)
        except (RuntimeError, OSError): print('Could not remove temporary phone automation files.', file=sys.stderr)


def dump():
    if SCREEN_READER is not None:
        return SCREEN_READER.dump()
    output = adb('exec-out', 'uiautomator', 'dump', '/dev/tty')
    start, end = output.find('<?xml'), output.rfind('</hierarchy>')
    if start < 0 or end < 0:
        raise RuntimeError('Could not read the phone screen; unlock the phone and keep OneCalendar open.')
    return ET.fromstring(output[start:end + len('</hierarchy>')])


def center(node):
    m = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
    if not m: raise RuntimeError('Invalid screen bounds')
    x1, y1, x2, y2 = map(int, m.groups())
    if x2 <= x1 or y2 <= y1: raise RuntimeError('Invalid screen bounds')
    return ((x1+x2)//2, (y1+y2)//2)


def resolve_event(root, label, bounds):
    entries = [n for n in root.iter('node') if n.get('package') == 'biz.codespark.xcalendarapp'
               and n.get('long-clickable') == 'true' and n.get('text') == label]
    exact = [n for n in entries if n.get('bounds') == bounds]
    if len(exact) == 1: return exact
    original = ET.Element('node', {'bounds': bounds})
    x, y = center(original)
    headers = [n for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', ''))]
    if len(headers) != 7: return []
    def day(node):
        value = center(node)[0]
        return min(range(7), key=lambda i: abs(center(headers[i])[0] - value))
    target_day = day(original)
    nearby = [n for n in entries if day(n) == target_day and abs(center(n)[1] - y) <= 20]
    return nearby if len(nearby) == 1 else []


def sync_banner_covers(root, node):
    parents = {child: parent for parent in root.iter() for child in parent}
    banner_text = next((n for n in root.iter('node') if n.get('resource-id', '').endswith(':id/snackbar_text')), None)
    if banner_text is None: return False
    container = parents.get(parents.get(banner_text), parents.get(banner_text))
    if container is None: return True
    match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', container.get('bounds', ''))
    if not match: return True
    x1, y1, x2, y2 = map(int, match.groups())
    x, y = center(node)
    return x1 <= x < x2 and y1 <= y < y2


def tap(node):
    x, y = center(node)
    adb('shell', 'input', 'tap', str(x), str(y))
    time.sleep(0.3)


def wait_screen(predicate, what, timeout=8):
    deadline = time.monotonic() + timeout
    while True:
        root = dump()
        if predicate(root): return root
        if time.monotonic() >= deadline: raise RuntimeError(f'Timed out waiting for {what}. No further actions taken.')
        time.sleep(0.3)


def only(nodes, what):
    nodes = list(nodes)
    if len(nodes) != 1: raise RuntimeError(f'Expected one {what}, found {len(nodes)}. Stopping without changing calendar data.')
    return nodes[0]


def event_title(root):
    node = only((n for n in root.iter('node') if n.get('resource-id', '').endswith(':id/txtSubject')), 'event editor')
    return node.get('text', '')


def screen_crop(bounds):
    match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', bounds)
    if not match: raise RuntimeError('Invalid event bounds for color capture')
    p = subprocess.run(['adb', 'exec-out', 'screencap', '-p'], capture_output=True)
    if p.returncode: raise RuntimeError('Could not capture event color')
    with Image.open(io.BytesIO(p.stdout)) as screenshot:
        return screenshot.crop(tuple(map(int, match.groups()))).copy()


def swatch_color(image):
    image = image.convert('RGB')
    w, h = image.size
    x, y = round(w * .35), round(h * .5)
    if w < 20 or h < 20: return None
    pixels = {image.getpixel((x + dx, y + dy)) for dx in range(-2, 3) for dy in range(-2, 3)}
    if len(pixels) != 1: return None
    rgb = pixels.pop()
    if rgb == image.getpixel((round(w * .1), y)): return None
    return '#%02x%02x%02x' % rgb


def clear_sync_banner(root, node, header):
    for attempt in range(4):
        menu = {n.get('text') for n in root.iter('node')}
        if 'Add appointment' in menu and 'Add task' in menu:
            adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
            root = wait_screen(lambda r: any(n.get('resource-id', '').endswith(':id/txtContentSubTitle') for n in r.iter('node')),
                               'the calendar after closing the menu')
        current = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
        if current != header: raise RuntimeError('The displayed week changed while clearing the sync message.')
        if not sync_banner_covers(root, node): return root
        actions = [n for n in root.iter('node') if n.get('resource-id', '').endswith(':id/snackbar_action') and n.get('text') == 'VIEW']
        if len(actions) != 1: raise RuntimeError('Cannot safely clear the sync message.')
        tap(actions[0])
        try:
            root = wait_screen(lambda r: any(n.get('text') in ('Sync error details', 'Add appointment') for n in r.iter('node')) or
                               (not sync_banner_covers(r, node) and any(n.get('resource-id', '').endswith(':id/txtContentSubTitle') for n in r.iter('node'))),
                               'the sync message to clear', timeout=2.5)
        except RuntimeError as error:
            if not str(error).startswith('Timed out waiting for the sync message to clear'): raise
            root = dump()
            continue
        if any(n.get('text') == 'Sync error details' for n in root.iter('node')):
            adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
            root = wait_screen(lambda r: any(n.get('resource-id', '').endswith(':id/txtContentSubTitle') for n in r.iter('node')),
                               'the calendar after closing sync details')
        if any(n.get('text') == 'Add appointment' for n in root.iter('node')):
            continue
        current = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
        if current != header: raise RuntimeError('The displayed week changed while clearing the sync message.')
    if sync_banner_covers(root, node): raise RuntimeError('The sync message is still covering this event; stopping safely.')
    return root


def share_event(label, bounds, folder, root, capture_colors=False):
    header = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
    color_image = None
    for attempt in range(3):
        def matching(r):
            return resolve_event(r, label, bounds)
        if len(matching(root)) != 1:
            root = wait_screen(lambda r: len(matching(r)) == 1 and tuple(n.get('text') for n in r.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', ''))) == header,
                               'the same calendar entry to become visible', timeout=8)
        node = only(matching(root), 'calendar event')
        bounds = node.get('bounds')
        if sync_banner_covers(root, node):
            print('Sync message is covering this event; opening its details to clear it.', flush=True)
            root = clear_sync_banner(root, node, header)
            current_header = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
            if current_header != header: raise RuntimeError('The displayed week changed while waiting for the sync message.')
            node = only((n for n in root.iter('node') if n.get('long-clickable') == 'true' and n.get('text') == label and n.get('bounds') == bounds), 'calendar event')
        if capture_colors and color_image is None: color_image = screen_crop(bounds)
        tap(node)
        try:
            root = wait_screen(lambda r: any(n.get('text') == 'Open series' or n.get('resource-id', '').endswith(':id/txtSubject') for n in r.iter('node')), 'the event editor', timeout=2.5)
            break
        except RuntimeError as error:
            if not str(error).startswith('Timed out waiting for the event editor') or attempt == 2: raise
            root = dump()
            current_header = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
            matches = [n for n in root.iter('node') if n.get('long-clickable') == 'true' and n.get('text') == label and n.get('bounds') == bounds]
            if current_header != header or len(matches) != 1: raise RuntimeError('The calendar changed while opening an event; stopping safely.') from error
            print('Event did not open; retrying the same entry.', flush=True)
            time.sleep(0.5)
    series = [n for n in root.iter('node') if n.get('text') == 'Open series']
    if series:
        for attempt in range(3):
            tap(only(series, 'Open series option'))
            try:
                root = wait_screen(lambda r: any(n.get('resource-id', '').endswith(':id/txtSubject') for n in r.iter('node')), 'the series editor', timeout=2.5)
                break
            except RuntimeError as error:
                if not str(error).startswith('Timed out waiting for the series editor') or attempt == 2: raise
                root = dump()
                series = [n for n in root.iter('node') if n.get('text') == 'Open series']
                if len(series) != 1: raise RuntimeError('Recurring-event prompt changed; stopping safely.') from error
                print('Series did not open; retrying the same option.', flush=True)
                time.sleep(0.5)
    title = event_title(root)
    # On a narrow week view the visible title may be ellipsized; reject mismatches.
    if not title or (label.rstrip('…') not in title and title not in label):
        raise RuntimeError('Opened event does not match the visible event. Stopping.')
    if capture_colors:
        swatch = only((n for n in root.iter('node') if n.get('resource-id', '').endswith(':id/btnCategoryColor')), 'color selector')
        swatch_image = screen_crop(swatch.get('bounds', ''))
        detected_color = swatch_color(swatch_image)
    previous = subprocess.run(['adb', 'shell', 'cat', REMOTE + '/last.txt'], text=True, capture_output=True).stdout.strip()
    for attempt in range(3):
        tap(only((n for n in root.iter('node') if n.get('resource-id', '').endswith(':id/btnMore')), 'More button'))
        try:
            root = wait_screen(lambda r: any(n.get('text') == 'Share' for n in r.iter('node')), 'the Share menu', timeout=2.5)
            break
        except RuntimeError as error:
            if not str(error).startswith('Timed out waiting for the Share menu') or attempt == 2: raise
            root = dump()
            subject = [n.get('text') for n in root.iter('node') if n.get('resource-id', '').endswith(':id/txtSubject')]
            if subject != [title]: raise RuntimeError('The event editor changed while opening its menu; stopping safely.') from error
            print('Share menu did not open; retrying.', flush=True)
            time.sleep(0.5)
    tap(only((n for n in root.iter('node') if n.get('text') == 'Share'), 'Share option'))
    root = wait_screen(lambda r: any(n.get('package') == 'com.android.intentresolver' for n in r.iter('node')), 'the Android share chooser')
    # Android can move the targets during the chooser's opening animation.
    time.sleep(0.6)
    root = dump()
    candidates = [n for n in root.iter('node') if n.get('text') == 'Calendar recovery']
    if not candidates:
        adb('shell', 'input', 'swipe', '500', '2050', '500', '800', '500')
        root = wait_screen(lambda r: any(n.get('text') == 'Calendar recovery' for n in r.iter('node')), 'the local recovery helper')
        candidates = [n for n in root.iter('node') if n.get('text') == 'Calendar recovery']
    if not candidates: raise RuntimeError('Recovery helper not visible in share chooser; stop and inspect the phone.')
    tap(candidates[-1])
    deadline = time.monotonic() + 8
    next_retry = time.monotonic() + 1.5
    retries = 0
    while True:
        marker = subprocess.run(['adb', 'shell', 'cat', REMOTE + '/last.txt'], text=True, capture_output=True).stdout.strip()
        if marker != previous and re.fullmatch(r'[0-9a-f]{64},\d+', marker): break
        if time.monotonic() >= deadline: raise RuntimeError('The helper did not confirm this share; stopping.')
        if time.monotonic() >= next_retry and retries < 2:
            chooser = dump()
            targets = [n for n in chooser.iter('node') if n.get('package') == 'com.android.intentresolver' and n.get('text') == 'Calendar recovery']
            if targets:
                print('Share chooser did not open the helper; retrying the local target.', flush=True)
                tap(targets[-1])
                retries += 1
            next_retry = time.monotonic() + 1.5
        time.sleep(0.1)
    digest, timestamp = marker.split(',')
    if capture_colors:
        colors = folder / 'color-samples'
        colors.mkdir(mode=0o700, exist_ok=True)
        sample = colors / f'{digest}-{timestamp}.png'
        fd = os.open(sample, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f: color_image.save(f, format='PNG')
        swatch_path = colors / f'{digest}-{timestamp}-swatch.png'
        fd = os.open(swatch_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f: swatch_image.save(f, format='PNG')
        if detected_color:
            color_file = folder / 'detected-colors.json'
            detected = json.loads(color_file.read_text()) if color_file.exists() else {}
            detected.setdefault(digest, [])
            if detected_color not in detected[digest]: detected[digest].append(detected_color)
            fd = os.open(color_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f: json.dump(detected, f, indent=2)
        else:
            print('Could not confidently identify one event color; sample retained for review.', file=sys.stderr)
    # The helper finishes and OneCalendar returns to its calendar. Never tap Done or Delete.
    root = wait_screen(lambda r: any(n.get('resource-id', '').endswith(':id/txtContentSubTitle') for n in r.iter('node')) and not any(n.get('resource-id', '').endswith(':id/btnMore') for n in r.iter('node')), 'the calendar view')
    current_header = tuple(n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', '')))
    if current_header != header: raise RuntimeError('The displayed week changed after sharing; stopping safely.')
    return digest, root


def write_progress(folder, progress):
    temporary = folder / 'export-status.json.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream: json.dump(progress, stream, indent=2)
    os.replace(temporary, folder / 'export-status.json')


def visible_hours(root):
    hours = set()
    for node in root.iter('node'):
        value = node.get('text', '')
        if (node.get('class') == 'android.widget.TextView' and node.get('bounds', '').startswith('[0,')
                and re.fullmatch(r'\d{1,2}', value) and int(value) <= 23):
            hours.add(int(value))
    return hours


def all_day_entries(root):
    scrolls = [n for n in root.iter('node') if n.get('class') == 'android.widget.ScrollView']
    if len(scrolls) < 2: raise RuntimeError('Cannot identify the all-day event area; stopping safely.')
    scrolls.sort(key=lambda n: center(n)[1])
    return list(dict.fromkeys((n.get('text'), n.get('bounds')) for n in scrolls[0].iter('node')
                              if n.get('long-clickable') == 'true' and n.get('text') and n.get('bounds')))


def collect(start, end, folder, capture_colors=False, progress=None):
    print('In OneCalendar select the WEEK view and make sure the original Nextcloud calendar is visible,')
    print(f'and navigate to the week containing {start.isoformat()}. Keep the phone unlocked.')
    input('Press Enter after positioning the phone (Ctrl-C to cancel): ')
    week = start - dt.timedelta(days=start.weekday())
    while week <= end:
        if progress is not None:
            progress.update(week=str(week), part=1, entry=0, entries_in_part=0)
            write_progress(folder, progress)
        # Show early hours first; the week view is vertically scrollable.
        adb('shell', 'input', 'swipe', '35', '750', '35', '2200', '500')
        # All-day entries have a separate, independently scrolling area.
        adb('shell', 'input', 'swipe', '35', '410', '35', '560', '400')
        time.sleep(0.5)
        root = dump()
        headers = [n.get('text') for n in root.iter('node') if re.fullmatch(r'(Mo|Tu|We|Th|Fr|Sa|Su) \d{1,2}', n.get('text', ''))]
        expected = [f'{day} {(week + dt.timedelta(days=i)).day}' for i, day in enumerate(('Mo','Tu','We','Th','Fr','Sa','Su'))]
        if headers[:7] != expected:
            raise RuntimeError(f'Week header does not match expected week of {week}. No further actions taken.')
        def share_entries(root, candidates, part):
            print(f'Week {week}, {part}: {len(candidates)} visible event entries', flush=True)
            if progress is not None:
                progress.update(part=part, entry=0, entries_in_part=len(candidates))
                write_progress(folder, progress)
            for index, (label, bounds) in enumerate(candidates, 1):
                digest, root = share_event(label, bounds, folder, root, capture_colors)
                pull_one(folder, digest)
                if progress is not None:
                    progress.update(entry=index, entries_shared=progress['entries_shared'] + 1)
                    write_progress(folder, progress)
                print(f'  Shared entry {index}/{len(candidates)}', flush=True)
            return root

        for page in range(2):
            if page:
                adb('shell', 'input', 'swipe', '35', '2000', '35', '800', '500')
                time.sleep(0.5)
                root = dump()
            expected_hour = 0 if page == 0 else 23
            if expected_hour not in visible_hours(root):
                raise RuntimeError(f'Could not verify that hour {expected_hour} is visible for week {week}; stopping to avoid missing events.')
            candidates = [(n.get('text'), n.get('bounds')) for n in root.iter('node')
                          if n.get('package') == 'biz.codespark.xcalendarapp' and n.get('long-clickable') == 'true'
                          and n.get('text') and n.get('bounds')]
            candidates = list(dict.fromkeys(candidates))
            root = share_entries(root, candidates, f'timed view {page + 1}/2')
        # Check for additional all-day rows hidden inside their own scroll view.
        for all_day_page in range(20):
            before = all_day_entries(root)
            adb('shell', 'input', 'swipe', '35', '555', '35', '410', '400')
            time.sleep(0.3)
            after_root = dump()
            after = all_day_entries(after_root)
            if after == before: break
            root = share_entries(after_root, after, f'all-day view {all_day_page + 2}')
        else:
            raise RuntimeError('The all-day list did not reach its end; stopping to avoid missing events.')
        if progress is not None:
            progress['weeks_completed'] += 1
            write_progress(folder, progress)
        week += dt.timedelta(days=7)
        if week <= end:
            adb('shell', 'input', 'swipe', '900', '1200', '180', '1200', '500')
            time.sleep(0.8)
    pull(folder)


def pull_one(folder, digest):
    target = folder / (digest + '.ics')
    if target.exists(): return
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'shared.ics'
        adb('pull', REMOTE + '/' + digest + '.ics', source)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError('The shared file did not match its recorded checksum.')
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as out: out.write(data)


def pull(folder):
    # Pull to a fresh temporary directory: adb pull to an existing directory nests paths.
    with tempfile.TemporaryDirectory() as tmp:
        p = subprocess.run(['adb', 'pull', REMOTE + '/.', tmp], text=True, capture_output=True)
        if p.returncode:
            if 'No such file' in p.stderr: return
            raise RuntimeError('Unable to retrieve shared files: ' + p.stderr.strip())
        for source in Path(tmp).rglob('*.ics'):
            data = source.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            target = folder / (digest + '.ics')
            if not target.exists():
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as out: out.write(data)


def event_data(event):
    normalized = copy.deepcopy(event)
    for name in ('UID', 'DTSTAMP', 'CREATED', 'LAST-MODIFIED', 'SEQUENCE', 'COLOR', 'X-APPLE-CALENDAR-COLOR'):
        if name in normalized: del normalized[name]
    return normalized.to_ical()


def color_rank(event, default_color):
    value = str(event.get('COLOR', ''))
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', value): return 0
    rgb = tuple(int(value[i:i+2], 16) / 255 for i in (1, 3, 5))
    if default_color == 'magenta':
        hue, saturation, brightness = colorsys.rgb_to_hsv(*rgb)
        is_default = saturation >= .40 and brightness >= .25 and abs(hue - 5 / 6) <= .075
    else:
        default = tuple(int(default_color[i:i+2], 16) / 255 for i in (1, 3, 5))
        is_default = max(abs(a - b) for a, b in zip(rgb, default)) <= 16 / 255
    return 1 if is_default else 2


def merge(folder, output, start, end, color_map=None, default_color='magenta'):
    result = Calendar(); result.add('prodid', '-//Local OneCalendar recovery//EN'); result.add('version', '2.0')
    components, zones, conflicts, excluded = {}, {}, 0, 0
    color_map = dict(color_map or {})
    detected_path = folder / 'detected-colors.json'
    if detected_path.exists():
        detected = json.loads(detected_path.read_text())
        for digest, candidates in detected.items():
            if len(candidates) == 1: color_map.setdefault(digest, candidates[0])
            else: print(f'Conflicting color samples for {digest}; review the saved swatches.', file=sys.stderr)
    for path in sorted(folder.glob('*.ics')):
        calendar = Calendar.from_ical(path.read_bytes())
        for obj in calendar.subcomponents:
            if obj.name == 'VTIMEZONE':
                key = str(obj.get('TZID', ''))
                if key in zones and zones[key].to_ical() != obj.to_ical():
                    raise RuntimeError('Conflicting timezone definitions; original files have been retained.')
                zones[key] = obj
            elif obj.name == 'VEVENT':
                color = color_map.get(path.stem)
                if color:
                    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                        raise RuntimeError(f'Invalid color for {path.name}: expected #RRGGBB')
                    obj['COLOR'] = color
                uid = str(obj.get('UID', ''))
                if not uid: raise RuntimeError(f'Event without UID in {path.name}; original files retained.')
                begin = obj.decoded('DTSTART', None)
                finish = obj.decoded('DTEND', begin)
                day = finish.date() if isinstance(finish, dt.datetime) else finish
                first = begin.date() if isinstance(begin, dt.datetime) else begin
                if ((day and day < start) or (first and first > end)) and not any(k in obj for k in ('RRULE', 'RDATE', 'RECURRENCE-ID')):
                    excluded += 1; continue
                key = (uid, str(obj.get('RECURRENCE-ID', '')))
                fingerprint = event_data(obj)
                if key in components:
                    if components[key][0] != fingerprint: conflicts += 1
                    elif color_rank(obj, default_color) > color_rank(components[key][1], default_color):
                        components[key] = (fingerprint, obj)
                else: components[key] = (fingerprint, obj)
    # Event IDs and bookkeeping timestamps can differ between account copies. Group
    # only when every remaining property, including recurrence and alarms, matches.
    groups = {}
    for fingerprint, obj in components.values():
        groups.setdefault(fingerprint, []).append(obj)
    selected, uid_map, merged = [], {}, 0
    for group in groups.values():
        chosen = max(group, key=lambda event: color_rank(event, default_color))
        selected.append(chosen)
        merged += len(group) - 1
        if 'RECURRENCE-ID' not in chosen:
            for event in group: uid_map[str(event['UID'])] = str(chosen['UID'])
    for obj in zones.values(): result.add_component(obj)
    for obj in selected:
        if 'RECURRENCE-ID' in obj and str(obj['UID']) in uid_map:
            obj['UID'] = uid_map[str(obj['UID'])]
        result.add_component(obj)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f: f.write(result.to_ical())
    print(f'Wrote {len(selected)} event components to {output}.')
    print(f'Merged {merged} copies with equal event data; {conflicts} differing shares with the same event ID need review; {excluded} non-recurring shares outside the date range excluded.')
    print('Raw event files are retained in', folder)
    print('Recurring series are retained even if their first occurrence predates the start date.')
    return len(selected)


def main():
    global SCREEN_READER
    parser = argparse.ArgumentParser(description='Collect OneCalendar event shares into an ICS file (experimental).')
    parser.add_argument('--start-date', required=True, type=dt.date.fromisoformat, help='First date, YYYY-MM-DD')
    parser.add_argument('--end-date', type=dt.date.fromisoformat, default=dt.date.today(), help='Last date, YYYY-MM-DD (default: today)')
    parser.add_argument('--output', type=Path, required=True, help='New output ICS path; will not overwrite')
    parser.add_argument('--color-map', type=Path, help='JSON map of raw file SHA-256 to reviewed #RRGGBB color')
    parser.add_argument('--capture-colors', action='store_true', help='Capture color swatches (slower)')
    parser.add_argument('--legacy-screen-reader', action='store_true', help='Use the slower standard Android screen reader if the fast reader is incompatible')
    parser.add_argument('--default-color', default='magenta', help='Default color: magenta (including similar shades), or a #RRGGBB value')
    parser.add_argument('--merge-only', type=Path, help='Merge an existing raw folder without accessing the phone')
    parser.add_argument('--resume', type=Path, help='Continue collecting into an existing .ics.raw folder')
    args = parser.parse_args()
    if args.default_color != 'magenta' and not re.fullmatch(r'#[0-9a-fA-F]{6}', args.default_color): parser.error('default-color must be magenta or #RRGGBB')
    if args.end_date < args.start_date: parser.error('end date must be on or after start date')
    if args.resume and args.merge_only: parser.error('--resume and --merge-only cannot be combined')
    if args.output.exists(): parser.error('output already exists')
    args.output = args.output.expanduser().absolute()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    colors = json.loads(args.color_map.read_text()) if args.color_map else {}
    if not isinstance(colors, dict): parser.error('color map must be a JSON object')
    if args.merge_only:
        if not args.merge_only.is_dir(): parser.error('merge-only must name an existing raw folder')
        merge(args.merge_only, args.output, args.start_date, args.end_date, colors, args.default_color)
        return
    folder = args.resume.expanduser().absolute() if args.resume else args.output.with_name(args.output.name + '.raw')
    if args.resume:
        if not folder.is_dir(): parser.error('resume must name an existing raw folder')
        work = folder / 'helper-build'
        if not work.is_dir(): parser.error('resume folder is missing helper-build')
    else:
        folder.mkdir(mode=0o700, exist_ok=False)
        work = folder / 'helper-build'; work.mkdir(mode=0o700)
    progress = {'status': 'running', 'start_date': str(args.start_date), 'end_date': str(args.end_date),
                'output': str(args.output), 'weeks_completed': 0, 'entries_shared': 0}
    write_progress(folder, progress)
    try:
        devices = [line for line in adb('devices').splitlines()[1:] if line.endswith('\tdevice')]
        if len(devices) != 1: raise RuntimeError('Connect exactly one authorized Android device with USB debugging enabled.')
        if args.resume: resume_helper(work)
        else: build_and_install(work)
        if not args.legacy_screen_reader:
            SCREEN_READER = FastScreenReader(work)
        collect(args.start_date, args.end_date, folder, args.capture_colors, progress)
        progress['status'] = 'collected'
    except BaseException as error:
        progress.update(status='incomplete', reason=f'{type(error).__name__}: {error}')
        raise
    finally:
        if SCREEN_READER is not None:
            SCREEN_READER.close()
            SCREEN_READER = None
        # Preserve whatever has already been received, including after an interruption.
        try: pull(folder)
        except Exception as e: print('Could not pull latest shares:', e, file=sys.stderr)
        try:
            if any(folder.glob('*.ics')) or progress['status'] == 'collected':
                progress['output_components'] = merge(folder, args.output, args.start_date, args.end_date, colors, args.default_color)
            else:
                print('No events were collected; no output ICS was created.', file=sys.stderr)
            if progress['status'] == 'collected': progress['status'] = 'complete'
        except Exception as error:
            progress.update(status='incomplete', reason=f'{type(error).__name__}: {error}')
            raise
        finally:
            write_progress(folder, progress)
            if progress['status'] != 'complete':
                print('EXPORT INCOMPLETE: the requested date range was not fully scanned. See export-status.json in the raw folder.', file=sys.stderr)
            else:
                print(f'Export finished scanning {progress["weeks_completed"]} weeks; see export-status.json for details.')
        print('If installed, the local helper remains on the phone so its data is not deleted. See README for cleanup.')

if __name__ == '__main__':
    try: main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        print('Stopped:', e, file=sys.stderr); sys.exit(1)
