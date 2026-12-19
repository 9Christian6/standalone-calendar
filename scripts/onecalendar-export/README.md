# OneCalendar event recovery

This experimental tool uses Android accessibility and OneCalendar's **Share** action to collect individual events into an ICS file. It does not modify or delete phone calendar events. It has been tested on this Pixel 6a with a timed event, a recurring series, its color swatch, and the week navigation controls, but a complete multi-week export has not yet been verified. In particular, overlapping events, hidden all-day entries, edited recurrence occurrences or recurrence exceptions might be missed or incompletely shared. Keep the original account and compare the results before relying on them.

The phone must be connected by USB with USB debugging authorized and remain unlocked, with OneCalendar open in its English week view. The default fast mode uses a short-lived adb UI automation process to read controls programmatically; it does not take screenshots. It still shares one event at a time because OneCalendar keeps its database private. The script assumes the observed 1080 × 2400 layout and stops when expected controls or week headers do not match. It builds and installs a small offline Android share receiver that requests no network permission. It requires the Android SDK build tools, Java, and Python packages `icalendar` and Pillow. The script uses the configured local Python environment by default.

1. In OneCalendar, navigate to the **week containing the start date**, in the correct year. Leave the phone unlocked and the week view visible. If both accounts are visible, their matching events will be considered for merging; do not remove either account.
2. In a terminal run, for example:

   ```sh
   cd ~/Opt/standalone-calendar/rustical
   scripts/onecalendar-export/export.py --start-date 2026-07-01 --end-date 2026-12-31 --output ~/Documents/onecalendar-recovered.ics
   ```

   Press Enter when prompted. Keep the phone unlocked and do not interact with it during the run. The script opens and shares events individually. In a small test on this phone, two events took about 3 seconds each; actual speed varies and repeated occurrences can take longer. If the fast reader fails on a different Android version, add `--legacy-screen-reader` to use the slower reader. The end date defaults to today. For each week the script checks that early and late hours are visible and separately scrolls the all-day list. Progress lines report shares, which can include repeated views of the same event. Use a new output name for every run: the script will not overwrite a file. The start and end weeks are fully visited, while non-recurring events outside the requested dates are excluded. Recurring entries are retained even if their first occurrence predates the start date.
3. The `.ics.raw` directory next to the output holds the original shared files, and, when color capture is enabled, the detected color values and cropped color samples. This directory is private to your user. The script writes collected data even when interrupted. Check `export-status.json` in the raw folder: `complete` means the script scanned the requested range; `incomplete` records where and why it stopped. A completed scan still does not guarantee every event was accessible through the phone view. Check the console for errors, especially any differing versions with the same event ID. The raw files are retained for review; nothing is imported to the desktop calendar automatically.
4. For speed, color capture is disabled by default; OneCalendar's shared ICS lacks a color field, so these exports will generally have no event colors. To capture colors, add `--capture-colors`. The script then samples the editor's displayed swatch and writes a `COLOR` property to the combined ICS. If the swatch cannot be recognized, it saves a sample instead of guessing. Display support depends on the destination calendar; the desktop app may not currently display per-event `COLOR` values.
5. The script merges events only when their other iCalendar data matches, ignoring UID, color and bookkeeping timestamps. When colors were captured or provided, if matched copies have different colors it treats shades near magenta as the default and prefers a non-magenta color. Without colors, that preference cannot be applied. The retained raw files permit manual review. If the default is different, supply `--default-color '#RRGGBB'`. If the same UID has differing event data, the first is included, the discrepancy is reported, and both originals remain in the raw directory.
6. If needed, review the swatch images and create a JSON file mapping each raw ICS file's SHA-256 filename (without `.ics`) to a corrected hex color, e.g. `{ "<64-character-file-name>": "#ff8800" }`. To rebuild without using the phone:

   ```sh
   scripts/onecalendar-export/export.py --start-date 2026-07-01 --end-date 2026-12-31 --merge-only ~/Documents/onecalendar-recovered.ics.raw --color-map ~/Documents/colors.json --output ~/Documents/onecalendar-reviewed.ics
   ```

   A color in this file overrides an automatically detected value. A merge-only run can also be used without `--color-map`.
7. If the run stops, keep the `.ics.raw` directory and the helper on the phone. Return OneCalendar to the week containing the start date and run again using `--resume`, the same date range and a **new output file name**:

   ```sh
   scripts/onecalendar-export/export.py --start-date 2026-07-01 --end-date 2026-12-31 --resume ~/Documents/onecalendar-recovered.ics.raw --output ~/Documents/onecalendar-recovered-resumed.ics
   ```

   Resuming restarts scanning at the supplied start date; it does not remember the last position. Existing raw shares are retained and duplicate events are merged. The program checks that the installed helper matches the original saved build before using it. If necessary, it installs that same build. The original combined file remains unchanged.
8. The helper is deliberately left installed so Android does not delete its collected data. Once all raw files have been verified on the computer, remove it with `adb uninstall local.calendar.recovery`. Uninstalling deletes the helper's phone-side copies; it does not affect OneCalendar.
