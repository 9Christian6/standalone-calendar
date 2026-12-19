import datetime as dt
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json
import xml.etree.ElementTree as ET
from icalendar import Calendar, Event

spec = importlib.util.spec_from_file_location('exporter', Path(__file__).with_name('export.py'))
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


class MergeTests(unittest.TestCase):
    def test_completed_empty_run_writes_calendar_and_complete_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'raw'; folder.mkdir(); (folder / 'helper-build').mkdir()
            output = Path(tmp) / 'empty.ics'
            args = ['export.py', '--resume', str(folder), '--start-date', '2026-06-29',
                    '--end-date', '2026-07-05', '--output', str(output), '--legacy-screen-reader']
            def adb(*args): return 'List of devices attached\nphone\tdevice\n' if args == ('devices',) else ''
            with patch.object(exporter.sys, 'argv', args), patch.object(exporter, 'adb', adb), \
                    patch.object(exporter, 'resume_helper'), patch.object(exporter, 'pull'), \
                    patch.object(exporter, 'collect'):
                exporter.main()
            self.assertEqual(json.loads((folder / 'export-status.json').read_text())['status'], 'complete')
            self.assertEqual(len(Calendar.from_ical(output.read_bytes()).walk('VEVENT')), 0)

    def test_partial_run_writes_incomplete_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'raw'; folder.mkdir(); (folder / 'helper-build').mkdir()
            output = Path(tmp) / 'partial.ics'
            args = ['export.py', '--resume', str(folder), '--start-date', '2026-06-29',
                    '--end-date', '2026-07-05', '--output', str(output), '--legacy-screen-reader']
            def adb(*args): return 'List of devices attached\nphone\tdevice\n' if args == ('devices',) else ''
            with patch.object(exporter.sys, 'argv', args), patch.object(exporter, 'adb', adb), \
                    patch.object(exporter, 'resume_helper'), patch.object(exporter, 'pull'), \
                    patch.object(exporter, 'collect', side_effect=RuntimeError('test failure')):
                with self.assertRaises(RuntimeError): exporter.main()
            status = json.loads((folder / 'export-status.json').read_text())
            self.assertEqual(status['status'], 'incomplete')
            self.assertIn('test failure', status['reason'])
            self.assertFalse(output.exists())

    def test_relocates_swapped_overlapping_event_only_when_unique(self):
        root = ET.Element('hierarchy')
        for i, day in enumerate(('Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su')):
            x = 79 + 143 * i
            ET.SubElement(root, 'node', {'text': f'{day} {i + 1}', 'bounds': f'[{x},332][{x+140},392]'})
        old = '[412,1654][456,1865]'
        moved = '[459,1654][502,1865]'
        ET.SubElement(root, 'node', {'package': 'biz.codespark.xcalendarapp', 'text': 'target', 'long-clickable': 'true', 'bounds': moved})
        self.assertEqual(exporter.resolve_event(root, 'target', old)[0].get('bounds'), moved)
        ET.SubElement(root, 'node', {'package': 'biz.codespark.xcalendarapp', 'text': 'target', 'long-clickable': 'true', 'bounds': '[365,1654][409,1865]'})
        self.assertEqual(exporter.resolve_event(root, 'target', old), [])

    def test_equal_events_prefer_non_magenta_and_keep_other_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'raw'; folder.mkdir()
            def write(name, uid, title, color):
                calendar = Calendar(); calendar.add('version', '2.0')
                event = Event(); event.add('uid', uid); event.add('summary', title)
                event.add('dtstart', dt.date(2026, 8, 1)); event.add('color', color)
                calendar.add_component(event); (folder / name).write_bytes(calendar.to_ical())
            write('a.ics', 'old', 'same', '#ff00ff')
            write('b.ics', 'new', 'same', '#eec14b')
            write('c.ics', 'distinct', 'different', '#ff00ff')
            output = Path(tmp) / 'combined.ics'
            exporter.merge(folder, output, dt.date(2026, 1, 1), dt.date(2026, 12, 31))
            events = Calendar.from_ical(output.read_bytes()).walk('VEVENT')
            self.assertEqual(len(events), 2)
            self.assertEqual(str(next(x for x in events if str(x['SUMMARY']) == 'same')['COLOR']), '#eec14b')
            self.assertEqual(len(list(folder.glob('*.ics'))), 3)

    def test_recurring_exception_follows_selected_series_uid(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'raw'; folder.mkdir()
            for i, (uid, color) in enumerate((('old', '#ff00ff'), ('new', '#eec14b'))):
                calendar = Calendar(); calendar.add('version', '2.0')
                event = Event(); event.add('uid', uid); event.add('summary', 'series')
                event.add('dtstart', dt.date(2025, 1, 1)); event.add('rrule', {'freq': 'weekly'}); event.add('color', color)
                calendar.add_component(event); (folder / f'{i}.ics').write_bytes(calendar.to_ical())
            calendar = Calendar(); calendar.add('version', '2.0')
            exception = Event(); exception.add('uid', 'old'); exception.add('summary', 'changed')
            exception.add('recurrence-id', dt.date(2026, 1, 7)); exception.add('dtstart', dt.date(2026, 1, 8))
            calendar.add_component(exception); (folder / 'exception.ics').write_bytes(calendar.to_ical())
            output = Path(tmp) / 'combined.ics'
            exporter.merge(folder, output, dt.date(2026, 1, 1), dt.date(2026, 12, 31))
            events = Calendar.from_ical(output.read_bytes()).walk('VEVENT')
            self.assertEqual(len(events), 2)
            self.assertEqual({str(event['UID']) for event in events}, {'new'})
            self.assertTrue(any(event.get('RRULE') for event in events))
            self.assertTrue(any(event.get('RECURRENCE-ID') for event in events))


if __name__ == '__main__':
    unittest.main()
