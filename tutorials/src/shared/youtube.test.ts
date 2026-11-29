import assert from "node:assert/strict";
import { test } from "node:test";
import { addressProblem, chapterLines, uploadAddress, uploadTitle, youtubeChapters, youtubeDescription, youtubeTime } from "./youtube";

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

test("the upload title is the script's own, or the title with the series and the product", () => {
  assert.equal(uploadTitle({ title: "Task 2.A5 Navigation with unknown legs", series: "Route creation" }, "Air Sports Live Tracking"), "Task 2.A5 Navigation with unknown legs | Route creation, Air Sports Live Tracking");
  assert.equal(uploadTitle({ title: "Finding your way around" }, "Air Sports Live Tracking"), "Finding your way around | Air Sports Live Tracking");
  assert.equal(uploadTitle({ title: "x", videoTitle: " How to build a 2.A5 route " }, "P"), "How to build a 2.A5 route");
});

test("a path is a page of the application, anything else a whole address, always https", () => {
  assert.equal(uploadAddress("/routeeditor/", "app.airsports.no"), "https://app.airsports.no/routeeditor/");
  assert.equal(uploadAddress("airsports.no/docs/11_CIMA_Task_Guide", "app.airsports.no"), "https://airsports.no/docs/11_CIMA_Task_Guide");
  assert.equal(uploadAddress("https://airsports.no/faq", "app.airsports.no"), "https://airsports.no/faq");
});

test("a local, plain http or foreign address is not accepted for a public description", () => {
  const hosts = ["airsports.no"];
  assert.equal(addressProblem("https://app.airsports.no/routeeditor/", hosts), null);
  assert.equal(addressProblem("https://airsports.no/docs/x", hosts), null);
  assert.match(addressProblem("http://localhost:8002/routeeditor/", hosts) ?? "", /not https/);
  assert.match(addressProblem("https://localhost:8002/routeeditor/", hosts) ?? "", /local or test address/);
  assert.match(addressProblem("https://notairsports.no/x", hosts) ?? "", /is not on airsports.no/);
});

test("the description has what the video teaches, the chapters, its pages and where to go next", () => {
  const text = youtubeDescription({
    text: "How to build the route for task 2.A5.",
    chapters: marks([0, "Introduction"], [20, "The guide"]),
    links: [{ label: "Route editor", url: "https://app.airsports.no/routeeditor/" }],
    general: [{ label: "More tutorials", url: "https://airsports.no/tutorials" }],
    product: "Air Sports Live Tracking",
  });
  assert.equal(
    text,
    [
      "How to build the route for task 2.A5.",
      "",
      "Chapters",
      "0:00 Introduction",
      "0:20 The guide",
      "",
      "In this video",
      "Route editor: https://app.airsports.no/routeeditor/",
      "",
      "Air Sports Live Tracking",
      "More tutorials: https://airsports.no/tutorials",
      "",
    ].join("\n"),
  );
});

test("a description without chapters or links of its own leaves those blocks out", () => {
  const text = youtubeDescription({ text: "Short.", chapters: [], links: [], general: [{ label: "Site", url: "https://airsports.no" }], product: "P" });
  assert.equal(text, ["Short.", "", "P", "Site: https://airsports.no", ""].join("\n"));
});

test("a description of several paragraphs with what the viewer will learn", () => {
  const text = youtubeDescription({
    text: ["What the task is.", " What the video shows. "],
    learn: ["Draw the segments", " Connect them "],
    chapters: marks([0, "Introduction"]),
    links: [],
    general: [],
    product: "P",
  });
  assert.equal(
    text,
    ["What the task is.", "", "What the video shows.", "", "What you will learn", "- Draw the segments", "- Connect them", "", "Chapters", "0:00 Introduction", ""].join("\n"),
  );
});
