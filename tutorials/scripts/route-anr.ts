import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const ROUTE = "Juniper ANR Route";
const CONTEST = "Juniper Corridor Cup";
const TASK = "Juniper ANR";
// The corridor of the task: one width for the whole route, in nautical miles
const CORRIDOR_WIDTH = "0.4";

// A loop of four legs near Starmoen, 2.8 to 4.3 NM long, with turns of about 80, 95 and 55 degrees. The whole route fits one
// screen at zoom 12 around VIEW, below the toolbar
const ZOOM = 12;
const VIEW = [60.787, 11.225, ZOOM] as const;
const SP = [60.77, 11.13] as const;
const TP1 = [60.825, 11.175] as const;
const TP2 = [60.812, 11.32] as const;
const TP3 = [60.762, 11.29] as const;
const FP = [60.745, 11.2] as const;
// The pilots after the first: #2 flies a little to the side of WP 2 (out of the corridor for a few seconds, inside the grace), #3 flies
// wide at WP 3 (well out of the corridor). Metres to the right of the gate, perpendicular to the leg flown into it
const PATHS = "WP 2:-420;WP 3:-700";

const pointWidth = () => page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input");
const closePanel = () => page.locator('button[title="Close"]');

export default defineTutorial({
  title: "An ANR corridor route",
  subtitle: "The corridor, its width, the start and finish gates, made into a task and flown.",
  series: "Route creation",
  next: "A poker run",
  description: [
    "In an Air Navigation Race (ANR) the pilot flies inside a corridor drawn along the route, of one width from start to finish. " +
      "Only the start and the finish are timed; the turning points are not gates, and every second outside the corridor costs points after a short grace.",
    "This video is for organisers. It draws an ANR route in the route editor, makes an ANR Corridor task of it with its corridor width and rounded corners, " +
      "and shows what the pilots get on the flight order. Three generated flights on the live map then show a pilot who stays inside, one who drifts out for twenty seconds, and one who stays out for two minutes, and what each costs.",
  ],
  learn: [
    "Draw the start, the turning points and the finish of an ANR route",
    "Set the corridor width and the corners when the task is made",
    "Read the corridor, the times and the rules on the pilot's flight order",
    "Understand the grace time and the penalty for leaving the corridor",
    "Find a pilot's corridor penalties in the live map's log",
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
    await page.getByRole("button", { name: /^ANR/ }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Introduction ──
    await chapter("Introduction");
    await say("In an Air Navigation Race, the pilot flies inside a corridor along the route. Only the start and the finish are timed.", { aside: true });
    await say("This video draws an ANR route, makes a task of it, and looks at three flights.", { aside: true });

    // ── The route ──
    await chapter("Drawing the route");
    await narrate("Choose {ANR}. The guide asks for the start, the turning points and the finish.", async () => {
      await page.getByRole("button", { name: /^ANR/ }).click();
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
    await narrate("{Click a turning point}.", async () => {
      await map.click(...TP2);
    });
    await narrate("The editor gives every point a {width}, and a timing check below it.", async () => {
      await highlight(pointWidth().locator("xpath=.."), { durationMs: 3500 });
    });
    await say("An ANR task uses neither. Its turning points have no time, and the corridor gets one width when the task is made.", { aside: true });
    await closePanel().click();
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
    await chapter("The corridor");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose ANR Corridor}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("ANR Corridor", { exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.keyboard.insertText(CONTEST);
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("The {corridor width} is one number for the whole route, in nautical miles.", async () => {
      await page.getByLabel("Corridor width (NM)").fill(CORRIDOR_WIDTH);
    });
    await say("0.4 keeps the pilot within 0.2 of the line on either side. A wider corridor is kinder to beginners.", { aside: true });
    await narrate("{Rounded corners} draw the outside of each turn as an arc instead of a point.", async () => {
      await page.getByLabel("Rounded corners").check();
    });
    await narrate("{The warning} says when that looks right: legs three or four times the corridor width, and turns not much over 90 degrees.", async () => {
      await highlight(page.getByText(/Using rounded corners/), { durationMs: 4500 });
    });
    await narrate("Then press {Next}.", async () => {
      await page.getByRole("button", { name: "Next" }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(TASK);
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The {scorecard} is FAI ANR.", async () => {
      await highlight(page.getByText("FAI ANR 2022", { exact: true }), { durationMs: 3000 });
    });
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    const taskId = Number(page.url().match(/\/task\/(\d+)/)![1]);
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", PATHS, "--json",
    ]);
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    // The time the pilot left the corridor, less a lead, from the pilot's log: the entry is written when the pilot is back inside
    const beforeExcursion = async (id: number, leadSeconds: number): Promise<string> =>
      page.evaluate(async ([contest, task, contestant, lead]) => {
        const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/${contestant}/score_data/`);
        const data: any = await response.json();
        const entries: any[] = data.log_entries ?? data.score_log_entries ?? [];
        const entry = entries.find((e) => /outside corridor/i.test(e.message ?? e.string ?? ""));
        if (!entry) throw new Error("no corridor entry: " + JSON.stringify(entries).slice(0, 400));
        const seconds = Number(/\((\d+) s\)/.exec(entry.message ?? entry.string)?.[1] ?? 0);
        return new Date(new Date(entry.time).getTime() - (seconds + lead) * 1000).toISOString();
      }, [contestId, taskId, id, leadSeconds] as const);
    // The replay clock two minutes after the last pilot's finish gate (UTC), from the planned gate times of the task's contestants
    const afterLastFinish = async (): Promise<string> =>
      page.evaluate(async ([contest, task]) => {
        const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/`);
        const contestants: any[] = await response.json();
        const last = Math.max(...contestants.flatMap((c) => Object.values(c.gate_times ?? {}).map((t: any) => new Date(t).getTime())));
        return new Date(last + 2 * 60 * 1000).toISOString();
      }, [contestId, taskId] as const);
    // Read on a page of the site: the PDF viewer shown later is not one, and a fetch from it gets no answer of the site
    const finished = await afterLastFinish();
    const second = await beforeExcursion(ids[1], 12);
    const third = await beforeExcursion(ids[2], 8);
    const fo = await flightOrder(taskId, ids[0]);
    await showPdf(fo, { pages: [4], width: "page" });
    await endHidden();

    // ── The flight order ──
    await chapter("The flight order");
    await narrate("On the pilot's map, {the corridor} is drawn along the route, with the start and finish lines in red.", async () => {
      await zoomPdf(4, { y: 0.33, height: 0.32, x: 0.1, width: 0.8 });
    });
    await say("The marks along it count the minutes, so the pilot can check the time on every leg.", { aside: true });
    await say("Only the start and the finish have a time to meet. The turning points have none.", { aside: true });
    // The rules page on its own: zooming from the map page to another page leaves the window blank while it is drawn again
    await startHidden();
    await showPdf(fo, { pages: [1], width: "page" });
    await endHidden();
    await narrate("The {rules} on the first page give the corridor's width and its penalty.", async () => {
      await zoomPdf(1, { y: 0.41, height: 0.23, x: 0.04, width: 0.92 });
    });
    await say("Five seconds outside are free. After that, every second costs three points.", { aside: true });

    // ── Live map ──
    const replay = (id: number, extra = "") => `/competition-map/${contestId}/${taskId}?mode=playback&contestant=${id}${extra}`;
    const log = () => page.getByRole("list", { name: "Navigation log" });
    // The map flies to a gate when its row of the gates table is clicked (and the replay clock goes to its passage); the clock is
    // then set back to [time] with the replay slider, so that the map shows the gate's surroundings when Play is pressed
    const gateRow = (gate: string) => page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) }).getByRole("button").filter({ hasText: gate });
    const showGateFrom = async (gate: string, time: string, zoomSteps: number) => {
      await gateRow(gate).click();
      await page.waitForTimeout(2500);
      await page.getByRole("slider", { name: "Replay time" }).evaluate((element, value) => {
        const input = element as HTMLInputElement;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(value));
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }, new Date(time).getTime());
      await page.waitForTimeout(1000);
      // Closer, round the gate (the click has put it in the middle of the map): the keyboard zooms by whole steps, the wheel
      // by an amount that differs between a check and a recording
      await page.locator(".leaflet-container").focus();
      for (let step = 0; step < zoomSteps; step++) {
        await page.keyboard.press("Equal");
        await page.waitForTimeout(600);
      }
      await page.mouse.move(1750, 950);
      await page.waitForTimeout(1500);
    };
    const openReplay = async (url: string, ready = log()) => {
      await page.goto(url);
      await page.locator(".leaflet-container").waitFor();
      await ready.waitFor();
      await page.waitForTimeout(2500);
    };

    await startHidden();
    await openReplay(replay(ids[0], `&time=${encodeURIComponent(finished)}`));
    await endHidden();
    await chapter("Three flights");
    await camera("wide");
    await say("Three generated pilots have flown the task. Here is the first one's log.", { aside: true });
    await narrate("{Start and finish} have a required time, met to the second. The turning points have only the time they were passed.", async () => {
      await highlight(page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) }), { durationMs: 4000 });
    });

    await startHidden();
    await openReplay(replay(ids[1], `&speed=4&time=${encodeURIComponent(second)}`));
    await showGateFrom("WP 2", second, 3);
    await endHidden();
    await narrate("The second pilot drifted out near the second point. {Press Play}.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("Watch the track cross the edge of the corridor, and come back in.", { wait: false, aside: true });
    await pause(9000);
    await narrate("{Twenty seconds} outside: five are free, and fifteen at three points make 45.", async () => {
      await highlight(log().getByRole("button").filter({ hasText: /Outside corridor/ }), { durationMs: 4000 });
    });

    await startHidden();
    await openReplay(replay(ids[2], `&speed=12&time=${encodeURIComponent(third)}`));
    await showGateFrom("WP 3", third, 1);
    await endHidden();
    await narrate("The third pilot flew wide on the way to the third point. {Press Play}.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("This time the pilot stays out for a long stretch before finding the corridor again.", { wait: false, aside: true });
    await pause(9000);
    await narrate("Two minutes outside: {every second} after the first five cost three points.", async () => {
      await highlight(log().getByRole("button").filter({ hasText: /Outside corridor/ }), { durationMs: 4000 });
    });
    await camera("auto");

    // ── Result ──
    await startHidden();
    await openReplay(`/competition-map/${contestId}/${taskId}?mode=playback&time=${encodeURIComponent(finished)}`, page.getByRole("list", { name: "Ranking" }));
    await endHidden();
    await chapter("The result");
    await narrate("{The ranking} adds up the penalty points. The fewest wins.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say("A line from start to finish, one corridor width, and two timed gates: that is an ANR route. Next, a poker run.", { aside: true });
  },
});
