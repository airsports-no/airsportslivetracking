import { defineTutorial } from "../src/runner/tutorial";

// A route of the video's own: a fictional, unique name, deleted before every recording
const ROUTE = "Editor tour route";

// A zigzag of four legs: start, three turn points and finish. Everything is below the toolbar and the banner at zoom 12
// around VIEW, and the whole route fits one screen (the same route as the first-test-task tutorial).
const ZOOM = 12;
const VIEW = [60.8, 11.315, ZOOM] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;
// Where the second turn point is dragged to, and the point added on the leg after it (dragged from the middle of the leg)
const TP2_MOVED = [60.775, 11.295] as const;
const LEG_MIDDLE = [(TP2_MOVED[0] + TP3[0]) / 2, (TP2_MOVED[1] + TP3[1]) / 2] as const;
const ADDED = [LEG_MIDDLE[0] - 0.022, LEG_MIDDLE[1]] as const;
// The curve handle starts in the middle of the leg and is dragged up and to the left
const BENT = [LEG_MIDDLE[0] + 0.03, LEG_MIDDLE[1] - 0.035] as const;
// A hidden gate on the first leg, a third of the way along (the leg's length label covers the middle)
const GATE_ON_LEG = [SP[0] + (TP1[0] - SP[0]) * 0.35, SP[1] + (TP1[1] - SP[1]) * 0.35] as const;
// The two ends of the take-off gate, below the start, and of the landing gate, below the finish
const TAKEOFF = [[60.752, 11.1], [60.752, 11.14]] as const;
const LANDING = [[60.775, 11.49], [60.775, 11.53]] as const;

// Where a point is on the screen at the zoom, in pixels (web mercator), for a drag
const pixels = (lat: number, lng: number, zoom: number): [number, number] => {
  const scale = 256 * 2 ** zoom;
  const sine = Math.sin((lat * Math.PI) / 180);
  return [(scale * (lng + 180)) / 360, scale * (0.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI))];
};
// The width field of the selected point's settings (the gate widths window has a field like it)
const pointWidth = () => page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input");
// Drags whatever is at [from] to [to]: a point, a leg's blue dot, a curve's handle
const dragPoint = async (from: readonly number[], to: readonly number[]) => {
  const a = pixels(from[0], from[1], ZOOM);
  const b = pixels(to[0], to[1], ZOOM);
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  await map.drag(
    [
      [0, 0, 0],
      [dx / 2, dy / 2, 450],
      [dx, dy, 450],
    ],
    { at: [from[0], from[1]], zoom: ZOOM },
  );
};

export default defineTutorial({
  title: "The route editor",
  subtitle: "Place, move and delete points, curve a leg, set gate widths, add gates, choose the map, and save the route.",
  series: "Route creation",
  next: "One route, four tasks",
  description: [
    "The route editor is where every route in Air Sports Live Tracking is drawn. A route is the path of the task: a start, turning points and a finish, " +
      "with the gates, hidden gates, photos and zones that the task type needs. Once saved, one route can be used for tasks in any of your contests.",
    "This video is for anyone who is going to draw a route, whatever the task. It starts from the route list, chooses Precision as the simplest example, " +
      "and places the points with the guide, which also marks the route as made for that task. It then moves, adds, deletes and undoes, curves a leg, sets the width of a gate, adds a hidden gate, " +
      "a take-off gate and a landing gate, changes the map, checks that the route is valid, names and saves it, and finds it again in the list.",
    "The later videos use these tools to draw the routes of each task type.",
  ],
  learn: [
    "Start a route from the route list and use the guide for the task you choose",
    "Place the start, turning points and finish, and read the labels and leg lengths",
    "Move, insert and delete points, and undo and redo a change",
    "Curve a leg, and set the width of one gate or of many at once",
    "Add hidden, take-off and landing gates",
    "Choose the map, check that the route is valid, save it and find it again in the list",
  ],
  links: [
    { label: "The route list", url: "/routeeditor/" },
    { label: "A new route", url: "/routeeditor/create" },
    { label: "Route creation and task configuration", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
    { label: "How the platform works", url: "airsports.no/docs/00_How_ASLT_Works" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
  ],
  cleanUp: {
    routes: [ROUTE],
  },
  startUrl: "/routeeditor/",
  async run() {
    // The route list shows every route of the account, among them those other videos made: the video starts with the search already
    // filled in, so that only the seeded routes of the Starmoen contests are listed
    await startHidden();
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill("Starmoen");
    await page.getByRole("link", { name: "Edit route" }).first().waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Phase: The route list ──
    await chapter("The route list");
    await narrate("The editor is under {Route editor} in the top bar.", async () => {
      await highlight(page.getByRole("link", { name: "Route editor", exact: true }), { durationMs: 2500 });
    });
    await say("The list holds the routes you can edit, one tile for each, with the number of waypoints and the length.", { aside: true });
    await narrate("{The search box} finds a route by its name.", async () => {
      await highlight(page.getByRole("searchbox", { name: "Search routes by name" }), { durationMs: 2500 });
    });
    await narrate("{Import route} is for a route that was made elsewhere.", async () => {
      await highlight(page.getByRole("link", { name: "Import route" }), { durationMs: 3000 });
    });
    await narrate("To draw a new route, press {Create new route}.", async () => {
      await page.getByText("Create new route").click();
    });

    // ── Phase: Start with a task ──
    await chapter("Start with a task");
    await say("The editor first asks what the route is for. The guide that follows depends on the answer, and the route is marked as made for that task.", { aside: true });
    await narrate("{Build without a guide} is for those who want to place everything themselves.", async () => {
      await highlight(page.getByRole("button", { name: "Build without a guide" }), { durationMs: 3000 });
    });
    await narrate("For this tour, choose {Precision}: a start, turn points and a finish.", async () => {
      await page.getByRole("button", { name: /^Precision/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide on the left lists {what the task needs}, and how many of each you have placed.", async () => {
      await highlight(page.locator('[data-step="route_waypoint"]'), { durationMs: 3500 });
    });
    await narrate("A banner over the map says {what a click does} now. Escape stops the tool.", async () => {
      await highlight(page.getByTestId("map-mode-banner"), { durationMs: 3500 });
    });

    // ── Phase: Place the points ──
    await chapter("Place the points");
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then click {each turning point} in the order they are flown.", async () => {
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
    });
    await narrate("And click {the finish}.", async () => {
      await map.click(...FP);
    });
    await say("The first point is the start and the last is the finish. The editor labels them and every point between.", { aside: true });
    await narrate("Each leg shows its length, and {the total} is added up here.", async () => {
      await highlight(page.getByText("Total Route Length").locator(".."), { durationMs: 3500 });
    });
    await narrate("A step with no fixed number ends when you press {Done, next step}.", async () => {
      await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();
    });
    await narrate("The guide ticks it off: {all required steps are done}.", async () => {
      await highlight(page.locator('div[role="status"]').filter({ hasText: "All required steps are done." }), { durationMs: 3000 });
    });

    // ── Phase: Change the route ──
    await chapter("Move, add and delete");
    await narrate("To change the route, choose {Select}. A click on a point selects it, and a drag moves it.", async () => {
      await page.getByRole("button", { name: "Select", exact: true }).click();
    });
    await narrate("So {drag a turning point} to move it. The lengths of its legs follow.", async () => {
      await dragPoint(TP2, TP2_MOVED);
      // The leg's blue dot is drawn again at the middle of the new leg: it must be there before it is pressed
      await page.waitForTimeout(600);
    });
    await narrate("The blue dot in the middle of a leg adds a point: {drag it} away from the leg.", async () => {
      await dragPoint(LEG_MIDDLE, ADDED);
    });
    await narrate("Press {Undo} to take the change back.", async () => {
      await page.getByRole("button", { name: "Undo" }).click();
    });
    await narrate("And {Redo} to bring it back again.", async () => {
      await page.getByRole("button", { name: "Redo" }).click();
    });
    await narrate("To delete a point, {click it}.", async () => {
      await map.click(...ADDED);
    });
    await narrate("The sidebar shows its settings. Press {Delete Point}.", async () => {
      await page.getByRole("button", { name: "Delete Point" }).click();
    });
    await narrate("{Reverse} turns the whole route round, so that the finish becomes the start.", async () => {
      await highlight(page.getByRole("button", { name: "Reverse" }), { durationMs: 3000 });
    });
    await narrate("{Renumber} gives the points their names again, in order, after you have added or deleted some.", async () => {
      await highlight(page.getByRole("button", { name: "Renumber" }), { durationMs: 3500 });
    });

    // ── Phase: Curved legs ──
    await chapter("Curved legs");
    await say("A leg can be curved. It is the leg that ends at the point you select.", { aside: true });
    await narrate("Select {the point at the end of a leg}.", async () => {
      await map.click(...TP3);
    });
    await narrate("Press {Make Curved}.", async () => {
      await page.getByRole("button", { name: "Make Curved" }).click();
    });
    await narrate("Then {drag the handle} in the middle of the leg to bend it.", async () => {
      await dragPoint(LEG_MIDDLE, BENT);
    });
    await narrate("{Make Straight} takes the curve away again.", async () => {
      await page.getByRole("button", { name: "Make Straight" }).click();
    });
    await narrate("While you place points, the box {Add Curved Leg} curves the next leg as you place it.", async () => {
      await page.getByRole("button", { name: "Backbone", exact: true }).click();
      await highlight(page.getByText("Add Curved Leg"), { durationMs: 3500 });
    });
    await page.getByRole("button", { name: "Select", exact: true }).click();

    // ── Phase: Gate widths ──
    await chapter("Gate widths");
    await say("Every point of the route is a gate, and every gate has a type and a width.", { aside: true });
    await narrate("{Click a point} to see its settings.", async () => {
      await map.click(...TP1);
    });
    await narrate("The {type} says what the point is: a start, a turning point, a hidden gate or a finish, among others.", async () => {
      await highlight(page.locator("select.select-bordered"), { durationMs: 4000 });
    });
    await narrate("The {width} is the width of the gate, in nautical miles. The shaded circle on the map shows it.", async () => {
      await highlight(pointWidth(), { durationMs: 4000 });
    });
    await narrate("{Change it}, and the circle changes with it.", async () => {
      await pointWidth().fill("0.5");
    });
    await narrate("{Closing} the point's settings shows the list of the whole route again.", async () => {
      await page.locator('button[title="Close"]').click();
    });
    await narrate("To set many gates at once, open {More}.", async () => {
      await page.getByRole("button", { name: "More actions" }).click();
    });
    await narrate("And choose {Gate widths}.", async () => {
      await page.getByRole("menuitem", { name: "Gate widths" }).click();
    });
    await narrate("Choose which gates: {all of them}, or only the turning points, for instance.", async () => {
      await page.getByRole("button", { name: "Turning points only" }).click();
    });
    await narrate("Write {the new width}.", async () => {
      await page.getByLabel("New width (NM)").fill("0.6");
    });
    await narrate("And {apply it} to them all.", async () => {
      await page.getByRole("button", { name: /^Apply to/ }).click();
    });
    await say("In some task types the width of the gates also sets the width of the corridor. A later video shows this.", { aside: true });
    await page.locator("dialog").getByRole("button", { name: "Close", exact: true }).click();

    // ── Phase: Hidden, take-off and landing gates ──
    await chapter("Hidden, take-off and landing gates");
    await narrate("A hidden gate lies on a leg. Choose {Hidden gate}.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
    });
    await narrate("Then click {the leg}.", async () => {
      await map.click(...GATE_ON_LEG);
    });
    await page.keyboard.press("Escape");
    await say("The pilots do not see it, but passing it is checked. The map calls it a secret gate, which is the older name.", {
      wait: false,
      aside: true,
    });
    await pause(6500);
    await narrate("A take-off gate is a line across the runway. Choose {Take-off}.", async () => {
      await page.getByRole("button", { name: "Take-off", exact: true }).click();
    });
    await narrate("Then click {the two ends} of the line.", async () => {
      await map.click(...TAKEOFF[0]);
      await map.click(...TAKEOFF[1]);
    });
    await page.keyboard.press("Escape");
    await narrate("A landing gate works the same way. Choose {Landing}.", async () => {
      await page.getByRole("button", { name: "Landing", exact: true }).click();
    });
    await narrate("Then click {the two ends}.", async () => {
      await map.click(...LANDING[0]);
      await map.click(...LANDING[1]);
    });
    await page.keyboard.press("Escape");

    // ── Phase: Other tools ──
    await chapter("The other tools");
    await say("The rest of the toolbar places the elements of particular tasks. Other videos use them.", { aside: true });
    await narrate("{Catalogue} places the free turn points of the contract navigation task.", async () => {
      await highlight(page.getByRole("button", { name: "Catalogue", exact: true }), { durationMs: 3500 });
    });
    await narrate("{Photo} marks a place that a photo shows, for the tasks where pilots look for photos.", async () => {
      await highlight(page.getByRole("button", { name: "Photo", exact: true }), { durationMs: 3500 });
    });
    await narrate("And {Zone} draws a penalty or prohibited area. The zones video covers it.", async () => {
      await highlight(page.getByRole("button", { name: "Zone", exact: true }), { durationMs: 3500 });
    });

    // ── Phase: The map ──
    await chapter("The map");
    await narrate("The {map selector} chooses what is under the route. Press it to open the list.", async () => {
      await page.getByRole("button", { name: /^Map selector/ }).click();
    });
    await narrate("Choose {Google Satellite}, for instance, to see the ground.", async () => {
      await page.getByLabel("Google Satellite").check();
    });
    await narrate("The {mouse wheel} zooms the map, and a drag on the empty map moves it.", async () => {
      await map.wheel(
        [
          [1100, 600, -300, 250],
          [1100, 600, -300, 250],
        ],
        { to: 13 },
      );
    });
    await narrate("Choose {the street map} again.", async () => {
      await page.getByLabel("OpenStreetMap").check();
    });
    await page.getByRole("button", { name: /^Map selector/ }).click();
    await map.view(...VIEW);

    // ── Phase: Check, name and save ──
    await chapter("Check, name and save");
    await narrate("At the top of the list, {Route Valid} means that the editor has found nothing wrong.", async () => {
      await highlight(page.getByText("Route Valid"), { durationMs: 3000 });
    });
    await say("If something is wrong, a box called Route Issues lists it instead. Below are the points, and the gates, photos and zones.", { aside: true });
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("The {settings} show which kinds of task the route suits.", async () => {
      await page.getByRole("button", { name: "Settings", exact: true }).click();
    });
    await narrate("The task you chose in the guide is {already ticked} as the one the route is made for. The list of routes shows it.", async () => {
      await highlight(page.locator("#task-type-legacy_precision").locator("xpath=.."), { durationMs: 4000 });
    });
    await say("Tick more tasks here if the route should be offered for them too.", { aside: true });
    await narrate("Then {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await say("The route is saved, and stays in your list of routes.", { aside: true });

    // ── Phase: Find it again ──
    await chapter("Find it again");
    await narrate("{Back} returns to the list.", async () => {
      await highlight(page.getByRole("link", { name: "Back" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Back" }).click();
    await page.getByRole("searchbox", { name: "Search routes by name" }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("{Search for the name}.", async () => {
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    });
    await narrate("The tile says what the route is {made for}, and below it what else it suits.", async () => {
      await highlight(page.getByTestId("tags-Made for"), { durationMs: 3500 });
    });
    // The caption covers the lower half of the tile: the second row is shown after the line, without a caption
    await highlight(page.getByTestId("tags-suits"), { durationMs: 2500 });
    await pause(2500);
    await narrate("Press {Edit route} to open it again.", async () => {
      await highlight(page.getByRole("link", { name: "Edit route" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Edit route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.getByRole("textbox", { name: "Route Name" }).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await say("The route opens as you left it. Change what you like and save again.", { aside: true });
    await say("Next, one route is used for four different tasks.", { aside: true });
  },
});
