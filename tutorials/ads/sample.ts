import { defineAd } from "../src/shared/ad";

// A sample advertisement to try the format on: the live map replaying a contest, from two recordings of the site (a wide
// page and a phone page), hook line first and the closing card last.
export default defineAd({
  scenes: [
    { kind: "text", lines: ["Every gate.", "Every second."], accent: true, seconds: 2.4 },
    {
      kind: "clip",
      recording: "ad-sample-live-map-phone",
      // Wide is cut from the wide recording: a phone page blown up to 16:9 is a blurry strip
      recordingFor: { wide: "ad-sample-live-map" },
      at: { chapter: "Replay" },
      seconds: 5,
      text: "Follow the whole field live",
      // The phone page is the vertical shape's own proportions; square crops it to the map
      focus: {
        square: [
          { x: 0, y: 0.1, width: 1, height: 0.85 },
          { x: 0.1, y: 0.25, width: 0.8, height: 0.5 },
        ],
        wide: [
          { x: 0.18, y: 0.05, width: 0.8, height: 0.9 },
          { x: 0.3, y: 0.25, width: 0.4, height: 0.4 },
        ],
      },
    },
    {
      kind: "clip",
      recording: "ad-sample-live-map",
      at: { seconds: [24, 36] },
      seconds: 6,
      speed: 2,
      text: { text: "Replay any flight", position: "top" },
      focus: {
        vertical: [
          { x: 0.38, y: 0.15, width: 0.35, height: 0.7 },
          { x: 0.5, y: 0.25, width: 0.25, height: 0.5 },
        ],
        square: [
          { x: 0.2, y: 0.05, width: 0.8, height: 0.9 },
          { x: 0.38, y: 0.2, width: 0.4, height: 0.6 },
        ],
        wide: [
          { x: 0.18, y: 0.05, width: 0.8, height: 0.9 },
          { x: 0.3, y: 0.25, width: 0.4, height: 0.4 },
        ],
      },
    },
    { kind: "text", lines: ["Scored as", "they land."], seconds: 2.2, sub: "Live results for air sports" },
    // The closing card shows airsports.no (brand.site) under the line unless it is given a `sub` of its own
    { kind: "end", line: "Watch your next contest live.", seconds: 3.2 },
  ],
});
