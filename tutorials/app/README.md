# Filming the mobile app

`record-app.mjs` films the Air Sports Live Tracking mobile app (Android) on an emulator on this machine, for tutorial and
advertisement videos. Everything is local: the debug build of the app is pointed at the development site
(`http://localhost:8002`) and signed in as the tutorial account ("Ace Demo"); positions go to the local Traccar. Nothing is
sent to production. Fictional seeded names only.

```
node app/record-app.mjs up              # boot (headless), install the debug APK, give it the address and token, clean the status bar
node app/record-app.mjs clip home live  # scenarios: home (home, my-flights, preflight), live (live-timer, flight-recorded), fly-today (open-today, register)
node app/record-app.mjs sheet           # contact sheet of the stills
node app/record-app.mjs down            # adb emu kill; checks that no emulator process is left
node app/record-app.mjs all             # all of it
```
Also `seed [--ahead M] [--past N]`, `play <file.gpx>`, `shot <name>`, `tap "<text>"`. Output: `out/app/<clip>.mp4` (H.264,
1080x2400, no sound), `out/app/stills/`, `out/app/contact-sheet.png`, `out/app/shots/`. Run `node app/record-app.mjs` for every
parameter (`--avd`, `--apk`, `--build`, `--owner`, `--contest`, `--task`, `--night yes`, `--clock HHMM`, `--seconds`, ...; or the same
names as environment variables). Needs: Docker containers `tracker_daphne` and `tracker_processor` running, Android SDK with the
`emulator` and a system image (`sdkmanager "emulator" "system-images;android-35;google_apis;x86_64"`), `ffmpeg`, Node.

## The debug switch (in the app repository, branch `debug-local-server`)
`androidApp/src/debug/.../DebugSeam.kt` reads `files/debug-server.json` in the app's private storage (pushed by `up` with
`run-as`, so it survives a restart): `apiBase`, `token` (sent as `Authorization: Token <token>`), `email`, `traccarUrl`, and for the web views `webBase` and `cookies` (the account's Django session and CSRF cookies from `tutorial_account --json`: the Android web view sets them and loads its pages from `webBase`, no Firebase login). The
`release` source set has a no-op `DebugSeam`; the cleartext exception (`localhost`, `127.0.0.1`, `10.0.2.2` only) is a debug
manifest overlay. The token is fetched at run time from `manage.py tutorial_account --json --api-token --app-tracking`
(development only) and is never stored here. The web-view screens (booking page, declaration, live map) open on the local site as the account.

## fly-today (a pilot finds a local club flight and books it)
`clip fly-today` seeds the club flight (`tutorial_app_flights --open-club-flight --as-pilot`, nothing booked: the club contest is public and the account is an ordinary pilot of it, not its organiser; `--organiser` on the recorder gives the old view, where the account owns the contest), gives the phone a position near the club, films
`app-open-today.mp4` (Home, "Register today", the list narrowed to the club by typing its name) and `app-register.mp4` (the whole booking: list,
the site's booking page in the web view, "Book start time", Home with the flight, its flight order "being made", then "ready"; about a minute).
A cold emulator may show "System UI isn't responding" over the app: `freshApp` answers Wait. Needs the Celery worker (the flight order). The booked flight is removed by the next run. Record in daytime: the task's name ("Monday morning navigation") and the times follow the clock. `app-register` also taps "Download flight order" once it is ready (the phone opens its browser: keep the clip to 0.5 s after the tap). Every tap is logged to `out/app/<clip>.taps.json`; `node app/cut-clip.mjs app/cuts/fly-today-find.json` and `fly-today-register.json` cut the ad's two phone files from it (the list of real contests is covered below the search box until the club's name is typed).

## declare-today (a pilot books a task that asks for a declaration)
`clip declare` seeds the club's 2.A3 contract navigation task (`tutorial_app_flights --open-club-flight --as-pilot --task-type contract_navigation`), then films ONE new file, `app-declare.mp4` (about 100 s; `app-register.mp4` is never overwritten): "Register today", the list narrowed to the club, the booking page, "Book start time", then the declaration page of the booking in the web view (the website's `/declaration/<id>?booking=1`): "Add a point", the points in both lanes, the period T typed into the two fields, "Save declaration", the flight order being made and ready, "Done", and Home with "Declaration complete" and "Edit declaration". The web content's buttons are tapped by position (1080x2400, page scrolled to the top: the positions are in the scenario and follow from the seeded task's five points; re-check them with shots after a change of the page). The unfiltered "Register today" list shows real contests from about 5.5 s to 13.5 s of the file: `app/cuts/sign-up-declaration-app.json` never includes that stretch. Record in daytime (the booking time is one hour ahead of the phone's frozen clock).

## own-flight (a pilot's whole flight, one recording)
`clip own-flight` seeds a flight that is on now (as `live`) and records ONE file, `app-own-flight.mp4` (about 80 s): Home, a tap on Pre-flight and the checks, back to Home, the press of the play button, the battery advice (Later), the Timer page waiting for the first gate and counting down to it, the stop button and its confirmation. The status bar's clock is set when the recording starts and stays, so cuts of this one file never show the clock jumping (cuts of several recordings did: 16:03 and 16:13). `app/cuts/own-test-task-app.json` cuts the tutorial's clip from it. The taps' times in `app-own-flight.taps.json` are the script's clock: on the file they land about 1.0 s later (measured on this recording from the frame where the page changes; `offset` in a cut spec), not the 0.2 s of the older note.

## What happens
* Seeding: `manage.py tutorial_app_flights` gives the account flights in "Precision navigation" of its own contest "Starmoen Club Day" (made by the command, never the demonstration contest "Starmoen Open"; a run also removes what older versions put into "Starmoen Open"): two over and
  scored, one ahead (`home`: 45 minutes ahead) or on now (`live`: took off 3 minutes ago, its GPX starts about a minute later).
* `up` registers the account's tracking device in Traccar through the `tracker_processor` container (the site's own container
  cannot log in to Traccar on this machine).
* `live`: taps play, plays the flight's GPX into the emulator's GPS in real time (`feed-gpx.mjs`, `adb emu geo fix`: the server
  scores against the clock, so the times must line up), waits for the server to know the next gate, then records the Timer page's
  gate countdown. A run takes about 2 minutes.
* adb: this script uses adb server port 15037 (`--adb-port`), because on this machine something else listens on 5037 and
  never answers. Do not pipe `adb start-server` into another command.

## Known limits
* The screen recorder's file ended before the "Flight recorded" dialog with the score; that dialog is kept as a still
  (`stills/app-flight-recorded-end.png`).
* The status bar clock is frozen at the time `up` or the clip started (the flights are real-time), Wi-Fi full, battery full; the
  emulator's own "3G" cannot be restyled so the mobile signal is hidden.
* Pre-flight shows two items to look at (battery saver, permissions kept) that are emulator artefacts.

## Using a clip in an advertisement
Copy the clip into `public/media/` (it is small) and use a `video` scene with `frame: "phone"` (see the README's "Advertisements"); `ads/pilot-teaser.ts` uses `app-live-timer.mp4` from `from: 6.2` (the countdown to gate SP, then the seconds off).
