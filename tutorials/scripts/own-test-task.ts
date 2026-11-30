import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "My first test route";
const TASK = "My first test task";
const CONTEST = "Starmoen Training Day";

// A zigzag of four legs of 3.8 NM with turns of 80 degrees: start, three turn points and the finish. Everything is below
// the toolbar and the banner at zoom 12 around VIEW, and the whole route fits one screen.
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;

export default defineTutorial({
  title: "Make and fly your own test task",
  subtitle: "Draw a short route, make a navigation task of it, fly it with the app and see your track and score.",
  series: "Getting started",
  next: "",
  description: [
    "A navigation task in Air Sports Live Tracking is a route, a set of scoring rules and a list of pilots with start times. " +
      "You can make a small one yourself, alone, and fly it with the phone app: nobody has to organise anything. " +
      "Everything you make stays private until you change its visibility.",
    "This video is for a pilot or club member who wants to try the platform. It draws a short precision route in the route " +
      "editor, makes a navigation task of it in a contest, shows where a pilot is added with a start time, and shows the " +
      "flight order the pilot receives. It then follows a flight on the live map, with the gate times and the score.",
    "The flight in the video is a generated flight of a fictional pilot. With the app, the live map shows your own track in the same way.",
  ],
  learn: [
    "Draw a short precision route with the route editor's guide",
    "Create a navigation task from the route, in a contest of your own",
    "Add a pilot to the task with a start time",
    "Read the flight order the pilot receives",
    "Follow a flight on the live map and read its gates and score",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
    { label: "Register for a navigation task", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "Contestant guide", url: "airsports.no/docs/02_Contestant_Guide" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  // What the tutorial creates, deleted before every recording. The fictional pilot is replaced by tutorial_flights itself.
  cleanUp: {
    routes: [ROUTE],
    navigationTasks: [TASK],
    contest: CONTEST,
  },
  startUrl: "/display/contest/create/",
  async run() {
    await say(
      "Here you make a small navigation task of your own, fly it with the phone app, and then look at your track and your score.",
      { aside: true },
    );

    // ── Phase: A contest ──
    await chapter("Start with a contest");
    await say(
      "Every task lives in a contest. You make one under My contests, with Create New Contest. A new contest is private: only you can see it.",
      { aside: true },
    );
    await narrate("Give it {a name}, and {the dates} it runs.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill("My first test contest");
      await page.locator("#id_start_time").fill(`${day(0)}T06:00`);
      await page.locator("#id_finish_time").fill(`${day(0)}T18:00`);
    });
    await say(
      "You also click its place on the map and press Submit. This video uses a contest that is already made, so the form stays as it is.",
      { aside: true },
    );

    // ── Phase: The route ──
    await chapter("Draw the route");
    await narrate("The route comes next. Open {the route editor}.", async () => {
      await page.getByRole("link", { name: "Route editor", exact: true }).click();
    });
    await narrate("Then {start a new route}.", async () => {
      await page.getByText("Create new route").click();
    });
    await narrate("The editor asks what the route is for. Choose {Precision}: a start, turn points and a finish.", async () => {
      await page.getByRole("button", { name: /^Precision/ }).click();
    });
    await map.view(...VIEW);
    await narrate("The guide shows what is still missing. {Click the start point}, then {each turn point}, and {the finish}.", async () => {
      await map.click(...SP);
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
      await map.click(...FP);
    });
    await say("The editor labels each point, and shows the length of every leg and of the whole route in nautical miles.", {
      aside: true,
    });
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("Then {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await say("The route is kept, and you can use it for tasks in any of your contests.", { aside: true });

    // ── Phase: The task ──
    await chapter("Make the task");
    await narrate("{A route becomes a task} in the route list.", async () => {
      await page.getByRole("link", { name: "Back" }).click();
    });
    await narrate("{Find your route}.", async () => {
      await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    });
    await narrate("Then {press Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose Precision} as the task type. It scores your timing at each gate.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "Precision", exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Then {name the task}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(TASK);
    });
    await narrate("And {set its start and finish time}.", async () => {
      // Early today: the generated flight must be in the past
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The {scorecard} is already chosen, and can be changed later.", async () => {
      await highlight(page.getByText("Scorecard", { exact: true }).first(), { durationMs: 3500 });
    });
    await page.getByRole("button", { name: "Create navigation task" }).click();
    // The page is blank for a moment after the click: hide it
    await startHidden();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);

    // Still hidden: a fictional pilot with a generated, scored flight, and the real flight order of the pilot
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--flights", "1", "--recipe", "typical", "--json",
    ]);
    await flightOrder(flown.task.id, flown.contestants[0].id, { saveTo: "out/findings/own-test-task-fo.pdf" });
    await page.goto(`/mission-dashboard/${flown.contest.id}/task/${flown.task.id}`);
    await page.getByText("Contestants (1)").waitFor();
    await endHidden();

    // ── Phase: The pilot ──
    await chapter("Add the pilot");
    await say("The task page lists who flies it. A pilot is added with a team and a start time.", { aside: true });
    await narrate("Press {Quick Add}.", async () => {
      await page.getByRole("button", { name: "Quick Add" }).click();
    });
    await narrate("Choose {the team}, which has to be registered in the contest first, and {the time at the starting point}.", async () => {
      await highlight(page.getByText("Team", { exact: true }).first(), { durationMs: 2500 });
      await page.getByLabel("Time at starting point").fill(`${day(0)}T07:00`);
    });
    await say(
      "Pilots can also book their own start time, if you allow it. Here the dialog is closed again: a pilot with a flight is already on the task.",
      { aside: true },
    );
    await page.keyboard.press("Escape");
    await narrate("{This row} is that pilot.", async () => {
      await highlight(page.getByRole("table"), { label: "One row for each contestant", durationMs: 3500 });
    });

    // ── Phase: Flight order ──
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [1], width: 0.62 });
    await endHidden();
    await chapter("The flight order");
    await say(
      "The pilot receives a flight order by e-mail once the start time is set. It has the briefing, the gate times and a map of the route.",
      { aside: true },
    );
    await narrate("The {briefing} gives the departure and the time at the starting point.", async () => {
      await highlight(await pdfRegion(1, { x: 0.04, y: 0.17, width: 0.58, height: 0.23 }), { durationMs: 4000 });
    });
    await startHidden();
    await showPdf(flown.contestants[0].flight_order_path, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} shows the route, with the planned time at each gate.", async () => {
      await zoomPdf(4, { y: 0.34, height: 0.32, x: 0.1, width: 0.8 });
    });
    await say("Print it before you leave home, and take it in the aircraft.", { aside: true });

    // ── Phase: Flying it ──
    await chapter("Fly it with the app");
    await say(
      "On the day, open the app, run the pre-flight check and press the play button before take-off. The app sends your position while you fly.",
      { aside: true },
    );
    await say("After landing, press stop. Your flight is scored on the live map as you fly.", { aside: true });

    // ── Phase: The live map ──
    await startHidden();
    await page.goto(`${flown.replay_path}&speed=12&contestant=${flown.contestants[0].id}`);
    await page.locator(".leaflet-container").waitFor();
    await endHidden();
    await chapter("Your flight on the map");
    await say("The live map replays the flight, here at twelve times the speed. The map follows the pilot.", { wait: false, aside: true });
    await pause(10000);
    await say("At each gate a notice shows how many seconds early or late the pilot crossed it.", { wait: false, aside: true });
    await pause(15000);
    await say(
      "In this task each second off the planned time costs three points, after a grace of two seconds. The score is penalty points, so lower is better.",
      { wait: false, aside: true },
    );
    await pause(15000);
  },
});
