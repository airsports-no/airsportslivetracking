import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A5 Unknown legs";
const CONTEST = "Starmoen Training Day";

// The route, as latitude and longitude near Hamar. Three segments, so two connections.
//
//   Segment 1: SP, TP1 (straight), TP2 (a curved leg). The pilot leaves it in the middle of the curve.
//   Segment 2: TP3, TP4, TP5 (straight legs). The pilot leaves it in the middle of the first leg.
//   Segment 3: TP6, FP.
//   Connection 1 has two unknown legs (a further unknown-leg point, C1), connection 2 has one, with a hidden gate on it.
//
// Every segment except the last is drawn on past the place where the pilot leaves it. Legs 5 to 7 km, turns of 40 to 80
// degrees: the editor does not warn about turns or short legs. Everything is below the toolbar and the banner at zoom 12
// around VIEW (the map snaps to whole zoom levels), and the whole route fits one screen.
const VIEW = [60.83, 11.36, 12] as const;
const ZOOM = VIEW[2];
const SP = [60.79, 11.14] as const;
const TP1 = [60.835, 11.2] as const;
const TP2 = [60.805, 11.3] as const; // end of the curved leg
const TP3 = [60.85, 11.38] as const;
const TP4 = [60.87, 11.5] as const;
const TP5 = [60.84, 11.58] as const;
const TP6 = [60.8, 11.47] as const;
const FP = [60.775, 11.57] as const;
// Where the further unknown-leg point is dragged to, so that the two unknown legs have different courses
const C1_MOVED = [60.868, 11.3] as const;

// The editor's curve: the control point is 0.2 of the chord to the side, in degrees (createBackboneRoutePoint)
const curveAt = (a: readonly number[], b: readonly number[], t: number): [number, number] => {
  const controlLat = (a[0] + b[0]) / 2 + (b[1] - a[1]) * 0.2;
  const controlLng = (a[1] + b[1]) / 2 - (b[0] - a[0]) * 0.2;
  const u = 1 - t;
  return [u * u * a[0] + 2 * u * t * controlLat + t * t * b[0], u * u * a[1] + 2 * u * t * controlLng + t * t * b[1]];
};
const between = (a: readonly number[], b: readonly number[], t: number): [number, number] => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
];
// Where a point is on the screen at the zoom, in pixels (web mercator), for a drag
const pixels = (lat: number, lng: number, zoom: number): [number, number] => {
  const scale = 256 * 2 ** zoom;
  const sine = Math.sin((lat * Math.PI) / 180);
  return [(scale * (lng + 180)) / 360, scale * (0.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI))];
};

// The unknown-leg points: in the middle of the curved leg of segment 1, and in the middle of the first leg of segment 2.
// Clicked on the route's line, as the pilot's place of leaving it.
const U1 = curveAt(TP1, TP2, 0.5);
const U2 = between(TP3, TP4, 0.5);
// The further point is clicked on the first unknown leg, a third of the way along (the middle is covered by the leg's
// length label), then dragged to C1_MOVED
const C1 = between(U1, TP3, 0.35);
// The hidden gate: in the middle of the unknown leg that ends at TP6
const HG = between(U2, TP6, 0.5);

export default defineTutorial({
  title: "Task 2.A5 Navigation with unknown legs",
  subtitle: "Draw the segments, connect them with unknown legs, make the task, and see what the contestants get.",
  series: "Route creation",
  next: "",
  description: [
    "Navigation with unknown legs (CIMA task 2.A5) is a navigation task where part of the route is hidden from the pilots. " +
      "They follow segments drawn on their map, and somewhere along a segment they must recognise a ground feature from a " +
      "photo. The photo gives the course to turn onto, and that leg, the unknown leg, is not on the map.",
    "This tutorial is for contest organisers. It builds such a task in Air Sports Live Tracking from an empty map: the " +
      "route in the route editor, the navigation task, and a flight on it. It then shows the task from the other side: " +
      "the flight order the contestants receive, and the live map as the organiser and as the spectators see it.",
    "The route editor's guide takes you through the steps in order, so you do not need to know the task's rules by heart " +
      "to set one up.",
  ],
  learn: [
    "Draw the segments the contestants see, with straight and curved legs",
    "Connect the segments by choosing where the pilot leaves each one",
    "Put two unknown legs in a row, each with its own photo and course",
    "Place hidden gates on the unknown legs",
    "Create the navigation task and read the contestants' flight order: the map and the unknown-leg photos",
    "Follow a flight on the live map, with the secret elements shown and hidden",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "Task guide, 2.A5 navigation with unknown legs", url: "airsports.no/docs/11_CIMA_Task_Guide" },
    { label: "Routes and tasks", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  // What the tutorial creates, deleted before every recording so the replay does not find two of them. The fictional pilots
  // are not listed: tutorial_flights replaces its own pilots of a task by itself, and removes those of deleted tasks.
  cleanUp: {
    routes: [ROUTE],
    navigationTasks: [ROUTE],
    contest: CONTEST,
  },
  startUrl: "/routeeditor/create",
  async run() {
    await say(
      "This tutorial builds a route for task 2.A5, navigation with unknown legs. Then it makes the task and shows what the contestants get.",
      { aside: true },
    );

    // ── Phase: Choose the task ──
    await chapter("Choose the task");
    await say("A new route starts with a question: what is this route for?", { aside: true });
    await narrate("Choose {2.A5, navigation with unknown legs}.", async () => {
      await page.getByRole("button", { name: /2\.A5 Navigation with unknown legs/ }).click();
    });

    // ── Phase: The guide ──
    await chapter("The guide");
    await map.view(...VIEW);
    await narrate(
      "The guide lists what the route needs. You {draw the segments the contestants see} first, then connect them with unknown legs.",
      async () => {
        await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Step 1: the segments", durationMs: 4000 });
      },
    );
    await say(
      "The reason for this order is that what you draw is exactly what the contestants get. A bend can never give a point away.",
      { aside: true },
    );

    // ── Phase: The first segment ──
    await chapter("The first segment");
    await narrate("The first segment starts at {the starting point}. Click {its first waypoints}.", async () => {
      await map.click(...SP);
      await map.click(...TP1);
    });
    await narrate("For a curved leg, {tick Add Curved Leg} before the {curve's end}.", async () => {
      await page.getByRole("checkbox", { name: "Add Curved Leg" }).check();
      await map.click(...TP2);
      await page.getByRole("checkbox", { name: "Add Curved Leg" }).uncheck();
    });
    await say(
      "Draw each segment on past the place where the pilot will leave it. The rest of the segment is what hides that place.",
      { aside: true },
    );

    // ── Phase: More segments ──
    await chapter("More segments");
    const newSegment = page.locator('[data-step="route_waypoint"]').getByRole("button", { name: /new segment/i });
    await narrate("To end a segment, {press Start a new segment}, then {click where the next one begins}.", async () => {
      await newSegment.click();
      await map.click(...TP3);
    });
    await narrate(
      "The map marks where each segment starts and ends. There is no leg between the two segments: the pilot has to find the way across with the photos.",
      async () => {
        await map.click(...TP4);
        await map.click(...TP5);
      },
    );
    await newSegment.click();
    await map.click(...TP6);
    await narrate("The last segment ends at {the finish point}.", async () => {
      await map.click(...FP);
    });
    await page.locator('[data-step="route_waypoint"]').getByRole("button", { name: "Done, next step" }).click();

    // ── Phase: Connect the segments ──
    await chapter("Connect the segments");
    await narrate(
      "Now connect them. Click {on the first segment}, where the pilot leaves it. Here the pilot leaves in the middle of the curve.",
      async () => {
        await map.click(...U1);
        await overlay(
          "The pilot only knows that the unknown-leg point is somewhere along the segment.\nIt can be anywhere from directly after the last regular gate until the end of the drawn segment.",
          { title: "The unknown-leg point", position: "top-right", durationMs: 8000 },
        );
      },
    );
    await say(
      "The point is on the curve, and the unknown leg, shown dashed, runs from it to the start of the next segment. The rest of the curve is still drawn.",
      { aside: true },
    );
    await narrate("Do the same {for the second segment}. This time the pilot leaves in the middle of a straight leg.", async () => {
      await map.click(...U2);
    });
    await say("The unknown legs are only shown here, in the editor. The contestants see the segments, and nothing marks where the points are.", {
      aside: true,
    });

    // ── Phase: Two unknown legs in a row ──
    await chapter("Two unknown legs in a row");
    await say("One photo gives one course. For a second photo and a second course, you add a further unknown-leg point.", {
      aside: true,
    });
    await narrate("Press {Add a further point}.", async () => {
      await page
        .locator('[data-step="chained_unknown_leg_point"]')
        .getByRole("button", { name: "Add a further point" })
        .click();
    });
    await narrate("Then {click an unknown leg}.", async () => {
      await map.click(...C1);
    });
    await say(
      "The pilot flies the first course until they recognise the second photo, and then the new course, to the next segment.",
      { aside: true },
    );
    await page.keyboard.press("Escape");
    await say("An unknown leg is always one straight leg.", { aside: true });
    const from = pixels(...C1, ZOOM);
    const to = pixels(...C1_MOVED, ZOOM);
    await narrate("So {drag the point} to give the second leg its own course.", async () => {
      await map.drag(
        [
          [0, 0, 0],
          [(to[0] - from[0]) / 2, (to[1] - from[1]) / 2, 500],
          [to[0] - from[0], to[1] - from[1], 500],
        ],
        { at: [...C1], zoom: ZOOM },
      );
    });

    // ── Phase: Hidden gate ──
    await chapter("Hidden gate");
    await say("A hidden gate can lie on a segment or on an unknown leg.", { aside: true });
    await narrate("Choose {Hidden gate} in the toolbar and {click the unknown leg}.", async () => {
      await page.getByRole("button", { name: "Hidden gate", exact: true }).click();
      await map.click(...HG);
    });
    await page.keyboard.press("Escape");
    await say("The contestants do not see it, but passing it is checked.", { aside: true });

    // ── Phase: Save the route ──
    await chapter("Save the route");
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("Then {save it}. A route that is not yet connected can be saved too.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);

    // ── Phase: Create the task ──
    await chapter("Create the task");
    // The route list takes a moment to appear after the click: it is seen as "the route list" is said
    await narrate("{A route becomes a task} in the route list.", async () => {
      await page.getByRole("link", { name: "Back" }).click();
    });
    await narrate("{Find the route}.", async () => {
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    });
    await narrate("Then {press Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("Then {choose the task type}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "2.A5 Navigation with unknown legs", exact: true }).click();
    });
    await narrate("Choose {the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Then {name the task}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
    });
    await narrate("And {set its times}.", async () => {
      // Early today: the generated flights must be in the past, and then they are over by the time the video is recorded
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate(
      "{Display secrets} is ticked. That lets the live map show the hidden gate and the unknown legs, to those who may see them.",
      async () => {
        await highlight(page.getByRole("checkbox", { name: /Display secrets/ }), { durationMs: 3000 });
      },
    );
    await page.getByRole("button", { name: "Create navigation task" }).click();
    // The dialog opens a moment after the click: the sentence starts as the warning is shown, and the click is made as "continue" is said
    await narrate(
      "{The editor warns} about the corridor width at the curve. Only the air navigation race uses a corridor, so {continue}.",
      async () => {
        await highlight(page.locator(".alert-warning"), { durationMs: 2500 });
        await page.getByRole("button", { name: "Continue" }).click();
      },
    );
    // ── Hidden from the video: the page that loads (blank for a moment), a field of fictional pilots, and the real flight order
    // of the first ──
    await startHidden();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    const flown = await backend("tutorial_flights", [
      "--owner",
      account.email,
      "--task",
      ROUTE,
      "--contest",
      CONTEST,
      "--flights",
      "2",
      // "clean": the narration says the pilot crosses the hidden gate, so no errors (and the default recipe cannot make its
      // random errors on the points of a curve, see site-recipes.md)
      "--recipe",
      "clean",
      "--json",
    ]);
    await flightOrder(flown.task.id, flown.contestants[0].id);
    await endHidden();
    // ── Shown again ──

    // ── Phase: Flight order ──
    // The 20 MB flight order takes a while to draw: load it hidden, so that the line is not spoken over the task page
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [4], width: "page" });
    await endHidden();
    await chapter("Flight order");
    await say("Every contestant gets a flight order. This is the real one for the pilot we have just added to the task.", {
      aside: true,
    });
    await narrate("Page four is {the navigation map}. The contestants navigate by it during the flight.", async () => {
      await zoomPdf(4, { y: 0.35, height: 0.28, x: 0.15, width: 0.7 });
    });
    await say(
      "It shows the segments, exactly as you drew them, as separate pieces. Nothing marks the unknown-leg points, and nothing is drawn between the segments.",
      { aside: true },
    );
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [5], width: 0.62 });
    await endHidden();
    await narrate(
      "Next come the photos. There is one for each unknown-leg point, the further one too, and the number on a photo is the course to fly from it.",
      async () => {
        await highlight(await pdfRegion(5, { x: 0.04, y: 0.05, width: 0.92, height: 0.53 }), {
          label: "Unknown-leg photos",
          durationMs: 7000,
        });
      },
    );
    await narrate("In {photo management} you can replace these satellite pictures with real aerial photos.", async () => {
      await overlay("Photo management replaces a satellite picture with a real aerial photo.", {
        title: "Better photos",
        position: "bottom-right",
      });
    });

    // ── Phase: Live map with the secrets ──
    await chapter("Live map");
    await startHidden();
    await page.goto(`${flown.replay_path}&speed=12`);
    await page.locator(".leaflet-container").waitFor();
    await endHidden();
    // The replay runs while these are said: the pauses keep it playing
    await say(
      "On the live map, replay shows the flight. This is what you, the organiser, see: the unknown legs, the unknown-leg points and the hidden gate.",
      { wait: false, aside: true },
    );
    await pause(9000);
    await say("Watch the aircraft leave the first segment in the curve, and fly the two unknown legs to the next segment.", {
      wait: false,
      aside: true,
    });
    await pause(14000);

    // ── Phase: Live map without the secrets ──
    await chapter("Without the secrets");
    await narrate("Now {open the map settings}.", async () => {
      await page.getByRole("button", { name: "Map settings" }).click();
    });
    await narrate("And {turn the secret gates off}.", async () => {
      await page.getByRole("checkbox", { name: /^Secret gates/ }).uncheck();
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    });
    await say(
      "You now see what the contestants and spectators see. The hidden gate and the unknown legs are gone. Only the segments are left, and the aircraft flies across the gaps between them.",
      { wait: false, aside: true },
    );
    await pause(11000);
    await overlay("Untick Display secrets when you make the task, and the public never receives the secret gates at all.", {
      title: "Remember",
      position: "bottom-right",
      durationMs: 5000,
    });
    await say("The route is ready, and so is the task.", { aside: true });
  },
});
