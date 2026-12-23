import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const ROUTE = "Starmoen Zone Route";
const CONTEST = "Zone Fly-In";
const TASK_ONE = "Zones race";
const TASK_TWO = "Zones race, narrow gate";

// The zigzag of the two videos before (four legs of 3.8 NM): SP, three turning points and FP. Every gate is wide, so that a pilot has
// room to leave the line: 1.5 NM at the turning points, 1 NM at the start and the finish
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;
const WIDTHS: [readonly [number, number], string][] = [
  [SP, "1"],
  [TP1, "1.5"],
  [TP2, "1.5"],
  [TP3, "1.5"],
  [FP, "1"],
];

type Pt = readonly [number, number];
// The zones, drawn at zoom 13 around the gate they belong to (the corners are worked out from the legs: see the notes of the video)
// Inner corner: inside the right turn at WP 2, where a pilot would cut the corner. Prohibited.
const INNER: Pt[] = [[60.80815, 11.21036], [60.80722, 11.19948], [60.80256, 11.19836], [60.80396, 11.21468]];
// Village: over a village inside the left turn at WP 3, on the chord a pilot takes when the turn is cut. Penalty.
const VILLAGE: Pt[] = [[60.79376, 11.30037], [60.79047, 11.29738], [60.78718, 11.31252], [60.79046, 11.31551]];
// Narrows: along the outer side of the last leg, taking the outer part of the wide corridor. Penalty.
const NARROWS: Pt[] = [[60.82794, 11.41045], [60.8323, 11.41561], [60.81926, 11.46185], [60.8149, 11.4567]];
// Glider site: across the first leg. Information.
const GLIDERS: Pt[] = [[60.78511, 11.14254], [60.77933, 11.15664], [60.79311, 11.18031], [60.79889, 11.16621]];
// The zone drawn by mistake (and deleted)
const MISTAKE: Pt[] = [[60.8172, 11.2385], [60.8142, 11.2475], [60.8182, 11.2545]];

// Where a point is on the screen at the zoom, in pixels (web mercator), for a drag
const pixels = (lat: number, lng: number, zoom: number): [number, number] => {
  const scale = 256 * 2 ** zoom;
  const sine = Math.sin((lat * Math.PI) / 180);
  return [(scale * (lng + 180)) / 360, scale * (0.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI))];
};
// Drags whatever is at [from] to [to] (a corner of a zone, or the zone itself)
const dragPoint = async (from: readonly number[], to: readonly number[], zoom: number) => {
  const a = pixels(from[0], from[1], zoom);
  const b = pixels(to[0], to[1], zoom);
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  await map.drag(
    [
      [0, 0, 0],
      [dx / 2, dy / 2, 450],
      [dx, dy, 450],
    ],
    { at: [from[0], from[1]], zoom },
  );
};
const centre = (corners: readonly Pt[]): Pt => [
  corners.reduce((sum, c) => sum + c[0], 0) / corners.length,
  corners.reduce((sum, c) => sum + c[1], 0) / corners.length,
];
const shifted = (corners: readonly Pt[], dLat: number, dLng: number): Pt[] => corners.map((c) => [c[0] + dLat, c[1] + dLng] as Pt);

const pointWidth = () => page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input");
// The Edit Zone panel of the sidebar
const zoneName = () => page.locator("label", { hasText: "Name" }).locator("xpath=following-sibling::input");
const zoneType = () => page.locator("label", { hasText: "Type" }).locator("xpath=following-sibling::select");
const zoneList = () => page.locator("h3", { hasText: "Zones" }).locator("xpath=following-sibling::ul");
const closePanel = () => page.locator('button[title="Close"]');

export default defineTutorial({
  title: "Penalty and prohibited zones",
  subtitle: "Draw zones on a route, see what each costs, and use them to make a task more interesting.",
  series: "Route creation",
  next: "Sign up for a flight",
  description: [
    "A route is the same for every pilot: the same gates in the same order. Zones are areas drawn on the route that give the pilots something to decide. " +
      "A prohibited zone costs a fixed penalty each time a pilot enters it for longer than the grace time. A penalty zone may be entered, but each second inside, after the grace time, costs points. " +
      "An information zone only marks something on the map.",
    "This video is for organisers. It draws zones in the route editor, shows how to name, reshape, move and delete them, and then makes an Air Sports Race task from the route and flies generated pilots through the zones, " +
      "so the cost appears in the score log. Three ideas follow: a prohibited zone inside a turn so the corner cannot be cut, a penalty zone over a village on the shortcut, and a penalty zone that narrows a wide corridor. " +
      "It ends with the zones on the pilot's flight order.",
    "The zones travel with the route into every task made from it, and the cost comes from the task's scorecard.",
  ],
  learn: [
    "Draw a zone in the route editor, and name it, reshape it, move it and delete it",
    "Choose between prohibited, penalty and information zones",
    "Read what a zone costs in the live map's score log",
    "Stop a corner being cut with a prohibited zone",
    "Price a shortcut, or narrow a wide corridor, with a penalty zone",
    "See the zones on the pilot's flight order",
  ],
  links: [
    { label: "The route editor", url: "/routeeditor/" },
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
    // ── Hidden: the contest and the route of the video ──
    await startHidden();
    await page.goto("/display/contest/create/");
    await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    await page.locator("#id_start_time").fill(`${day(0)}T06:00`);
    await page.locator("#id_finish_time").fill(`${day(0)}T18:00`);
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.goto("/routeeditor/");
    await page.getByText("Create new route").click();
    await page.getByRole("button", { name: /^Precision/ }).click();
    await map.view(60.8, 11.315, 12);
    for (const point of [SP, TP1, TP2, TP3, FP]) await map.click(point[0], point[1]);
    await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    await page.getByRole("button", { name: "Select", exact: true }).click();
    for (const [point, width] of WIDTHS) {
      await map.click(point[0], point[1]);
      await pointWidth().fill(width);
      await closePanel().click();
    }
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    for (const id of ["legacy_airsports", "legacy_airsport_challenge"]) await page.locator(`#task-type-${id}`).check();
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);

    const search = async () => {
      await page.goto("/routeeditor/");
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
      await page.getByRole("button", { name: "Create task" }).waitFor();
      await page.getByTestId("tags-Made for").waitFor();
      await page.mouse.move(1750, 950);
      await page.waitForTimeout(800);
    };
    const openEditor = async () => {
      await page.getByRole("link", { name: "Edit route" }).click();
      await page.waitForURL(/\/routeeditor\/edit\/\d+/);
      await page.getByRole("textbox", { name: "Route Name" }).waitFor();
      await page.waitForTimeout(1500);
    };
    // A task of the route in the contest, made through the dialog, and generated pilots on it
    const makeTask = async (name: string) => {
      await search();
      await page.getByRole("button", { name: "Create task" }).click();
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("Air Sports Race", { exact: true }).click();
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.keyboard.insertText(CONTEST);
      await page.getByRole("option", { name: CONTEST }).click();
      await page.getByLabel("Rounded corners").check();
      await page.getByRole("button", { name: "Next" }).click();
      await page.getByRole("textbox", { name: "Name" }).fill(name);
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
      await page.waitForTimeout(1500);
      await page.getByRole("button", { name: "Create navigation task" }).click();
      await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
      return Number(page.url().match(/\/task\/(\d+)/)![1]);
    };
    // Draws a zone with the tool (the corners, then the first one again), leaving the new zone unselected
    const draw = async (corners: readonly Pt[]) => {
      await page.getByRole("button", { name: "Zone", exact: true }).click();
      for (const c of corners) await map.click(c[0], c[1]);
      await map.click(corners[0][0], corners[0][1]);
    };
    await search();
    await endHidden();

    await chapter("Introduction");
    await narrate("Every pilot who flies a task flies the {same route}: the same gates, in the same order. Zones are what you add when you want the pilots to make a choice.", async () => {
      await highlight(page.getByTestId("tags-Made for"), { durationMs: 4000 });
    });
    await say("Two kinds cost points. A prohibited zone is an area the pilots must not enter, and entering it costs a fixed penalty. A penalty zone may be entered, but every second inside costs points.", { aside: true });
    await say("A third kind, the information zone, costs nothing. This video draws all three, and uses them to make a task more interesting.", { aside: true });
    await startHidden();
    await openEditor();
    await endHidden();

    // ── Phase: Drawing a zone ──
    await chapter("Drawing a zone");
    await map.view(60.8065, 11.2035, 14);
    const WRONG_AT = 2;
    const DRAWN = shifted(INNER, -0.0035, 0.0055);
    const drawnWrong = DRAWN.map((c, i) => (i === WRONG_AT ? ([c[0] - 0.0025, c[1] - 0.004] as Pt) : c));
    await narrate("Open the {Zone} tool.", async () => {
      await page.getByRole("button", { name: "Zone", exact: true }).click();
    });
    await narrate("Click {the corners} of an area inside the turn at the second gate.", async () => {
      for (const c of drawnWrong) await map.click(c[0], c[1]);
    });
    await narrate("Then {click the first corner again} to close it.", async () => {
      await map.click(drawnWrong[0][0], drawnWrong[0][1]);
    });
    await narrate("{Click the zone} to select it.", async () => {
      const c = centre(drawnWrong);
      await map.click(c[0], c[1]);
    });
    await narrate("Give it {a name}.", async () => {
      await zoneName().fill("Inner corner");
    });
    await narrate("Choose {penalty}.", async () => {
      await zoneType().selectOption("penalty");
    });
    await narrate("Or {information}.", async () => {
      await zoneType().selectOption("info");
    });
    await narrate("This one should be {prohibited}.", async () => {
      await zoneType().selectOption("prohibited");
    });
    await narrate("Drag {a corner} to reshape it.", async () => {
      await dragPoint(drawnWrong[WRONG_AT], DRAWN[WRONG_AT], 14);
    });
    await narrate("And drag {the zone} to move all of it.", async () => {
      await dragPoint(centre(DRAWN), centre(INNER), 14);
    });
    await narrate("{Close} the panel.", async () => {
      await closePanel().click();
    });
    await narrate("A zone drawn by {mistake}", async () => {
      await draw(MISTAKE);
    });
    await narrate("is removed with {Delete Zone}.", async () => {
      const c = centre(MISTAKE);
      await map.click(c[0], c[1]);
      await page.getByRole("button", { name: "Delete Zone" }).click();
    });
    await map.view(60.7905, 11.3085, 14);
    await narrate("Now {draw} a second zone over the village, inside the next turn.", async () => {
      await draw(VILLAGE);
    });
    await narrate("{Select it}.", async () => {
      const c = centre(VILLAGE);
      await map.click(c[0], c[1]);
    });
    await narrate("{Name it}, and make it a penalty zone.", async () => {
      await zoneName().fill("Village");
      await zoneType().selectOption("penalty");
    });
    await closePanel().click();
    await zoneList().scrollIntoViewIfNeeded();
    await narrate("{Save the route}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForTimeout(1500);
    // ── Phase: What a zone costs ──
    await startHidden();
    const taskOne = await makeTask(TASK_ONE);
    const flownOne = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK_ONE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", "WP 2:700;WP 3:-700", "--json",
    ]);
    const idsOne: number[] = flownOne.contestants.map((c: any) => c.id);
    // The replay of one pilot, paused, with the pilot's log open
    const replayOf = (task: number, id: number, speed: number) => `/competition-map/${contestId}/${task}?mode=playback&speed=${speed}&contestant=${id}`;
    const gotoReplay = async (task: number, id: number, speed: number, entry: string) => {
      await page.goto(replayOf(task, id, speed));
      await page.locator(".leaflet-container").waitFor();
      if (entry) await page.getByText(entry).waitFor();
      await page.waitForTimeout(1500);
    };
    // The live map of the task, paused before the first take-off
    await page.goto(`/competition-map/${contestId}/${taskOne}?mode=playback&speed=10`);
    await page.locator(".leaflet-container").waitFor();
    await page.waitForTimeout(3000);
    await endHidden();
    await chapter("What a zone costs");
    await say("I have made an Air Sports Race task from this route, and flown three generated pilots through it. The zones come with the route, and the live map draws them.", { aside: true });
    await narrate("{The red one} is the prohibited zone, and {the orange one} is a penalty zone.", async () => {
      await highlight(page.locator(".leaflet-tooltip", { hasText: "Inner corner" }), { durationMs: 2500 });
      await highlight(page.locator(".leaflet-tooltip", { hasText: "Village" }), { durationMs: 2500 });
    });
    await say("In the Air Sports Race rules, entering a prohibited zone for more than five seconds costs 100 points, each time. Inside a penalty zone, each second after the first five costs one point.", { aside: true });
    await startHidden();
    await gotoReplay(taskOne, idsOne[1], 10, "Entered prohibited zone Inner corner");
    await endHidden();
    await narrate("The second pilot cut the corner. {Click this line of the log}: the prohibited zone cost 100 points.", async () => {
      await page.getByText("Entered prohibited zone Inner corner").click();
    });
    await narrate("{Zoom in} to see the track go through the zone.", async () => {
      await page.mouse.move(1136, 500);
      await page.mouse.wheel(0, -240);
    });
    await narrate("{Play} the flight on.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await pause(4000);
    await startHidden();
    await gotoReplay(taskOne, idsOne[2], 10, "");
    await endHidden();
    await narrate("The third pilot took a shortcut over the village. {Click this line}.", async () => {
      await page.getByText(/penalty zone Village/i).last().click();
    });
    await narrate("{Zoom in}.", async () => {
      await page.mouse.move(1136, 500);
      await page.mouse.wheel(0, -240);
    });
    await narrate("{Play} it.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await pause(4000);
    await startHidden();
    await gotoReplay(taskOne, idsOne[0], 10, "");
    await endHidden();
    await narrate("The first pilot flew the route as it was drawn, so its {other penalties} are zero: neither zone touches the line.", async () => {
      await highlight(page.getByText("Other penalties"), { durationMs: 3500 });
    });

    // ── Phase: Narrowing a corridor ──
    await startHidden();
    await search();
    await openEditor();
    await map.view(60.8225, 11.43, 14);
    await endHidden();
    await chapter("Narrowing a corridor");
    await say("The gates of this route are one and a half nautical miles wide, so a pilot has room on both sides of the line. A zone along one side takes part of that room away.", { aside: true });
    await narrate("{Draw} a zone along the outer side of the last leg.", async () => {
      await draw(NARROWS);
    });
    await narrate("{Select it}.", async () => {
      const c = centre(NARROWS);
      await map.click(c[0], c[1]);
    });
    await narrate("{Call it} Narrows, and make it a penalty zone.", async () => {
      await zoneName().fill("Narrows");
      await zoneType().selectOption("penalty");
    });
    await closePanel().click();
    await map.view(60.789, 11.161, 14);
    await say("A blue information zone costs nothing. It only marks something on the map, here a site where gliders fly.", { aside: true });
    await narrate("{Draw} one across the first leg.", async () => {
      await draw(GLIDERS);
    });
    await narrate("{Select it}.", async () => {
      const c = centre(GLIDERS);
      await map.click(c[0], c[1]);
    });
    await narrate("{Name it}, and choose information.", async () => {
      await zoneName().fill("Glider site");
      await zoneType().selectOption("info");
    });
    await closePanel().click();
    await narrate("{Save the route}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForTimeout(1500);

    // ── Phase: Flying them ──
    await startHidden();
    const taskTwo = await makeTask(TASK_TWO);
    const flownTwo = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK_TWO, "--contest", CONTEST, "--flights", "2",
      "--recipe", "paths", "--paths", "WP 4:-900", "--json",
    ]);
    const idsTwo: number[] = flownTwo.contestants.map((c: any) => c.id);
    await gotoReplay(taskTwo, idsTwo[1], 10, "");
    await endHidden();
    await chapter("Flying through them");
    await narrate("The second pilot flew along the outer side of the last leg. {Click this line}.", async () => {
      await page.getByText(/penalty zone Narrows/i).last().click();
    });
    await narrate("{Zoom in}.", async () => {
      await page.mouse.move(1136, 500);
      await page.mouse.wheel(0, -120);
    });
    await narrate("{Play} it.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await pause(4000);
    // The first pilot, from half a minute after the start gate, so that the track is about to reach the glider site
    await startHidden();
    const res = await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskTwo}/contestants/${idsTwo[0]}/score_data/`);
    const entries = (await res.json()).score_log_entries.map((e: any) => new Date(e.time).getTime()).sort((a: number, b: number) => a - b);
    const from = new Date(entries[0] + 60000).toISOString();
    await page.goto(`${replayOf(taskTwo, idsTwo[0], 10)}&time=${from}`);
    await page.locator(".leaflet-container").waitFor();
    await page.waitForTimeout(2500);
    await endHidden();
    const glider = page.locator('path[stroke="#3b82f6"][stroke-dasharray]').first();
    await narrate("The first pilot flew straight through the glider site, so its {other penalties} are zero.", async () => {
      await highlight(page.getByText("Other penalties"), { durationMs: 3500 });
    });
    await narrate("An information zone costs nothing, and the log does not mention it. {Zoom in} to see the track inside it.", async () => {
      const box = (await glider.boundingBox())!;
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, -720);
    });
    await pause(3000);

    // ── Phase: What the pilot sees ──
    await startHidden();
    const fo = await flightOrder(taskTwo, idsTwo[0]);
    await showPdf(fo, { pages: [1], width: 0.62 });
    await endHidden();
    await chapter("What the pilot sees");
    await narrate("The {rules} on the flight order say what the zones cost in this task.", async () => {
      await zoomPdf(1, { y: 0.54, height: 0.3, x: 0.04, width: 0.92 });
    });
    await say("A prohibited zone is a one-off penalty, and a penalty zone costs points for each second after the grace time, with no upper limit in this task.", { aside: true });
    await startHidden();
    await showPdf(fo, { pages: [4], width: "page" });
    await endHidden();
    await narrate("And the {map} shows every zone by its name and colour.", async () => {
      await zoomPdf(4, { y: 0.33, height: 0.29, x: 0.15, width: 0.75 });
    });
    await say("So the pilot can plan the flight round the zones before take-off.", { aside: true });

    // ── Phase: Close ──
    await chapter("Zones and the route");
    await say("Zones are part of the route, so they come into every task made from it. What they cost comes from the task's scorecard.", { aside: true });
    await say("Check those values before the flight day. The default Precision scorecard charges nothing for a prohibited zone, ANR charges 200, and the race and the challenge 100.", { aside: true });
    await say("Next, the pilot's side: how to sign up for a flight.", { aside: true });
  },
});
