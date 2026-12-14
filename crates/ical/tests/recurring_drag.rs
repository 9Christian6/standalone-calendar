use rustical_ical::CalendarObject;

#[test]
fn recurring_override_survives_server_import() {
    let input = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\nBEGIN:VEVENT\r\nUID:drag-test\r\nDTSTAMP:20260101T000000Z\r\nDTSTART:20260101T100000Z\r\nDTEND:20260101T110000Z\r\nRRULE:FREQ=DAILY;COUNT=5\r\nSUMMARY:Test\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:drag-test\r\nDTSTAMP:20260101T000000Z\r\nRECURRENCE-ID:20260102T100000Z\r\nDTSTART:20260102T120000Z\r\nDTEND:20260102T130000Z\r\nSUMMARY:Test\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";
    let object = CalendarObject::import(input, None).expect("server accepts detached event");
    let saved = object.get_ics();
    assert!(saved.contains("RECURRENCE-ID:20260102T100000Z"));
    assert!(saved.contains("DTSTART:20260102T120000Z"));
}

#[test]
fn recurring_override_preserves_named_time_zone() {
    let input = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\nBEGIN:VEVENT\r\nUID:drag-zoned\r\nDTSTAMP:20260101T000000Z\r\nDTSTART;TZID=Europe/Berlin:20260101T110000\r\nDTEND;TZID=Europe/Berlin:20260101T120000\r\nRRULE:FREQ=DAILY;COUNT=5\r\nSUMMARY:Test\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:drag-zoned\r\nDTSTAMP:20260101T000000Z\r\nRECURRENCE-ID;TZID=Europe/Berlin:20260102T110000\r\nDTSTART;TZID=Europe/Berlin:20260102T130000\r\nDTEND;TZID=Europe/Berlin:20260102T140000\r\nSUMMARY:Test\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";
    let object = CalendarObject::import(
        input,
        Some(caldata::parser::ParserOptions { rfc7809: true }),
    )
    .expect("server accepts detached event with IANA time zone");
    let saved = object.get_ics();
    assert!(saved.contains("RECURRENCE-ID;TZID=Europe/Berlin:20260102T110000"));
    assert!(saved.contains("DTSTART;TZID=Europe/Berlin:20260102T130000"));
}

#[test]
fn recurring_override_preserves_floating_dates_and_edited_summary() {
    let input = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\nBEGIN:VEVENT\r\nUID:drag-floating\r\nDTSTAMP:20260101T000000Z\r\nDTSTART:20260101T100000\r\nDTEND:20260101T110000\r\nRRULE:FREQ=DAILY;COUNT=5\r\nSUMMARY:Original\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:drag-floating\r\nDTSTAMP:20260101T000000Z\r\nRECURRENCE-ID:20260102T100000\r\nDTSTART:20260102T120000\r\nDTEND:20260102T130000\r\nSUMMARY:Changed\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";
    let object =
        CalendarObject::import(input, None).expect("server accepts detached floating event");
    let saved = object.get_ics();
    assert!(saved.contains("RECURRENCE-ID:20260102T100000"), "{saved}");
    assert!(saved.contains("DTSTART:20260102T120000"), "{saved}");
    assert!(saved.contains("SUMMARY:Changed"), "{saved}");
}

#[test]
fn onecalendar_color_metadata_survives_server_import() {
    let input = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\nBEGIN:VEVENT\r\nUID:color-test\r\nDTSTAMP:20260101T000000Z\r\nDTSTART:20260101T100000Z\r\nDTEND:20260101T110000Z\r\nSUMMARY:Test\r\nCOLOR:#e25d33\r\nX-ONECAL-CATEGORYID:107\r\nX-RUSTICAL-ONECAL-CATEGORYID:107\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";
    let object = CalendarObject::import(input, None).expect("server accepts event color metadata");
    let saved = object.get_ics();
    assert!(saved.contains("COLOR:#e25d33"));
    assert!(saved.contains("X-ONECAL-CATEGORYID:107"));
    assert!(saved.contains("X-RUSTICAL-ONECAL-CATEGORYID:107"));
}
