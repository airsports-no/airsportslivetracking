import assert from "node:assert/strict";
import { test } from "node:test";
import { chapterLines, youtubeChapters, youtubeDescription, youtubeTime } from "./youtube";

const marks = (...pairs: [number, string][]) => pairs.map(([seconds, title]) => ({ t: seconds * 1000, title }));

test("times are written the way YouTube reads them", () => {
  assert.equal(youtubeTime(0), "0:00");
  assert.equal(youtubeTime(65_900), "1:05");
  assert.equal(youtubeTime(754_000), "12:34");
  assert.equal(youtubeTime(3_723_000), "1:02:03");
});

test("an introduction is added at 0:00 when the first chapter starts later", () => {
  const { chapters, problem } = youtubeChapters(marks([14, "Choose the task"], [40, "The first segment"], [59, "More segments"]), 120_000);
  assert.deepEqual(chapterLines(chapters), ["0:00 Introduction", "0:14 Choose the task", "0:40 The first segment", "0:59 More segments"]);
  assert.equal(problem, null);
});

test("a chapter that starts at 0:00 is the first one, with no introduction added", () => {
  const { chapters } = youtubeChapters(marks([0, "Welcome"], [20, "Second"], [45, "Third"]), 90_000);
  assert.deepEqual(chapterLines(chapters), ["0:00 Welcome", "0:20 Second", "0:45 Third"]);
});

test("a chapter shorter than ten seconds joins the one before it", () => {
  // The 2.A5 tutorial: "Choose the task" lasts six seconds, "Save the route" nine
  const result = youtubeChapters(
    marks([14, "Choose the task"], [20, "The guide"], [40, "The first segment"], [155, "Save the route"], [164, "Create the task"]),
    296_000,
  );
  assert.deepEqual(chapterLines(result.chapters), ["0:00 Introduction", "0:20 The guide", "0:40 The first segment", "2:44 Create the task"]);
  assert.deepEqual(result.merged, [
    { title: "Choose the task", into: "Introduction" },
    { title: "Save the route", into: "The first segment" },
  ]);
});

test("every chapter in the result is at least ten seconds, also the last and the first", () => {
  const result = youtubeChapters(marks([4, "Too soon"], [30, "Middle"], [60, "Later"], [95, "Ends too early"]), 100_000);
  assert.deepEqual(chapterLines(result.chapters), ["0:00 Introduction", "0:30 Middle", "1:00 Later"]);
  const starts = [...result.chapters.map((chapter) => chapter.t), 100_000];
  for (let index = 0; index + 1 < starts.length; index += 1) assert.ok(starts[index + 1] - starts[index] >= 10_000);
});

test("whole seconds decide, as YouTube reads the list", () => {
  // 20.9 s to 30.2 s is 9.3 s, but reads as 0:20 and 0:30: ten seconds
  const { chapters } = youtubeChapters(marks([20.9, "A"], [30.2, "B"], [50, "C"]), 80_000);
  assert.deepEqual(chapterLines(chapters), ["0:00 Introduction", "0:20 A", "0:30 B", "0:50 C"]);
});

test("fewer than three chapters is reported, because YouTube then shows none", () => {
  const result = youtubeChapters(marks([30, "Only one"]), 60_000);
  assert.equal(result.chapters.length, 2);
  assert.match(result.problem ?? "", /at least ten seconds/);
});

test("the description has the title, the chapters and the links as addresses", () => {
  const text = youtubeDescription({
    title: "Task 2.A5 Navigation with unknown legs",
    subtitle: "How to build the route.",
    series: "Route creation",
    chapters: marks([0, "Introduction"], [20, "The guide"]),
    links: [{ label: "More tutorials", value: "airsports.no/tutorials" }, { label: "Site", value: "https://airsports.no" }],
  });
  assert.equal(
    text,
    [
      "Route creation: Task 2.A5 Navigation with unknown legs",
      "How to build the route.",
      "",
      "Chapters",
      "0:00 Introduction",
      "0:20 The guide",
      "",
      "More tutorials: https://airsports.no/tutorials",
      "Site: https://airsports.no",
      "",
    ].join("\n"),
  );
});
