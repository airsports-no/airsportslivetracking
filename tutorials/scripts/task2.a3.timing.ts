import { defineTiming } from "../src/shared/timing";

// Timing changes for task2.a3, applied when the video is made: no new recording is needed to try them, and a new
// recording gets them too. Steps are named "<chapter> #<n>" (the n-th step since that chapter() line): list them with
// npm run steps -- task2.a3, or see the current one at the top left of the picture in Remotion Studio. Lines tied to their
// action (narrate()) need no delays: the edit places them from the recording.
export default defineTiming({
  // How still stretches are cut: longer than minGapMs is shortened to keepGapMs
  // edit: { minGapMs: 700, keepGapMs: 250 },
  steps: {
    // The five clicks that place the catalogue points: a little faster than they were made, so that the last is placed as "five"
    // is said (the first is tied to the sentence; the others follow at the pace they were recorded)
    "Catalogue points #3": { speed: 1.3, until: "Catalogue points #7" },
    // The replay jump lands just after her MP crossing: said in the past tense
    "A pilot's route #5": { text: "She has crossed MP on time. Her plan says TP 2 next, but she flies straight on towards TP 4." },
    // Twice as fast from this step until the step "until" (by default the next one):
    // "Placing the points #3": { speed: 2, until: "Placing the points #12" },
    // The picture held 1.5 s longer before this step (negative: that much less of the wait before it):
    // "Placing the points #12": { holdMs: 1500 },
  },
});
