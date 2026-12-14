# Connect OneCalendar to the desktop calendar

These instructions add the desktop calendar as a CalDAV account in OneCalendar on Android. The desktop server already contains events recovered from a desktop calendar cache. The existing OneCalendar account may contain newer events that have not yet been recovered.

Adding the new account connects OneCalendar to the desktop calendar. It does not copy events from the existing phone account into that calendar. Keep the existing account on the phone while those events are being recovered.

## 1. Start the calendar on the desktop

1. Turn on the desktop and connect the phone to the same home network.
2. Open **Standalone Calendar** from the application launcher, or run:

   ```sh
   ~/Bin/Calendar.sh
   ```

3. If the desktop calendar asks for a username and app token, use `christian` and display the desktop token in a terminal:

   ```sh
   cat ~/Opt/standalone-calendar/data/token-desktop.txt
   ```

The calendar service normally starts when you log in. The desktop must be running and connected to the network while the phone syncs.

## 2. Get the phone app token

On the desktop, run:

```sh
cat ~/Opt/standalone-calendar/data/token-phone.txt
```

Use the output as the password for the new CalDAV account. The phone and desktop have separate app tokens. Keep the token private.

## 3. Add the desktop calendar in OneCalendar

1. Open OneCalendar on the phone and open the menu at the top left.
2. Choose **Accounts**, tap **+**, and select **CalDAV**.
3. Enter the following settings:
   - Username: `christian`
   - Password: the phone app token from step 2
   - Server URL: `http://192.168.178.59:4000/caldav/principal/christian/recovered-2250e733/`
4. Open **Advanced** and set **Server URL Type** to **Fully qualified URL**.
5. If OneCalendar says only HTTPS is allowed, enable HTTP connections in OneCalendar's security settings and try again. This server currently uses unencrypted HTTP, so the token and calendar data are sent unencrypted over the local network.
6. Save the account and select the calendar if prompted. Keep the existing account in place.

The address above is the desktop's current local address. If it changes, find the current address with `ip -4 addr show`, then replace `192.168.178.59` in the URL with the address of the desktop's home-network connection. OneCalendar also documents the account setup and advanced URL option in its [CalDAV setup guide](https://www.onecalendar.nl/support/faq/add-caldav-calendar-on-android).

## 4. Check synchronization

1. In OneCalendar, create a clearly named test event and choose the **new CalDAV calendar** as its calendar.
2. Refresh the desktop calendar and check that the event appears.
3. Create a second test event on the desktop and check that it appears in the new calendar on the phone. Refresh OneCalendar or allow time for its next sync if necessary.

Choose the new calendar when creating future events that should appear on both devices. Standard CalDAV synchronization propagates edits as well as additions. This installation currently blocks event deletion requests to protect the calendar while OneCalendar synchronization is being checked. A deletion attempt may therefore produce an error in the client.

## 5. Recover events from the old phone account

The existing phone account and the new CalDAV account remain separate. A current `.ics` export from the phone's existing calendar can be compared with the desktop calendar before missing events are added. Keep both the existing account and its data until that comparison is complete. The previously retrieved phone export is from 2024, and the recovered desktop caches may not contain the latest phone events.

If OneCalendar or the calendar storage it uses can export the current calendar, save the `.ics` file to the phone's `Download` folder and make it available through the phone's FTP share. The export should be backed up and compared by event ID and recurrence instance before adding missing events. Events with conflicting versions need review.
