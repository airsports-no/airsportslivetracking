import { defineAd } from "../src/shared/ad";

// A teaser for pilots (15 to 25 s, social media, music, no narration): what flying a task with the system is like.
// One idea: you fly, every gate is timed to the second, and you see where you stand against the field, live.
// It does not ask for a sign-up: it ends by pointing to the next step (flying a test task of your own) and to airsports.no.
//
// Scene lengths are multiples of the music's beat (0.744 s: 81 bpm, found from its onsets), so the cuts land on beats.
//
// Footage: the opening shot is generated mood footage of flying (public/media/teaser-lake-*.mp4); the live map is the
// seeded contest "Starmoen Open" (scripts/ad-teaser-*.ts, recorded at each shape's own page size); the timer is the
// mobile app on an Android emulator (public/media/app-live-timer.mp4, from tutorials/app/record-app.mjs).
export default defineAd({
  scenes: [
    // 1. Hook over the opening shot. The vertical file is cut after the aircraft changes its look and has no readable lettering
    {
      kind: "video",
      file: "teaser-lake-wide.mp4",
      from: 0,
      speed: 0.8,
      seconds: 2.98,
      text: "Every gate.\nOn the second.",
      // Square is cut from the vertical file too: the aircraft fills its width
      focus: { square: { x: 0, y: 0.3, width: 1, height: 0.5 } },
      override: {
        vertical: { file: "teaser-lake-vertical.mp4", from: 3.4, speed: 0.5 },
        square: { file: "teaser-lake-vertical.mp4", from: 3.4, speed: 0.5 },
      },
    },
    // 2. A gate being crossed, the time on the log
    {
      kind: "clip",
      recording: "ad-teaser-gate-phone",
      recordingFor: { square: "ad-teaser-gate-square", wide: "ad-teaser-gate" },
      at: { chapter: "Gate" },
      seconds: 3.72,
      // The score at the bottom of the phone and wide pages changes as the gate is crossed: the text goes on top
      text: { text: "Each gate, timed and scored.", position: "top" },
      // A push-in on the aircraft and the gate, where the time pops up (wide, square); the phone page is already close
      focus: {
        square: [
          { x: 0.4, y: 0.2, width: 0.6, height: 0.7 },
          { x: 0.4, y: 0.32, width: 0.5, height: 0.5 },
        ],
        wide: [
          { x: 0.3, y: 0.2, width: 0.62, height: 0.7 },
          { x: 0.42, y: 0.26, width: 0.34, height: 0.42 },
        ],
      },
    },
    // 3. The phone as stopwatch
    {
      kind: "video",
      file: "app-live-timer.mp4",
      frame: "phone",
      from: 6.2,
      speed: 1.2,
      seconds: 4.46,
      text: "Your phone is the stopwatch.",
    },
    // 4. The field on the route
    {
      kind: "clip",
      recording: "ad-teaser-field-phone",
      recordingFor: { square: "ad-teaser-field-square", wide: "ad-teaser-field" },
      at: { chapter: "Field" },
      seconds: 3.72,
      // Wide: the route fills the page's height, so the text goes bottom left, over the lower rows of the side panel
      textFor: { wide: { text: "The whole field, on one map.", position: "bottom", side: "left" } },
      text: "The whole field, on one map.",
    },
    // 5. The leaderboard
    {
      kind: "clip",
      recording: "ad-teaser-board-phone",
      recordingFor: { square: "ad-teaser-board-square", wide: "ad-teaser-board" },
      at: { chapter: "Board" },
      seconds: 3.72,
      text: "Your place, as it changes.",
      // Wide: the side panel is the subject, so the text goes over the map half
      // Square: the list runs to the bottom of the page, so the text goes over the map half
      textFor: {
        wide: { text: "Your place, as it changes.", position: "bottom", side: "right" },
        square: { text: "Your place, as it changes.", position: "bottom", side: "right" },
      },
      focus: { wide: { x: 0, y: 0.19, width: 0.5, height: 0.54 } },
    },
    // 6. What comes next, and where
    { kind: "end", line: "Fly your own test task. We'll show you how.", seconds: 4.46 },
  ],
});
