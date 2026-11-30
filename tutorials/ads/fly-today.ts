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
    // 2. The app: Home, "Register today", the search box and the club's name typed: a flight open today. Every tap has a ring (taps: from
    //    app/cut-clip.mjs, public/media/fly-app-find.taps.json). In wide and square the first focus rectangle crops the phone's screen
    //    to its upper part and the screen is shown at that shape, so the app's text is large enough to read.
    {
      kind: "video",
      file: "fly-app-find.mp4",
      frame: "phone",
      from: 0,
      seconds: 4.464,
      text: "Contest or training\nat your local club.",
      taps: [
        { t: 0.89, x: 0.694, y: 0.486 },
        { t: 2.32, x: 0.3315, y: 0.2069 },
      ],
      focus: {
        wide: [
          { x: 0, y: 0.26, width: 1, height: 0.5 },
          { x: 0, y: 0, width: 1, height: 0.5 },
        ],
        square: [
          { x: 0, y: 0.26, width: 1, height: 0.5 },
          { x: 0, y: 0, width: 1, height: 0.5 },
        ],
      },
    },
    // 3. The app: "Register a flight", the booking page, "Book start time", Home with the flight and its flight order ready to download
    //    (taps: public/media/fly-app-register.taps.json). Lengths of the two scenes: 6 and 9 beats.
    {
      kind: "video",
      file: "fly-app-register.mp4",
      frame: "phone",
      from: 0,
      seconds: 6.696,
      text: "Sign up in the app.\nPick your time.",
      taps: [
        { t: 0.82, x: 0.2778, y: 0.5344 },
        { t: 3.86, x: 0.7454, y: 0.9271 },
        { t: 6.15, x: 0.3407, y: 0.7648 },
      ],
      focus: {
        wide: [
          { x: 0, y: 0.38, width: 1, height: 0.62 },
          { x: 0, y: 0.4, width: 1, height: 0.6 },
        ],
        square: [
          { x: 0, y: 0.38, width: 1, height: 0.62 },
          { x: 0, y: 0.4, width: 1, height: 0.6 },
        ],
      },
    },
    // 4. The clubhouse: a sheet comes off the printer
    {
      kind: "video",
      file: "fly-clubhouse-vertical.mp4",
      // From where the hand starts to lift the sheet: earlier, a hand resting on the sheet reads as putting paper IN. Slowed a
      // little, because the file ends 1.8 s later
      from: 1.5,
      speed: 0.7,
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
      // The sheet lies whole first, then the map is pushed in on (app/paper-clip.mjs): the text keeps off the key part of the map
      // (top in vertical, left half in wide, where the route is pushed to the right half)
      textFor: { vertical: { text: "Your route,\nready to fly.", position: "top" }, wide: { text: "Your route,\nready to fly.", side: "left" } },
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
      // The engine start is heard over the music: starter, catch and idle, from the sound of a generated take (the same in both files,
      // faded out in the file across the cut; its idle goes on for a second under the next scene, in that scene's file)
      audio: 0.6,
      override: { wide: { file: "fly-engine-wide.mp4" } },
      focus: { square: { x: 0, y: 0.38, width: 1, height: 0.5625 } },
    },
    // 7. The aircraft climbing away into the blue sky, small and far, seen from the ground (no text): the last picture before the closing card.
    //    Generated from a still (see out/teaser2/generation-log.md, phase three); it replaced a close take-off whose aircraft deformed.
    //    Real speed. Square is cut from the vertical file (the aircraft is larger in it), wide gets a slow push-in.
    {
      kind: "video",
      file: "fly-sky-vertical.mp4",
      from: 0,
      seconds: 4.464,
      // The engine's idle from the scene before, dying away in the first second
      audio: 0.6,
      override: { wide: { file: "fly-sky-wide.mp4" } },
      focus: {
        vertical: [
          { x: 0, y: 0, width: 1, height: 1 },
          { x: 0.1, y: 0.05, width: 0.8, height: 0.8 },
        ],
        square: [
          { x: 0, y: 0, width: 1, height: 0.5625 },
          { x: 0.1, y: 0.04, width: 0.8, height: 0.45 },
        ],
        wide: [
          { x: 0, y: 0, width: 1, height: 1 },
          { x: 0.225, y: 0.2, width: 0.55, height: 0.55 },
        ],
      },
    },
    // 8. The question again, and where
    { kind: "end", line: "Where do you want\nto fly today?", seconds: 3.72 },
  ],
});
