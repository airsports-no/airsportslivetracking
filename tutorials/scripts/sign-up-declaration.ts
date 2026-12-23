import { defineTutorial } from "../src/runner/tutorial";

// The club contest of tutorial_app_flights --open-club-flight --as-pilot --task-type contract_navigation: "Starmoen Flying Club" with a
// 2.A3 contract navigation task named for the day, public, self management on, the account's team already registered in it, run by nobody on
// the page (the account is an ordinary pilot). The command renews it to the clock and removes earlier bookings, so nothing needs cleaning up.
const CLUB_SEARCH = "Starmoen Flying";
const APP_CLIP = "sign-up-declaration-app.mp4";

export default defineTutorial({
  title: "Sign up and declare your flight",
  subtitle: "Sign up for a task that asks for a declaration, choose your turn points and your period T, and see the flight order and the map made from them.",
  series: "For pilots",
  next: "Running a contest",
  description: [
    "In some tasks you plan your own flight, and you tell the organiser your plan before you fly. That plan is the declaration. In contract navigation " +
      "(CIMA task 2.A3) you choose which of the organiser's free turn points you will fly, before and after the middle point, and the period T " +
      "that sets your times. Other tasks ask for times at the turn points, or for the targets you will fly in order. You are scored on keeping your own plan.",
    "This video is for a pilot who signs up by themselves for such a task. It repeats the booking from the last video in a few seconds, and then shows the " +
      "declaration: the free points on the task's map, choosing your turn points in order, setting T, saving, and what you can change until take-off. " +
      "It then shows the flight order that is made from your declaration, your declared route on the live map, and the same booking and declaration in the phone app.",
    "You do not have to declare in one go. The booking stays, and you can come back from My flights until take-off.",
  ],
  learn: [
    "Book a start time in a task that asks for a declaration",
    "See the free turn points on the task's map before you choose",
    "Declare the turn points you will fly, in order, and your period T",
    "Understand how the declaration is scored, and change it until take-off",
    "Read the flight order that is made from your declaration",
    "Find your declared route on the live map, and declare in the phone app",
  ],
  links: [
    { label: "Open for registration today", url: "/open-today" },
    { label: "My flights", url: "/?tab=upcoming" },
    { label: "CIMA task guide: declarations and 2.A3", url: "airsports.no/docs/11_CIMA_Task_Guide" },
    { label: "Register for a navigation task", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "Contestant guide", url: "airsports.no/docs/02_Contestant_Guide" },
  ],
  startUrl: "/",
  async run() {
    // Hidden from the first statement: the club flight is made again for the clock (nothing booked, the account's team registered in it), and the
    // dashboard's Open for Registration list is opened and narrowed to the club (the unfiltered list is every open task of the development
    // database, real contests among them)
    await startHidden();
    const club = await backend("tutorial_app_flights", ["--owner", account.email, "--open-club-flight", "--as-pilot", "--task-type", "contract_navigation", "--json"]);
    const contestId: number = club.contest.id;
    const taskId: number = club.task.id;
    // The e-mail with the flight order cannot be sent from the local site, and the page then says so under "Your flight order is ready": in
    // production it is sent, so that one line is not drawn (the panel's note, a paragraph beside the status line). Added after each page load.
    const noMailNote = { content: '[data-testid="flight-order-ready"] > p.opacity-80 { display: none !important; }' };
    await page.goto("/?tab=openRegistration");
    await page.getByRole("searchbox", { name: "Search contest or task name" }).fill(CLUB_SEARCH);
    await page.getByRole("link", { name: "Register a flight" }).waitFor();
    // The dashboard's world map marks every public contest of the development database: the map is switched off (the dashboard remembers it)
    await page.getByRole("button", { name: "Hide map" }).click();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Phase: Introduction ──
    await chapter("Introduction");
    await say("In some tasks you plan your own flight. You tell the organiser your plan before you fly, and you are scored on keeping it. That plan is the declaration.", { aside: true });
    await say(
      "This video signs you up for contract navigation. Other tasks ask for times at the turn points, or for targets in order, on the same kind of page.",
      { aside: true },
    );

    // ── Phase: Book the flight ──
    await chapter("Book the flight");
    await say("Signing up is the same as in the last video, Sign up for a flight, so here it goes quickly.", { aside: true });
    await narrate("Under {Open for Registration}, the name of the task says which kind of task it is.", async () => {
      await highlight(page.getByText(/ contract navigation$/), { durationMs: 3500 });
    });
    await narrate("Press {Register a flight}.", async () => {
      await highlight(page.getByRole("link", { name: "Register a flight" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Register a flight" }).click();
    await page.getByText("Team Registration").waitFor();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("Your team is {already filled in}, because it is registered in this contest.", async () => {
      await highlight(page.locator("label.form-control").filter({ hasText: "Aircraft Registration" }), { durationMs: 3500 });
    });
    await narrate("Say {how you will fly}: a real aircraft.", async () => {
      await page.locator("select").selectOption("real");
    });
    await narrate("Press {Book start time}.", async () => {
      await highlight(page.getByRole("button", { name: "Book start time" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Book start time" }).click();
    await page.waitForURL(/declaration/);
    await page.getByRole("heading", { name: "Your period T" }).waitFor();
    await page.waitForTimeout(1200);
    await endHidden();

    // ── Phase: The declaration page ──
    await chapter("The declaration page");
    await say("Because this task needs a declaration, the booking does not end at the map. It goes on to this page, which is made for a phone.", { aside: true });
    await narrate("The page says the declaration is {saved, but not finished}, and what is still missing.", async () => {
      await highlight(page.getByTestId("declaration-unfinished"), { durationMs: 4500 });
    });
    const lanes = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your turn points, in order" }) });
    const period = page.locator("section").filter({ has: page.getByRole("heading", { name: "Your period T" }) });
    await narrate("You declare two things. First {your turn points}, in order, before the middle point and after it.", async () => {
      await highlight(lanes, { durationMs: 4500 });
    });
    await narrate("And {your period T}, the time you will use from the start to the middle point, and again from there to the finish.", async () => {
      await period.evaluate((element) => element.scrollIntoView({ block: "center" }));
      await highlight(period, { durationMs: 4500 });
    });
    await narrate("To choose, you need to see the points. {Do this later} keeps the booking and opens the task's map.", async () => {
      await highlight(page.getByRole("button", { name: "Do this later" }), { durationMs: 3000 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Do this later" }).click();
    await page.waitForURL(/competition-map/);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText("TP 5").first().waitFor();
    await page.waitForTimeout(1500);
    await endHidden();

    // ── Phase: The free turn points ──
    await chapter("The free turn points");
    await camera("wide");
    await narrate("The map shows the organiser's {start, middle and finish points}. You always fly those three, in that order.", async () => {
      await highlight(page.getByText("MP", { exact: true }).first(), { durationMs: 4000 });
    });
    await narrate("The {rings with names} are the free turn points. You may declare any of them, before or after the middle point, each once.", async () => {
      await highlight(page.getByText("TP 3", { exact: true }).first(), { durationMs: 4500 });
    });
    await say("Look at the map, and plan a route that you can fly in the time you will declare.", { aside: true });
    await camera("auto");

    // ── Phase: Make your declaration ──
    await chapter("Make your declaration");
    await narrate("Your booked flight is under {My flights}.", async () => {
      await highlight(page.getByRole("link", { name: "My flights" }), { durationMs: 2200 });
    });
    await startHidden();
    await page.getByRole("link", { name: "My flights" }).click();
    await page.addStyleTag(noMailNote);
    await page.getByRole("button", { name: "Cancel flight" }).waitFor();
    await page.getByTestId("flight-declaration-summary").scrollIntoViewIfNeeded();
    await page.waitForTimeout(800);
    await endHidden();
    await narrate("The card says the declaration is {saved, but not finished}, and a button opens it. Press {it}.", async () => {
      await highlight(page.getByTestId("declaration-label"), { durationMs: 2500 });
      await highlight(page.getByRole("link", { name: /declaration$/ }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: /declaration$/ }).click();
    await page.getByRole("heading", { name: "Your period T" }).waitFor();
    await page.addStyleTag(noMailNote);
    await page.waitForTimeout(800);
    await endHidden();
    const pick = async (name: string) => lanes.getByRole("group", { name: /^Points to add/ }).getByRole("button", { name, exact: true }).click();
    await narrate("Press {Add a point} in the first lane.", async () => {
      await lanes.getByRole("button", { name: "Add a point" }).first().click();
    });
    await narrate("Tap {TP 2}.", async () => {
      await pick("TP 2");
    });
    await narrate("And then {TP 1}. The order is the order you will fly them in.", async () => {
      await pick("TP 1");
    });
    await narrate("After the middle point, {add a point} again.", async () => {
      await lanes.getByRole("button", { name: "Add a point" }).last().click();
    });
    await narrate("{Tap TP 3 and TP 4}.", async () => {
      await pick("TP 3");
      await pick("TP 4");
    });
    await narrate("Enter {your period T}: nine minutes.", async () => {
      await period.getByLabel("Minutes").fill("9");
      await period.getByLabel("Seconds").fill("0");
    });
    await say(
      "You cross the start at time zero, the middle point exactly T later, and the finish two T after the start. The times of your own turn points follow from the legs between them.",
      { aside: true },
    );
    await narrate("Press {Save declaration}.", async () => {
      await highlight(page.getByRole("button", { name: /Save declaration/ }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: /Save declaration/ }).click();
    await page.getByText("Your flight order is being made").waitFor();
    await page.waitForTimeout(600);
    await endHidden();
    await say(
      "Each declared point you fly in order adds one to your count, and each one you fail to fly takes one off. Your count is set against the best pilot's. The start, middle and finish also lose a point for every second you are early or late.",
      { aside: true },
    );
    await page.getByText(/Your flight order is ready/).waitFor({ timeout: 120_000 });
    await narrate("Your declaration is complete, and {your flight order is ready}. It is also sent to your e-mail address.", async () => {
      await highlight(page.getByTestId("flight-order-ready"), { durationMs: 4000 });
    });

    // ── Phase: Change it ──
    await chapter("Change your declaration");
    await narrate("You can change the declaration {until take-off}. The page says exactly when, in the contest's time.", async () => {
      await highlight(page.getByTestId("declaration-cutoff"), { durationMs: 4500 });
    });
    const firstOrder = await page.getByRole("link", { name: "Download flight order" }).getAttribute("href");
    await narrate("{Take TP 4 out}, and press {Save declaration} again.", async () => {
      await page.getByRole("button", { name: "Take TP 4 out" }).click();
      await page.getByRole("button", { name: /Save declaration/ }).click();
    });
    await say("The flight order is made again from the new declaration, and the old one is removed. Always print the newest.", { aside: true });
    // The page shows the new order by itself: "being made", then the new link
    await startHidden();
    await page.waitForFunction(
      (old) => {
        const link = document.querySelector('[data-testid="flight-order-ready"] a');
        return link !== null && link.getAttribute("href") !== old;
      },
      firstOrder,
      { timeout: 120_000 },
    );
    await endHidden();
    await say(
      "After take-off, or once the live calculator has started, you can only read your declaration. A change then has to go through the organiser.",
      { aside: true },
    );

    // ── Phase: Your flight order ──
    await chapter("Your flight order");
    const orderLink = await page.getByRole("link", { name: "Download flight order" }).getAttribute("href");
    await narrate("Press {Download flight order}.", async () => {
      await highlight(page.getByRole("link", { name: "Download flight order" }), { durationMs: 1800 });
    });
    await startHidden();
    await showPdf(orderLink!, { pages: [3], width: 0.62 });
    await endHidden();
    await narrate("This {table} lists your own turn points in the order you declared, with the planned time at each.", async () => {
      await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.66, height: 0.17 }), { durationMs: 5000 });
    });
    await say("The start, middle and finish times come from your period T.", { aside: true });
    await startHidden();
    await showPdf(orderLink!, { pages: [4], width: "page" });
    await endHidden();
    await narrate("And the {map} shows your route, with the planned time at each point.", async () => {
      await zoomPdf(4, { y: 0.28, height: 0.4, x: 0.05, width: 0.9 });
    });
    await say("Print it before you leave home, and take it in the aircraft.", { aside: true });

    // ── Phase: On the live map ──
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: /Ace Demo/ }).waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("On the live map");
    await narrate("{Select yourself} in the ranking.", async () => {
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: /Ace Demo/ }).click();
    });
    await say("Your declared route replaces the free points, with the time you should be at each.", {
      aside: true,
    });
    // The clip's lines come after this aside has been spoken: the pause is as long as the speech
    await pause(6500);

    // ── Phase: The same in the app ──
    // A phone recording (public/media/sign-up-declaration-app.mp4, cut with app/cut-clip.mjs from app/cuts/sign-up-declaration-app.json, one
    // recording of the scenario declare-today as an ordinary pilot of the public club)
    await chapter("The same in the app");
    await showClip(APP_CLIP, {
      frame: "phone",
      says: [
        { at: 0.1, text: "The app does the same: tap Register today." },
        { at: 4.8, text: "Search for your club." },
        { at: 8.3, text: "The booking page opens with your team filled in." },
        { at: 12.0, text: "Set the time, then book." },
        { at: 14.6, text: "The declaration opens straight away." },
        { at: 19.8, text: "Tap Add a point, then your points." },
        { at: 24.8, text: "Do the same on the other side of the middle point." },
        { at: 30.9, text: "Enter your period T." },
        { at: 36.4, text: "Save the declaration." },
        { at: 41.0, text: "Your flight order is ready." },
        { at: 43.6, text: "Declaration complete." },
      ],
    });
    await say("That is how you sign up for a task with a declaration. The next video is for organisers: running a contest.", { aside: true });
  },
});
