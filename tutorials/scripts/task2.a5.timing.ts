import { defineTiming } from "../src/shared/timing";

// Timing changes for task2.a5, applied when the video is made: no new recording is needed to try them, and a new
// recording gets them too. Steps are named "<chapter> #<n>" (the n-th step since that chapter() line).
export default defineTiming({
  steps: {
    // Filling in the task form: the same kind of step again and again
    "Create the task #2": { speed: 1.5, until: "Create the task #14" },
    // Top left, over the sidebar: top right covers the toolbar and the end of the route
    "Hidden gates #7": { position: "top-left" },
  },
});
