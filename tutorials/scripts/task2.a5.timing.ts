import { defineTiming } from "../src/shared/timing";

// Timing changes for task2.a5, applied when the video is made: no new recording is needed to try them, and a new
// recording gets them too. Steps are named "<chapter> #<n>" (the n-th step since that chapter() line).
export default defineTiming({
  steps: {
    // Filling in the task form: the same kind of step again and again
    "Create the task #2": { speed: 1.5, until: "Create the task #15" },
    // The click on "Map settings" in the running replay is made about five seconds after the line's step starts (the page never
    // stands still): the delay moves the line later in the picture, so that the click falls about 1 s into it
    "Without the secrets #1": { delayMs: 4500 },
    // The page that the line is about (the route list) appears about a second after the Back click that follows the line's step
    "Create the task #1": { delayMs: 1000 },
  },
});
