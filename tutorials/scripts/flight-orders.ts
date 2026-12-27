import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const CONTEST = "Elmwood Paper Trophy";
const ROUTE = "Elmwood Flight Order Zigzag";
const TASK = "Precision round";
// The seeded fictional contest with ten teams, found by typing its whole name; four of its teams fly tomorrow
const SOURCE_CONTEST = "Starmoen Open";
const PILOTS = ["Skipper Slipstream", "Wanda Windsock", "Captain Crosswind", "Chuck the Pilot"];
// A phone recording of the app (made for the sign-up video): Home with the booked flight, the order being made, then ready to download
const APP_CLIP = "sign-up-app.mp4";

// The zigzag of the other organiser videos (it saves with no warning), with one observation photo on the second leg
const VIEW = [60.8, 11.315, 12] as const;
const SP = [60.765, 11.12] as const;
const TP1 = [60.813, 11.203] as const;
const TP2 = [60.7815, 11.315] as const;
const TP3 = [60.83, 11.398] as const;
const FP = [60.7985, 11.51] as const;
const PHOTO = [60.797, 11.259] as const;

const modal = () => page.locator("#app-portal-root");
const configuration = () => page.locator("dialog[open]", { has: page.getByRole("heading", { name: "Flight order configuration" }) });
const contestantsTable = () => page.locator("table", { has: page.getByRole("columnheader", { name: "Wind" }) }).first();
const openManage = async () => {
  await page.getByText("Manage", { exact: true }).click();
  await page.waitForTimeout(400);
};
// A section of the configuration window: its divider and the fields up to the next divider
const section = (title: string) => configuration().locator(".divider", { hasText: title });
// A photo card of the photo management page
const photoCard = (name: string) => page.locator(".card", { has: page.locator(`img[alt='${name}']`) });

export default defineTutorial({
  title: "Flight orders",
  subtitle: "Set up the flight order, check the photos, generate it for every pilot and see what each pilot receives.",
  series: "For organisers",
  next: "Scorecards",
  description: [
    "A flight order is the paper a pilot flies with: a briefing with the times, the rules, a table of the gates, a map of the route and, " +
      "depending on the task, photos of the turning points and the photos to look for in flight. Air Sports Live Tracking makes one PDF for each " +
      "contestant, with that pilot's own speed, wind and start time.",
    "This video is for an organiser whose start list is ready. It goes through the flight order configuration (paper size, map source, scale, " +
      "what is drawn on the map and which photo pages are added), checks the satellite photos on the photo management page, generates the " +
      "flight orders for every pilot in one go, and opens one of them page by page. It ends with what a pilot who books a flight sees in the app.",
    "The configuration belongs to the task and is copied when the task is duplicated, so a series of events needs it set up only once.",
  ],
  learn: [
    "Choose the paper, the map source and the scale of the flight order",
    "Decide what the map shows and which photo pages are added",
    "Check the photos on the photo management page, and see where a satellite picture is replaced with your own",
    "Generate the flight orders of every contestant in one go, and send or download them",
    "Read what each page of the flight order tells the pilot",
  ],
  links: [
    { label: "Your contests", url: "/?tab=editorContests" },
    { label: "Contest Manager Guide: flight order configuration", url: "airsports.no/docs/03_Contest_Manager_Guide" },
    { label: "Route creation and tasks: photos", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
    { label: "Register for a navigation task: print your flight order", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
  ],
  cleanUp: {
    routes: [ROUTE],
    contests: [CONTEST],
  },
  startUrl: "/routeeditor/",
  async run() {
    const START = `${day(0)}T06:00`;
    const FINISH = `${day(1)}T18:00`;
    // ── Hidden: the route with one photo, the contest, the task, four flights tomorrow ──
    await startHidden();
    await page.getByText("Create new route").click();
    await page.getByRole("button", { name: /^Precision/ }).click();
    await map.view(...VIEW);
    for (const point of [SP, TP1, TP2, TP3, FP]) await map.click(point[0], point[1]);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Photo", exact: true }).click();
    await map.click(PHOTO[0], PHOTO[1]);
    await page.keyboard.press("Escape");
    await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Save Route" }).click();
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);
    await page.goto("/display/contest/create/");
    await page.getByRole("heading", { name: "Create new Contest" }).waitFor();
    await page.getByRole("textbox", { name: "Name" }).fill(CONTEST);
    await page.locator("#id_start_time").fill(START);
    await page.locator("#id_finish_time").fill(FINISH);
    await page.locator("#submit-id-submit").click();
    await page.waitForURL(/\/mission-dashboard\/\d+/);
    const contestId = Number(page.url().match(/mission-dashboard\/(\d+)/)![1]);
    await page.getByText(CONTEST, { exact: true }).first().waitFor();
    await page.getByRole("button", { name: "Add navigation task" }).first().click();
    await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
    await page.locator(".my-react-select__option").getByText("Precision", { exact: true }).click();
    await page.getByRole("combobox", { name: /Route/ }).focus();
    await page.keyboard.insertText(ROUTE);
    await page.locator(".my-react-select__option").getByText(ROUTE, { exact: true }).click();
    await page.getByRole("textbox", { name: "Name" }).fill(TASK);
    await page.getByRole("textbox", { name: "Start time" }).fill(START);
    await page.getByRole("textbox", { name: "Finish time" }).fill(FINISH);
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.getByRole("link", { name: TASK, exact: true }).waitFor();
    const taskHref = await page.getByRole("link", { name: TASK, exact: true }).getAttribute("href");
    const taskId = Number(taskHref!.match(/task\/(\d+)/)![1]);
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByText("Registered teams").waitFor();
    await page.waitForTimeout(1500);
    await page.getByRole("button", { name: "Copy from a contest" }).click();
    await page.getByText("Source contest", { exact: true }).waitFor({ timeout: 90000 });
    await modal().getByRole("combobox").focus();
    await page.keyboard.insertText(SOURCE_CONTEST);
    await page.locator(".my-react-select__option", { hasText: SOURCE_CONTEST }).first().click();
    await modal().getByRole("button", { name: "Import teams" }).click();
    await modal().getByText(/teams imported/).waitFor({ timeout: 60000 });
    await modal().getByRole("button", { name: "Close" }).click();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (0)").waitFor();
    for (const [index, pilot] of PILOTS.entries()) {
      await page.getByRole("button", { name: "Quick Add" }).click();
      await page.getByLabel("Team").locator("option", { hasText: pilot }).waitFor({ state: "attached" });
      const teams = await page.getByLabel("Team").locator("option").allTextContents();
      const value = await page.getByLabel("Team").locator("option").nth(teams.findIndex((text) => text.includes(pilot))).getAttribute("value");
      await page.getByLabel("Team").selectOption({ value: value! });
      await page.getByLabel("Time at starting point").fill(`${day(1)}T10:${String(index * 5).padStart(2, "0")}`);
      await page.getByRole("button", { name: "Create", exact: true }).click();
      await page.getByText(`Contestants (${index + 1})`).waitFor();
    }
    // The photo management page makes each satellite picture the first time it is opened: done here, so that it opens at once later
    // (asked through the API, so that the recording does not capture the page's loading animation meanwhile)
    const photos = await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/photos/?organiser_view=true`, { timeout: 180000 });
    if (!photos.ok()) throw new Error(`The photos could not be made: ${photos.status()}`);
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    await page.getByText("Contestants (4)").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── Introduction ──
    await say("Every pilot flies with a flight order: the paper with the briefing, the times, the map and the photos.", { aside: true });
    await narrate("{This task} has four flights tomorrow. Each pilot gets a flight order of their own, with their speed, wind and start time.", async () => {
      await highlight(contestantsTable(), { durationMs: 4500 });
    });

    // ── Phase: The configuration ──
    await chapter("The configuration");
    await say("First decide what the flight orders look like. The settings belong to the task, and a duplicated task keeps them.", { aside: true });
    await narrate("Open {Manage}.", async () => {
      await openManage();
    });
    await narrate("Choose {Flight order configuration}.", async () => {
      await page.getByRole("button", { name: "Flight order configuration" }).click();
      await configuration().getByLabel("Orientation").waitFor();
      await page.waitForTimeout(800);
    });
    await narrate("{The paper} is A4 or A3, in portrait or landscape.", async () => {
      await highlight(configuration().getByLabel("Document size").locator("xpath=../.."), { durationMs: 3000 });
    });
    await narrate("{The map source} is the map printed under the route: built-in maps, or a map you have uploaded or made yourself.", async () => {
      await highlight(configuration().locator("label.form-control", { has: page.locator("span", { hasText: /^Map source$/ }) }).locator("select"), { durationMs: 4000 });
    });
    await narrate("{The zoom level} sets how much detail the map tiles have. Twelve suits most navigation maps.", async () => {
      await highlight(configuration().getByLabel(/^Map zoom level/), { durationMs: 3500 });
    });
    await narrate("{Fit page} makes the route fill the page.", async () => {
      await highlight(configuration().getByLabel("Scale"), { durationMs: 2500 });
    });
    await narrate("Here we choose {a fixed scale} of one to one hundred and fifty thousand, so the pilots can measure on the map.", async () => {
      await configuration().getByLabel("Scale").selectOption("150");
    });
    await narrate("{Include annotations} draws the minute marks, the gate times and the headings along the route.", async () => {
      await highlight(configuration().getByText("Include annotations", { exact: true }).locator("xpath=.."), { durationMs: 3500 });
    });
    await narrate("Tick {Include turning point photo pages} to add a satellite picture of every turning point.", async () => {
      await configuration().getByLabel("Include turning point photo pages").check();
    });
    await narrate("{Observation photos} are the photos the pilots look for along the route. These fields set how much ground each one shows.", async () => {
      await configuration().locator(".modal-box").evaluate((box) => box.scrollTo(0, box.scrollHeight));
      await page.waitForTimeout(500);
      await highlight(section("Observation photos").locator("xpath=following-sibling::div[1]"), { durationMs: 3500 });
    });
    await narrate("{Randomise} mixes their order, so the numbers in the flight order give nothing away.", async () => {
      await highlight(configuration().getByText(/^Randomise the order of the photos/).locator("xpath=.."), { durationMs: 3500 });
    });
    await narrate("Press {Save}.", async () => {
      await configuration().getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("Flight order configuration saved.").waitFor();
      await page.waitForTimeout(800);
    });

    // ── Phase: The photos ──
    await chapter("The photos");
    await narrate("The pictures come from satellite images. Check them in {Manage photos} before you generate.", async () => {
      await openManage();
      await highlight(page.getByRole("link", { name: "Manage photos" }), { durationMs: 2500 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Manage photos" }).click();
    await page.getByRole("heading", { name: `Photo Management: ${TASK}` }).waitFor({ timeout: 120000 });
    await page.locator("img[alt='Obs 1']").waitFor();
    await page.locator(".leaflet-tile-loaded").first().waitFor();
    await page.waitForTimeout(2500);
    await endHidden();
    await narrate("{The list} has a picture of every turning point of the route, numbered as on the map.", async () => {
      await highlight(page.locator(".card", { has: page.locator("img[alt='Start']") }).locator("xpath=.."), { durationMs: 4000 });
    });
    await narrate("When a picture is poor, {Change} uploads your own photo of the place.", async () => {
      await photoCard("WP 2").locator("img").locator("xpath=..").hover();
      await page.waitForTimeout(300);
      await highlight(photoCard("WP 2").getByText("Change"), { durationMs: 2500 });
    });
    await narrate("{Revert} goes back to the satellite picture.", async () => {
      await highlight(photoCard("WP 2").getByRole("button", { name: "Revert" }), { durationMs: 2500 });
    });
    await narrate("At the end of the list is {the photo} placed on the route in the route editor, the one the pilots look for.", async () => {
      await page.mouse.move(1200, 900);
      await photoCard("Obs 1").scrollIntoViewIfNeeded();
      await highlight(photoCard("Obs 1"), { durationMs: 4000 });
    });

    // ── Phase: Generating for everyone ──
    await chapter("Generating for everyone");
    await narrate("Go {back to the task}.", async () => {
      await page.getByRole("link", { name: "Back to navigation task" }).click();
      await page.getByText("Contestants (4)").waitFor();
      await page.waitForTimeout(1200);
    });
    await narrate("In {Manage}, choose Generate flight orders.", async () => {
      await openManage();
      await highlight(page.getByRole("link", { name: "Generate flight orders" }), { durationMs: 2500 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Generate flight orders" }).click();
    await page.getByText("Flight Order Management").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{Every flight} that has not taken off yet is already ticked. A tick at the top selects them all.", async () => {
      await highlight(page.locator("table"), { durationMs: 4000 });
    });
    await narrate("Press {Generate Selected}.", async () => {
      await page.getByRole("button", { name: "Generate Selected" }).click();
      await page.locator("#loading").waitFor();
    });
    await say("The flight orders are made in the background, a little while for each pilot. You can leave the page meanwhile.", { aside: true });
    // The wait on a still page: the spinners of the generation page would fill the recording with frames for minutes. The status
    // is read from the site until every order is made, then the page is opened again and shows the ticks
    await startHidden();
    const progressUrl = page.url();
    await page.goto(`/display/api/navigationtask/${taskId}/getflightordersstatus/`);
    const deadline = Date.now() + 400000;
    for (;;) {
      const state = await (await page.request.get(`/display/api/navigationtask/${taskId}/getflightordersstatus/`)).json();
      const failed = Object.values(state.generate_failed_flight_orders_map ?? {});
      if (failed.length) throw new Error(`A flight order failed: ${failed.join("; ")}`);
      const done = Object.values(state.completed_flight_orders_map ?? {});
      if (done.length === PILOTS.length && done.every(Boolean)) break;
      if (Date.now() > deadline) throw new Error("The flight orders were not made in time");
      await page.waitForTimeout(3000);
    }
    await page.goto(progressUrl);
    await page.getByText("Flight Order Management").waitFor();
    await page.locator("td[id^='generating_'] .text-success").first().waitFor({ timeout: 20000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("{A green tick} means the flight order is ready.", async () => {
      await highlight(page.locator("td[id^='previously_generated_']").first(), { durationMs: 2500 });
    });
    await narrate("{Broadcast} sends each selected pilot an e-mail with a link to their flight order.", async () => {
      await highlight(page.getByRole("button", { name: "Broadcast" }), { durationMs: 3000 });
    });
    await narrate("{Download} gives you the PDF of one pilot, or a zip file with all of them to print.", async () => {
      await highlight(page.getByRole("button", { name: "Download" }), { durationMs: 3000 });
    });
    await say("When a flight's time, speed or wind changes, its old flight order is removed. Generate it again, and send it again.", { aside: true });

    // ── Phase: What the pilot receives ──
    await startHidden();
    const entries: { id: number }[] = await (await page.request.get(`/api/v1/contests/${contestId}/navigationtasks/${taskId}/contestants/`)).json();
    const fo = await flightOrder(taskId, entries[0].id, { saveTo: "out/findings/flight-orders-fo.pdf" });
    await showPdf(fo, { pages: [1], width: 0.62 });
    await endHidden();
    await chapter("What the pilot receives");
    await narrate("{The first page} is the pilot's briefing: the aircraft, the speed and the wind, and the times of departure, start and finish.", async () => {
      await highlight(await pdfRegion(1, { x: 0.04, y: 0.17, width: 0.58, height: 0.23 }), { durationMs: 4500 });
    });
    await narrate("{Below it} are the rules of the task, with the penalties of its scorecard.", async () => {
      await highlight(await pdfRegion(1, { x: 0.04, y: 0.41, width: 0.92, height: 0.26 }), { durationMs: 3500 });
    });
    await startHidden();
    await showPdf(fo, { pages: [3], width: 0.62 });
    await endHidden();
    await narrate("{A table} gives each leg's distance, heading, ground speed and the time at every gate.", async () => {
      await highlight(await pdfRegion(3, { x: 0.04, y: 0.02, width: 0.64, height: 0.15 }), { durationMs: 4500 });
    });
    await startHidden();
    await showPdf(fo, { pages: [4], width: "page" });
    await endHidden();
    await narrate("{The map} is printed at the scale we chose, with the route, the gate times and the minute marks.", async () => {
      await zoomPdf(4, { y: 0.34, height: 0.32, x: 0.08, width: 0.86 });
    });
    await pause(2500);
    await startHidden();
    await showPdf(fo, { pages: [5], width: "page" });
    await endHidden();
    await narrate("{The turning point pages} show each point from above, with the gate drawn in.", async () => {
      await zoomPdf(5, { y: 0.03, height: 0.42, x: 0.04, width: 0.92 });
    });
    await pause(1500);
    await startHidden();
    await showPdf(fo, { pages: [6], width: 0.62 });
    await endHidden();
    await narrate("{The last page} has the photos to look for, numbered by their place, never by name.", async () => {
      await highlight(await pdfRegion(6, { x: 0.04, y: 0.03, width: 0.88, height: 0.55 }), { durationMs: 4000 });
    });
    await say("A pilot who books a start time gets the flight order by e-mail, and in the phone app.", { aside: true });
    await pause(3800);
    await showClip(APP_CLIP, {
      from: 19.2,
      seconds: 11,
      frame: "phone",
      says: [
        { at: 0.3, text: "The app shows that it is being made." },
        { at: 4.4, text: "When it is ready, the pilot downloads it here." },
      ],
    });
    await say("Print it before the flight. The paper goes in the aircraft; the phone tracks the flight.", { aside: true });
  },
});
