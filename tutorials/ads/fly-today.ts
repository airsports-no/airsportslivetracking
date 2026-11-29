import { defineAd } from "../src/shared/ad";

// A teaser for pilots (about 25 s, social media, music, no narration): "Where do you want to fly today?"
// One idea: a pilot finds a local club flight that is open today in the app, books it, gets the flight order and flies. It does not ask for
// a sign-up: it ends on the question and airsports.no.
//
// Scene lengths are multiples of the music's beat (0.744 s), so the cuts land on beats: 3, 5, 7, 4 and 3 beats.
//
// Footage (public/media/fly-*.mp4):
//  * generated mood footage of flying, never of the product: the airfield at dawn, the engine start and the take-off at 1080p, and the
//    clubhouse where a blank sheet comes off a printer and a hand takes it (one file per shape: 9:16 for vertical, 16:9 for wide; square is
//    cropped from whichever frames the subject better). Same place, light, pilot and aircraft in all of them (each started from the same
//    generated still, see out/teaser2/generation-log.md).
//  * the mobile app on an Android emulator against the local site as the tutorial account (tutorials/app/record-app.mjs fly-today): the
//    native "Register today" list, the site's booking page in the app's web view and Home with the new flight and its flight order
//    "being made" and then "ready". Cut down from a 53 s recording (fly-app-register.mp4 is five stretches of it).
//  * the REAL flight order of that booked flight (page 1, then the map page) on a wooden table like the clubhouse's, so that the cut from the
//    blank generated sheet reads as "this is that sheet" (made with `npm run pdf-pages` and ffmpeg).
export default defineAd({
  scenes: [
    // 1. Hook over the airfield at dawn
    {
      kind: "video",
      file: "fly-airfield-vertical.mp4",
      from: 0,
      seconds: 2.23,
      text: "Where do you want\nto fly today?",
      // Square from the wide file: the aircraft, the windsock and the hangar, with a slow push-in
      override: { wide: { file: "fly-airfield-wide.mp4" }, square: { file: "fly-airfield-wide.mp4" } },
      focus: {
        square: [
          { x: 0.27, y: 0, width: 0.5625, height: 1 },
          { x: 0.33, y: 0.1, width: 0.45, height: 0.8 },
        ],
      },
    },
    // 2. The app: a flight open today, found by the club's name
    {
      kind: "video",
      file: "fly-app-open-today.mp4",
      frame: "phone",
      from: 0,
      seconds: 3.72,
      text: "Find a flight open today.",
    },
    // 3. The app: register in the web page, back to Home with the flight and its flight order
    {
      kind: "video",
      file: "fly-app-register.mp4",
      frame: "phone",
      from: 0,
      seconds: 5.19,
      text: "Register in the app.\nPick your time.",
    },
    // 4. The clubhouse: a sheet comes off the printer
    {
      kind: "video",
      file: "fly-clubhouse-vertical.mp4",
      from: 0.5,
      seconds: 2.23,
      text: "Your flight order\nis waiting.",
      override: { wide: { file: "fly-clubhouse-wide.mp4" } },
      // A notice on the wall (top right of the generated wide frame) has scribbled lines: kept out of the frame
      focus: { wide: { x: 0.24, y: 0.24, width: 0.76, height: 0.76 }, square: { x: 0, y: 0.38, width: 1, height: 0.5625 } },
    },
    // 5. The real flight order of the flight that was booked
    {
      kind: "video",
      file: "fly-flightorder-vertical.mp4",
      from: 0,
      seconds: 2.98,
      text: "Your route,\nready to fly.",
      override: {
        square: { file: "fly-flightorder-square.mp4" },
        wide: { file: "fly-flightorder-wide.mp4" },
      },
    },
    // 6. Engine start (no text)
    {
      kind: "video",
      file: "fly-engine-vertical.mp4",
      from: 0.2,
      seconds: 2.23,
      override: { wide: { file: "fly-engine-wide.mp4" } },
      focus: { square: { x: 0, y: 0.38, width: 1, height: 0.5625 } },
    },
    // 7. Take-off (no text): slowed so that the lift-off and the climb fill the scene; cut before the aircraft starts to drift
    {
      kind: "video",
      file: "fly-takeoff-vertical.mp4",
      from: 0.35,
      speed: 0.6,
      seconds: 2.98,
      override: { wide: { file: "fly-takeoff-wide.mp4", from: 0.3, speed: 0.8 } },
      focus: { square: { x: 0, y: 0.22, width: 1, height: 0.5625 } },
    },
    // 8. The question again, and where
    { kind: "end", line: "Where do you want\nto fly today?", seconds: 3.72 },
  ],
});
