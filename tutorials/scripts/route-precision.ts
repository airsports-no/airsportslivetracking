import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const ROUTE = "Pinecone Precision Route";
const CONTEST = "Pinecone Precision Cup";
const TASK = "Pinecone precision";

// Four legs near Starmoen. The turns at WP 2 and WP 4 are 80 degrees, the one at WP 3 is 121 degrees: a turn of 90 degrees or more at a
// turning point is a procedure turn in a precision task. The whole route fits one screen at zoom 12 around VIEW, below the toolbar.
const ZOOM = 12;
const VIEW = [60.762, 11.22, ZOOM] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.752, 11.205] as const;
const FP = [60.712, 11.232] as const;
type Pt = readonly [number, number];
// A point [f] of the way along the leg from a to b (the leg's length label covers the middle)
const along = (a: Pt, b: Pt, f: number): Pt => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
// The hidden gates: on the first leg, and on the leg after the procedure turn
const HIDDEN_ONE = along(SP, TP1, 0.33);
const HIDDEN_TWO = along(TP2, TP3, 0.67);
// The editor names the hidden gates by their place in the route
const HIDDEN_GATE_NAME = "Secret 5";
// The replay clock two minutes after the last pilot's finish gate (UTC), from the planned gate times of the task's contestants
const afterLastFinish = async (contestId: number, taskId: number): Promise<string> =>
  page.evaluate(async ([contest, task]) => {
    const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/`);
    const contestants: any[] = await response.json();
    const last = Math.max(...contestants.flatMap((c) => Object.values(c.gate_times ?? {}).map((t: any) => new Date(t).getTime())));
    return new Date(last + 2 * 60 * 1000).toISOString();
  }, [contestId, taskId]);

const pointType = () => page.locator("select.select-bordered").first();
const pointWidth = () => page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input");
const closePanel = () => page.locator('button[title="Close"]');

export default defineTutorial({
  title: "A precision route",
  subtitle: "Start and finish, turning points, hidden gates and procedure turns, made into a task and flown.",
  series: "Route creation",
  next: "An ANR corridor route",
  description: [
    "A precision route is a line of timed gates: a start, turning points and a finish, which every pilot must cross at the minute and second the flight plan gives. " +
      "Hidden gates lie on the legs and are not shown to the pilots, so that a pilot who leaves the line misses them. Where the route turns by 90 degrees or more, the pilot must fly a procedure turn.",
    "This video is for organisers. It draws a precision route in the route editor, with a sharp turn and two hidden gates, makes a Precision task of it in a contest of its own, " +
      "and keeps the hidden gates secret. It then looks at the flight order and at three generated flights on the live map, and finds what each pilot was scored for.",
  ],
  learn: [
    "Place the start, the turning points and the finish of a precision route",
    "Recognise a turn that asks for a procedure turn, and what missing it costs",
    "Add hidden gates, and understand why they keep the pilots on the line",
    "Make a Precision task that keeps its hidden gates secret",
    "See where the organiser finds the hidden gates while the public does not",
  ],
  links: [
    { label: "The route list", url: "/routeeditor/" },
    { label: "Route creation and task configuration", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
    { label: "Competition types and scorecards", url: "airsports.no/docs/07_Competition_Types_and_Scorecards" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/routeeditor/",
  async run() {
    // ── Hidden: the contest of the video, and a new route opened on the task choice ──
    await startHidden();
    await page.goto("/display/contest/create/");
    await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    await page.locator("#id_start_time").fill(`${day(0)}T06:00`);
    await page.locator("#id_finish_time").fill(`${day(0)}T18:00`);
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.goto("/routeeditor/create");
    await page.getByRole("button", { name: /^Precision/ }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Introduction ──
    await chapter("Introduction");
    await say("A precision route is a line of gates: a start, turning points and a finish. The pilot must cross each one at the second the flight plan gives.", { aside: true });
    await say("This video draws one, with a procedure turn and two hidden gates, makes a task of it, and looks at three flights.", { aside: true });

    // ── Start, turning points and finish ──
    await chapter("Start, turning points and finish");
    await narrate("Choose {Precision}. The guide asks for the start, the turning points and the finish.", async () => {
      await page.getByRole("button", { name: /^Precision/ }).click();
      await map.view(...VIEW);
    });
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then {each turning point}, in the order they are flown.", async () => {
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
    });
    await narrate("And {the finish}.", async () => {
      await map.click(...FP);
    });
    await narrate("{Done, next step} ends the step.", async () => {
      await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    });
    await page.getByRole("button", { name: "Select", exact: true }).click();
    await narrate("{Click the start} to see its settings.", async () => {
      await map.click(...SP);
    });
    await narrate("Its {type} is the starting point. Every point is a gate with a time, and the start is where the timing begins.", async () => {
      await highlight(pointType(), { durationMs: 3000 });
    });
    await narrate("The {width} is how wide the gate is. A pilot who crosses outside it has missed the gate.", async () => {
      await highlight(pointWidth(), { durationMs: 3000 });
    });
    await closePanel().click();

    // ── Procedure turns ──
    await chapter("Procedure turns");
    await narrate("Look at {the third point}. The route turns back here by more than 90 degrees.", async () => {
      await map.click(...TP2);
    });
    await say("A turn that sharp cannot be flown on the spot. A precision task asks for a procedure turn: fly on past the gate, turn the other way round, and join the next leg.", { aside: true });
    await say("The editor does not mark it. The task finds every turn of 90 degrees or more by itself, and gives the pilot one extra minute for it.", { aside: true });
    await closePanel().click();

    // ── Hidden gates ──
    await chapter("Hidden gates");
    await narrate("Now the hidden gates. Choose {Hidden gate}.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    });
    await narrate("Click {the first leg}.", async () => {
      await map.click(...HIDDEN_ONE);
    });
    await narrate("And {the leg after the procedure turn}.", async () => {
      await map.click(...HIDDEN_TWO);
    });
    await page.keyboard.press("Escape");
    await say("The pilots do not know where they are. They are timed and must be crossed like any gate, so a pilot who cuts a corner or wanders off the line misses them.", { aside: true });
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("And {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);

    // ── The task ──
    await startHidden();
    await page.goto("/routeeditor/");
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).waitFor();
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(800);
    await endHidden();
    await chapter("The task");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose Precision}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.keyboard.insertText(CONTEST);
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(TASK);
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The {scorecard} is FAI Precision, which asks for procedure turns.", async () => {
      await highlight(page.getByText("FAI Precision 2020", { exact: true }), { durationMs: 3000 });
    });
    const secrets = page.getByLabel(/Display secrets/);
    await narrate("{Display secrets} decides whether the live map shows the hidden gates. {Untick it} to keep them secret.", async () => {
      await highlight(secrets.locator("xpath=.."), { durationMs: 2500 });
      await secrets.uncheck();
    });
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    const taskId = Number(page.url().match(/\/task\/(\d+)/)![1]);
    // Three pilots: the first flies perfectly, the second flies straight on at WP 3 instead of the procedure turn, the third flies
    // 900 m to the side of the first hidden gate (it is 0.5 NM wide, so that is a missed gate). The live map draws #1 red, #2 green,
    // #3 blue: the pilot whose track follows the route line at WP 3 must not be the blue one, or the track is lost on the line
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", `WP 2:0;${HIDDEN_GATE_NAME}:900`, "--skip-procedure-turns", "2", "--json",
    ]);
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const fo = await flightOrder(taskId, ids[0]);
    await showPdf(fo, { pages: [4], width: "page" });
    await endHidden();

    // ── The flight order ──
    await chapter("The flight order");
    await narrate("On the pilot's map, {the procedure turn} is drawn as a loop at the third point.", async () => {
      await zoomPdf(4, { y: 0.3, height: 0.36, x: 0.22, width: 0.62 });
    });
    await say("The hidden gates are not on it. The pilot only knows that the line must be followed.", { aside: true });

    // ── Flying the procedure turn ──
    const replay = (id: number) => `/competition-map/${contestId}/${taskId}?mode=playback&speed=8&contestant=${id}`;
    const logRow = (gate: string, text: string | RegExp) =>
      page.getByRole("list", { name: "Navigation log" }).getByRole("button").filter({ hasText: gate }).filter({ hasText: text });
    const openReplay = async (id: number) => {
      await page.goto(replay(id));
      await page.locator(".leaflet-container").waitFor();
      await logRow("WP 3", "Passing gate").waitFor();
      await page.waitForTimeout(1500);
    };
    await startHidden();
    await openReplay(ids[0]);
    await endHidden();
    await chapter("Flying the procedure turn");
    // The whole page: the camera would otherwise follow the Play button to the corner and leave the turn out of the picture
    await camera("wide");
    await say("I have made three generated pilots fly the task. Here is the first one's log.", { aside: true });
    await narrate("{Click the third point} in the log, to go to that moment.", async () => {
      await logRow("WP 3", "Passing gate").click();
    });
    await narrate("{Zoom in}, and press Play.", async () => {
      await page.mouse.move(1136, 500);
      await page.mouse.wheel(0, -120);
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("The pilot flies on past the gate, turns the long way round, and crosses the point again onto the next leg.", { wait: false, aside: true });
    await pause(9000);
    await startHidden();
    await openReplay(ids[1]);
    await endHidden();
    await narrate("The {second pilot} turned straight onto the next leg.", async () => {
      await logRow("WP 3", "Passing gate").click();
      await page.mouse.move(1136, 500);
      await page.mouse.wheel(0, -120);
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await pause(7000);
    await narrate("No procedure turn: {200 points}, as the log says.", async () => {
      await highlight(logRow("WP 3", /procedure turn/i), { durationMs: 3500 });
    });
    await camera("auto");

    // ── Secret gates during the contest ──
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(await afterLastFinish(contestId, taskId))}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).waitFor();
    await page.waitForTimeout(2500);
    await endHidden();
    await chapter("Secret while the contest runs");
    await narrate("With Display secrets off, {the live map} draws no hidden gates, for anybody: the organiser too.", async () => {
      await highlight(page.locator(".leaflet-container"), { durationMs: 3000 });
    });
    await narrate("{The third pilot} left the line on the first leg and missed a hidden gate. The ranking here does not show it.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: /Wanda Windsock/ }), { durationMs: 3500 });
    });
    await narrate("In the {map settings}, the Secret gates switch is greyed out.", async () => {
      await page.getByRole("button", { name: "Map settings" }).click();
      await highlight(page.getByText("Secret gates", { exact: true }).locator("xpath=../.."), { durationMs: 3000 });
    });
    await page.keyboard.press("Escape");
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Manage", { exact: true }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    const missedHidden = page.locator("tbody tr", { hasText: "Wanda Windsock" });
    await narrate("The organiser finds them on the task page. Open {the pilot's Actions}.", async () => {
      await missedHidden.getByText("Actions").click();
    });
    await narrate("And {View / remove penalties}.", async () => {
      await page.getByRole("button", { name: "View / remove penalties" }).click();
    });
    await page.getByText("Total distance").waitFor();
    await narrate("Every gate is listed, the {hidden ones} too: this one was missed, for 100 points.", async () => {
      await highlight(page.locator("dialog tr", { hasText: HIDDEN_GATE_NAME }), { durationMs: 4000 });
    });
    await page.locator("dialog[open]").getByRole("button", { name: "✕" }).click();
    // The Actions menu keeps focus after the dialog closes and would open again under the next picture
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.mouse.move(1750, 950);

    // ── After the contest ──
    // The task page's Update window has no Display secrets box (finding 2026-12-27): it is set through the same API the window uses
    await startHidden();
    await page.evaluate(async ([contest, task]) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] ?? "";
      const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/update_details/`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ display_secrets: true }),
      });
      if (!response.ok) throw new Error(`update_details: ${response.status}`);
    }, [contestId, taskId]);
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(await afterLastFinish(contestId, taskId))}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).waitFor();
    await page.waitForTimeout(2500);
    await endHidden();
    await chapter("After the contest");
    await say("When the results are final, turn Display secrets on. Today that box is only offered when the task is made, so I turned it on behind the scenes.", { aside: true });
    await narrate("Now {the live map} draws the hidden gates for everybody.", async () => {
      await highlight(page.locator(".leaflet-container"), { durationMs: 3000 });
    });
    await narrate("And {the third pilot} has the 100 points of the missed gate.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: /Wanda Windsock/ }), { durationMs: 3500 });
    });
    await say("Timed gates, a procedure turn at every sharp turn, and hidden gates on the legs: that is a precision route. Next, an ANR corridor route.", { aside: true });
  },
});
