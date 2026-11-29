import { defineTiming } from "../src/shared/timing";

// Timing changes for task2.a3, applied when the video is made: no new recording is needed to try them, and a new
// recording gets them too. Steps are named "<chapter> #<n>" (the n-th step since that chapter() line): list them with
// npm run steps -- task2.a3, or see the current one at the top left of the picture in Remotion Studio.
export default defineTiming({
  // How still stretches are cut: longer than minGapMs is shortened to keepGapMs
  // edit: { minGapMs: 700, keepGapMs: 250 },
  steps: {
    // The click on the pilot is made about five seconds after the step of the line that announces it (the replay never stands
    // still, so the recorder waits for a still page): the delay moves the line later in the picture, so that the click falls
    // 2 s into it and the route is drawn while it is spoken
    "The flight #3": { delayMs: 3000 },
    // The click on Back, which brings up the route list the line is about, is made 1.2 s after the line's step: the delay moves the
    // line later in the picture, so that the list is there when it is said
    "Create the task #1": { delayMs: 1000 },
    // The pages the lines are about come out of a hidden part a moment after the line begins: start them a little later
    "Flight order #6": { delayMs: 800 },
    "The flight #1": { delayMs: 800 },
    // Twice as fast from this step until the step "until" (by default the next one):
    // "Placing the points #3": { speed: 2, until: "Placing the points #12" },
    // The picture held 1.5 s longer before this step (negative: that much less of the wait before it):
    // "Placing the points #12": { holdMs: 1500 },
    // A say() step: start the line 0.5 s earlier, let the next step wait for it, and say something else:
    // "Placing the points #1": { delayMs: -500, wait: true, text: "..." },
    // Wait until the narration before this step has been said (showPdf does by default; false: it does not):
    // "Placing the points #5": { afterLine: true },
  },
  // On-screen text overlay cards added before a step (or add them live in npm run timing -- task2.a3):
  // overlays: [
  //   { at: "Placing the points #1", title: "Tip", text: "Click on the map to add each waypoint", position: "top-right" },
  // ],
});
