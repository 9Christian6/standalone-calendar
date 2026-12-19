# Standalone calendar interface

This project adds a calendar interface to the RustiCal CalDAV server. The web interface lives in `web/` and the server hosts the built files at `/calendar/`. RustiCal remains licensed under the repository's AGPL license.

Build the interface and server with Node.js, npm and Rust installed:

```sh
cd web
npm ci
npm run build
cd ..
cargo build --release --locked
```

Create a RustiCal configuration and user using the upstream [installation guide](docs/installation/index.md). Set the SQLite database path to a private directory outside the repository. Start the server with `target/release/rustical -c /path/to/config.toml serve`, then open `http://127.0.0.1:4000/calendar/` and sign in using a RustiCal app token. The calendar interface uses the same CalDAV account as other clients.

The production server serves the `web/dist` directory from this checkout, so keep the checkout and its built web assets available while the server is running. Rebuild the web interface after changes to its source.

The interface supports viewing events in month, week and day views, creating and editing timed and all-day events and recurring series, calendar settings and iCalendar exports. All-day event end dates are inclusive in the editor. Recurring events can be edited individually, from the selected occurrence onward, across a date range, or as an entire series. Deletion removes the entire series. Existing complex recurrence rules are preserved unless replaced. Some changes to series with exceptions, and occurrence edits for events whose time zone definition is unavailable, must be made in a CalDAV client. Date ranges are limited to 5,000 occurrences. Changes to this and following occurrences use iCalendar THISANDFUTURE exceptions; some clients and the server’s recurrence-expansion reports may not apply them. Newly created recurring series use floating local times. Repetition can end on a date or after a number of occurrences. A production setup for other devices should use HTTPS as described in the RustiCal installation guide.

The sidebar month preview navigates the main calendar, highlights the focused week and marks days containing events from enabled calendars. Search checks titles, locations and descriptions in enabled calendars; recurring series appear once at their first occurrence. Drag across a timed area to create an event, or drag and resize a timed event to change it. For recurring events, choose which occurrences to update. Changes are saved to CalDAV and rejected if another client has changed the event.

Display settings can optionally use iCalendar event `COLOR` properties. Events without a supported color use the theme color. Color changes also carry OneCalendar’s event category ID, using the closest color from its modern palette; the exact chosen color remains available in the web interface. Use “Sync existing event colors to OneCalendar” in display settings to add category IDs to previously colored events in enabled calendars. Existing OneCalendar categories are preserved.

Undo and redo in the top bar cover event creation, editing, movement, resizing and deletion from this browser. The browser stores event snapshots locally, with a rolling limit of 10 MiB across accounts; older changes are removed first. History is local to this browser and is removed when its site data is cleared. Calendar settings and calendar creation or renaming are not included. Undo and redo use event version checks and may fail if the server forbids deletion or another client changed an event.

The event options menu can start a desktop countdown to the selected occurrence using `~/Bin/timer.py`. The timer runs on the computer hosting RustiCal, shows in Polybar, and uses the event title as its alert message. The server process needs access to that script and the user’s desktop session.

## OneCalendar on Android

With OneCalendar 10.110.7, a large first sync can leave recent events missing even after the sync indicator disappears. In testing, each **Menu → Sync** fetched one page of up to 100 changes. Pages follow the server's change history, so a partially loaded calendar can have gaps on any date.

Keep the account enabled and the server reachable. If using Tailscale, keep both devices connected. Run **Sync** again after each transfer finishes and check for a recently created event in the same calendar. Each run resumes from the saved sync token. Removing and adding the account again can restart the download.

RustiCal sends the continuation token and a 507 status on the calendar URL inside a successful 207 response, as specified by [RFC 6578 §3.6](https://www.rfc-editor.org/rfc/rfc6578.html#section-3.6). This version of OneCalendar skips the calendar URL before checking that status. It saves the token but waits for another sync to request the next page. A large backlog of edits can have the same effect.
