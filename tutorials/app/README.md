# Filming the mobile app

`record-app.mjs` films the Air Sports Live Tracking mobile app (Android) on an emulator on this machine, for tutorial and
advertisement videos. Everything is local: the debug build of the app is pointed at the development site
(`http://localhost:8002`) and signed in as the tutorial account ("Ace Demo"); positions go to the local Traccar. Nothing is
sent to production. Fictional seeded names only.

```
node app/record-app.mjs up              # boot (headless), install the debug APK, give it the address and token, clean the status bar
node app/record-app.mjs clip home live  # scenarios: home (home, my-flights, preflight), live (live-timer, flight-recorded)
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
`run-as`, so it survives a restart): `apiBase`, `token` (sent as `Authorization: Token <token>`), `email`, `traccarUrl`. The
`release` source set has a no-op `DebugSeam`; the cleartext exception (`localhost`, `127.0.0.1`, `10.0.2.2` only) is a debug
manifest overlay. The token is fetched at run time from `manage.py tutorial_account --json --api-token --app-tracking`
(development only) and is never stored here. Web-view screens (live map, declaration page) still go to production and are not
filmed; they sign in with a Firebase token.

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
