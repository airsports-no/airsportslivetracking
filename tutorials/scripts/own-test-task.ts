import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "My first test route";
const TASK = "My first test task";
// A contest the video makes itself. Contest names are unique on the site, so this is one only this tutorial uses; cleanUp deletes it (by this
// exact name, and only when the tutorial account created it) before every recording, so the contest is new and empty each time
const CONTEST = "My first contest";
// The pilot: the tutorial account itself, in an aircraft of its own and the seeded club. The time is early today so that the flight
// the video gives that entry is over (the site accepts a start time in the past, and tutorial_flights --contestant refuses a flight
// that is not over)
const AIRCRAFT = "LN-DEMO";
const CLUB_SEARCH = "Starmoen";
const START_TIME = "06:30";
// The entry flies at 06:30 and must be over when the flight is generated: before 08:00 the video uses yesterday, as the site accepts dates in the past
const DAY = new Date().getHours() < 8 ? -1 : 0;
const APP_CLIP = "own-test-task-app.mp4";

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
    "A navigation task in Air Sports Live Tracking is a route, a set of scoring rules and a list of pilots with start times, and it lives in a contest. " +
      "You can make a small one yourself, alone, and fly it with the phone app: nobody has to organise anything. " +
      "Everything you make stays private until you change its visibility.",
    "This video is for a pilot or club member who wants to try the platform. It makes a contest of your own, draws a short precision route in the route " +
      "editor, makes a navigation task of it in that contest, registers you as the pilot with a start time, and shows the " +
      "flight order that comes of it. It then shows the phone app's pre-flight check, tracking and stop, and replays a flight on the live map with the gate times and the score.",
    "The flight on the live map is generated for the video, for the pilot added earlier. With the app, the live map shows your own track in the same way.",
  ],
  learn: [
    "Create a contest of your own, with its dates and place",
    "Draw a short precision route with the route editor's guide",
    "Create a navigation task from the route, in your contest",
    "Register your team in the contest, put yourself on the task with a start time and read the flight order",
    "Run the app's pre-flight check, start tracking and stop after landing",
    "Follow a flight on the live map and read its gates and score",
  ],
  links: [
    { label: "Create a contest", url: "/display/contest/create/" },
    { label: "Route editor", url: "/routeeditor/" },
    { label: "Your first contest in 15 minutes", url: "airsports.no/docs/12_First_Contest_in_15_Minutes" },
    { label: "Register for a navigation task", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "Contestant guide", url: "airsports.no/docs/02_Contestant_Guide" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  // What the tutorial creates, deleted before every recording: its contest, with the task and the team in it (the route is not in the contest)
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/display/contest/create/",
  async run() {
    // The recording starts on the contest form. Its location map is filled in for a new contest (at the organiser's last contest); the start
    // of the recording is cut, so that the page is never seen as it loaded, and the tiles are drawn before the video comes back to it
    await startHidden();
    await page.getByRole("heading", { name: "Create new Contest" }).waitFor();
    await page.locator(".leaflet-tile-loaded").first().waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await say(
      "Here you make a small navigation task of your own, fly it with the phone app, and then look at your track and your score.",
      { aside: true },
    );

    // ── Phase: A contest ──
    await chapter("Start with a contest");
    await say("Every task belongs to a contest. A new contest is private: only you can see it.", { aside: true });
    await narrate("Give it {a name}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    });
    await narrate("Then {the dates} it runs.", async () => {
      await page.locator("#id_start_time").fill(`${day(DAY)}T06:00`);
      await page.locator("#id_finish_time").fill(`${day(DAY)}T18:00`);
    });
    await narrate("The place on the map is {already filled in}: it starts at the place of your last contest, and a click on the map changes it.", async () => {
      await page.locator(".leaflet-container").scrollIntoViewIfNeeded();
      await highlight(page.locator(".leaflet-container"), { durationMs: 4000 });
    });
    await narrate("The other fields can wait. Press {Submit}.", async () => {
      await highlight(page.locator("#submit-id-submit"), { durationMs: 1800 });
    });
    // The contest page loads after the click, and the page is white for a moment: the click and the load are hidden (the press is shown
    // as the highlighted button; the picture then jumps to the contest page)
    await startHidden();
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.getByText(CONTEST, { exact: true }).first().waitFor();
    await endHidden();
    await say("The contest exists, and it is still empty. It needs a route and a task, and a route comes first.", { aside: true });

    // ── Phase: The route ──
    await chapter("Draw the route");
    await narrate("The route comes next. Open {the route editor}.", async () => {
      // The contest page's own set-up list leads there (the top bar has the same link)
      await page.locator("#root").getByRole("link", { name: "Route editor", exact: true }).click();
    });
    await narrate("Then {start a new route}.", async () => {
      await page.getByText("Create new route").click();
    });
    await narrate("The editor asks what the route is for. Choose {Precision}: a start, turn points and a finish.", async () => {
      await page.getByRole("button", { name: /^Precision/ }).click();
    });
    await map.view(...VIEW);
    await say("The guide shows what is still missing. Place the points one after the other.", { aside: true });
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then click {each turn point} in order.", async () => {
      await map.click(...TP1);
      await map.click(...TP2);
      await map.click(...TP3);
    });
    await narrate("And click {the finish}.", async () => {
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
      await highlight(page.getByRole("link", { name: "Back" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Back" }).click();
    await page.getByRole("searchbox", { name: "Search routes by name" }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();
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
      // Early today
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(DAY)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(DAY)}T18:00`);
    });
    await narrate("The {scorecard} is already chosen, and can be changed later.", async () => {
      await highlight(page.getByText("Scorecard", { exact: true }).first(), { durationMs: 3500 });
    });
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    // The task page is white for a moment after the click: click and load are hidden. Hidden too: back to the
    // contest page, where the next chapter registers the team
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    const taskId = Number(page.url().match(/\/task\/(\d+)/)![1]);
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("button", { name: "Register my team" }).waitFor();
    await endHidden();

    // ── Phase: The pilot ──
    await chapter("Add yourself as the pilot");
    await say("A team is you, an optional co-pilot and your aircraft. You register it once for each contest.", { aside: true });
    await narrate("Press {Register my team}.", async () => {
      await page.getByRole("button", { name: "Register my team" }).click();
    });
    // The two lists of a registration (the aircraft, the clubs) open on every registration and club of the site, real ones among them:
    // the fields are filled without opening them first and the text goes in at once, so that only what matches it is ever listed
    const field = (label: string) => page.locator("label.form-control").filter({ hasText: label }).getByRole("combobox");
    await narrate("Type {the registration of your aircraft}.", async () => {
      await highlight(field("Aircraft Registration"), { durationMs: 1200 });
      await field("Aircraft Registration").focus();
      await page.keyboard.insertText(AIRCRAFT);
      await page.keyboard.press("Enter");
    });
    await narrate("Then {your club}.", async () => {
      await highlight(field("Club"), { durationMs: 1200 });
      await field("Club").focus();
      await page.keyboard.insertText(CLUB_SEARCH);
      await page.keyboard.press("Enter");
    });
    await narrate("Press {Register}.", async () => {
      await page.getByRole("button", { name: "Register", exact: true }).click();
    });
    await narrate("Now {open the task} you made.", async () => {
      await page.getByRole("link", { name: TASK, exact: true }).click();
    });
    await page.getByText("Contestants (0)").waitFor();
    await narrate("To put yourself on it, press {Quick Add}.", async () => {
      await page.getByRole("button", { name: "Quick Add" }).click();
    });
    await narrate("Choose {your team}, and {the time at the starting point}.", async () => {
      const team = await page.locator("select option", { hasText: `(${AIRCRAFT})` }).getAttribute("value");
      await page.getByLabel("Team").selectOption({ value: team! });
      await page.getByLabel("Time at starting point").fill(`${day(DAY)}T${START_TIME}`);
    });
    await narrate("Then press {Create}.", async () => {
      await page.getByRole("button", { name: "Create", exact: true }).click();
    });
    await page.getByText("Contestants (1)").waitFor();
    await narrate("{This row} is you, with the times for the start of tracking, take-off and finish.", async () => {
      await highlight(page.getByRole("table"), { label: "One row for each contestant", durationMs: 3500 });
    });

    // ── Phase: Flight order ──
    await chapter("The flight order");
    await say("Once the start times are set, the flight orders are made from the task's Manage menu.", { aside: true });
    await narrate("Open {the Manage menu}.", async () => {
      await page.getByText("Manage", { exact: true }).click();
    });
    await narrate("{Generate flight orders} is in it.", async () => {
      await highlight(page.getByText("Generate flight orders", { exact: true }), { durationMs: 2500 });
    });
    await page.keyboard.press("Escape");
    // Still hidden: the contestant of this task, made by the form above, and the real flight order of that contestant
    await startHidden();
    const contestants: { id: number; team: { aeroplane: { registration: string } } }[] = await (
      await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/contestants/`)
    ).json();
    const pilot = contestants.find((item) => item.team.aeroplane.registration === AIRCRAFT);
    if (!pilot) throw new Error(`The pilot added with Quick Add is not on the task: ${JSON.stringify(contestants)}`);
    const orderPath = await flightOrder(taskId, pilot.id, { saveTo: "out/findings/own-test-task-fo.pdf" });
    await showPdf(orderPath, { pages: [1], width: 0.62 });
    await endHidden();
    await say(
      "The pilot receives it by e-mail. It has the briefing, the gate times and a map of the route.",
      { aside: true },
    );
    await narrate("The {briefing} gives the departure and the time at the starting point.", async () => {
      await highlight(await pdfRegion(1, { x: 0.04, y: 0.17, width: 0.58, height: 0.23 }), { durationMs: 4000 });
    });
    await startHidden();
    await showPdf(orderPath, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The {map} shows the route, with the planned time at each gate.", async () => {
      await zoomPdf(4, { y: 0.34, height: 0.32, x: 0.1, width: 0.8 });
    });
    await say("Print it before you leave home, and take it in the aircraft.", { aside: true });

    // ── Phase: Flying it ──
    // A phone recording of the app (public/media/own-test-task-app.mp4, cut with app/cut-clip.mjs from app/cuts/own-test-task-app.json, ONE
    // recording of scenario own-flight): the pre-flight check, the press of play, tracking running and stop. The lines are said at moments of the clip.
    await chapter("Fly it with the app");
    await say("On the day, you fly with the phone app.", { aside: true });
    await showClip(APP_CLIP, {
      frame: "phone",
      says: [
        { at: 0.1, text: "Open the app and run the pre-flight check." },
        { at: 4.6, text: "Every problem it finds has a button that fixes it." },
        { at: 8.6, text: "Press play before take-off. It may ask to keep tracking reliable: choose Later." },
        { at: 17.6, text: "Tracking is on. The timer counts down to the first gate, and then counts the seconds you are off." },
        { at: 28.2, text: "After landing, press stop and confirm." },
      ],
    });

    // ── Phase: The live map ──
    // Hidden: the flight of that contestant. It is generated and scored in this process, at the times of the entry (06:30 today), which are over
    const flown = await (async () => {
      await startHidden();
      const result = await backend("tutorial_flights", [
        "--owner", account.email, "--task", TASK, "--contest", CONTEST, "--contestant", String(pilot.id), "--recipe", "typical", "--json",
      ]);
      await page.goto(`${result.replay_path}&speed=20&contestant=${pilot.id}`);
      await page.locator(".leaflet-container").waitFor();
      await endHidden();
      return result;
    })();
    await chapter("Your flight on the map");
    await say("The live map replays the flight, here at twenty times the speed. The map follows the pilot.", { wait: false, aside: true });
    await pause(10000);
    await say("At each gate a notice shows how many seconds early or late the pilot crossed it.", { wait: false, aside: true });
    await pause(8000);
    await narrate("{The table} lists every gate with the time it was crossed and the points it cost.", async () => {
      await highlight(page.locator("table").first(), { durationMs: 4500 });
    });
    await say(
      "In this task each second off the planned time costs three points, after a grace of two seconds. Lower is better.",
      { wait: false, aside: true },
    );
    await pause(13000);
    await pause(12000);
    await narrate("The flight ends with {the total}, in penalty points.", async () => {
      await highlight(page.getByText("Gate timing", { exact: true }), { durationMs: 4500 });
    });
    await pause(9000);
  },
});
