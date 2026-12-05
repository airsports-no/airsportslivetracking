import { defineTutorial } from "../src/runner/tutorial";

// The club contest of tutorial_app_flights --open-club-flight --as-pilot: "Starmoen Flying Club" with a task named for the day, public, run by
// nobody on the page, so the tutorial account sees what an ordinary pilot sees. The command renews it to the clock and removes earlier bookings.
// The owner is the tutorial account itself, as the command wants it: the pilot is the account the tool is logged in as.
const CLUB_SEARCH = "Starmoen Flying";
const CLUB = "Starmoen Flying Club";
const AIRSPEED = "90";
const WIND_SPEED = "10";
const WIND_DIRECTION = "270";
const APP_CLIP = "sign-up-app.mp4";
// The e-mail with the flight order cannot be sent from the local site, and the page then says so under "Your flight order is ready": in
// production it is sent, so that one line is not drawn (the panel's note, a paragraph beside the status line)
const NO_MAIL_NOTE = { content: '[data-testid="flight-order-ready"] > p.opacity-80 { display: none !important; }' };

export default defineTutorial({
  title: "Sign up for a flight",
  subtitle: "Find a task that is open for registration, register your team, book a start time and get your flight order, on the website and in the app.",
  series: "For pilots",
  next: "Sign up and declare your flight",
  description: [
    "Some tasks let the pilots sign up themselves. The organiser switches on self-management for the task and makes it public, and every pilot who can see it " +
      "registers a team, books a start time for the flight, and gets the flight order made for them. Nobody has to add the pilot to a list.",
    "This video is for a pilot who has been told that the task is open and to sign up. It shows the task on the website's Open for Registration list, the team " +
      "registration and the booking form with its aircraft, airspeed, club, starting point time, wind and adaptive start, and then My flights, where the flight " +
      "order is made, downloaded and the booking can be cancelled. It ends with the same sign-up in the phone app.",
    "The task in the video needs no declaration of the route before the flight. The flight order is made as soon as the start time is booked.",
  ],
  learn: [
    "Find a task that is open for registration today, on the website and in the app",
    "Register your team once for a contest: aircraft, airspeed, club and an optional co-pilot",
    "Book a start time with the wind and adaptive start, and choose how you will fly",
    "Find your booked flight under My flights and download the flight order",
    "Cancel a booking, and book again to change it",
    "Do the same sign-up with the phone app",
  ],
  links: [
    { label: "Open for registration today", url: "/open-today" },
    { label: "The dashboard", url: "/" },
    { label: "Register for a navigation task at your airfield", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "Contestant guide", url: "airsports.no/docs/02_Contestant_Guide" },
  ],
  startUrl: "/",
  async run() {
    // Hidden from the first statement: the club flight is made again for the clock (nothing booked), the account's team is withdrawn so that the
    // registration is shown from empty, and the dashboard's Open for Registration list is opened and narrowed to the club (the unfiltered list
    // is every open task of the development database, real contests among them)
    await startHidden();
    const club = await backend("tutorial_app_flights", ["--owner", account.email, "--open-club-flight", "--as-pilot", "--json"]);
    const contestId: number = club.contest.id;
    const taskId: number = club.task.id;
    // The aircraft the seeding gave the account (LN-TA<id>-C1): read from the booking form, so that no number is typed here
    await page.goto(`/schedule-flight?contestId=${contestId}&navigationTaskId=${taskId}`);
    await page.locator("label.form-control").filter({ hasText: "Aircraft Registration" }).getByText(/LN-TA\d+-C1/).waitFor();
    const aircraft = (await page.locator("label.form-control").filter({ hasText: "Aircraft Registration" }).innerText()).match(/LN-TA\d+-C1/)![0];
    await page.goto(`/mission-dashboard/${contestId}`);
    await page.getByRole("button", { name: "Withdraw" }).click();
    await page.getByRole("button", { name: "Register my team" }).waitFor();
    await page.goto("/?tab=openRegistration");
    await page.getByRole("searchbox", { name: "Search contest or task name" }).fill(CLUB_SEARCH);
    await page.getByRole("link", { name: "Register a flight" }).waitFor();
    // The dashboard's world map marks every public contest of the development database: the map is switched off (the dashboard remembers it)
    await page.getByRole("button", { name: "Hide map" }).click();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Phase: Introduction ──
    await chapter("Introduction");
    await say("Your club has opened a task, and you have been told to sign up yourself.", { aside: true });
    await say(
      "It takes two steps: register your team, then book a start time. You will see it on the website first, and then in the phone app.",
      { aside: true },
    );

    // ── Phase: Find the task ──
    await chapter("Find the task");
    await narrate("On the dashboard, the tab {Open for Registration} lists the tasks you can sign up to today.", async () => {
      await highlight(page.getByRole("tab", { name: "Open for Registration" }), { durationMs: 3500 });
    });
    await narrate("{Search by the name} of your club or of the task. The list here has narrowed to one club.", async () => {
      await highlight(page.getByRole("searchbox", { name: "Search contest or task name" }), { durationMs: 4000 });
    });
    await narrate("The card gives {the hours} when flights can be registered, and shows when the task is open now.", async () => {
      await highlight(page.getByText("Flights can be registered between"), { durationMs: 4500 });
    });
    await say("The organiser has to make a task public and allow self-management before it is listed for you.", { aside: true });
    await narrate("Press {Register a flight}.", async () => {
      await highlight(page.getByRole("link", { name: "Register a flight" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("link", { name: "Register a flight" }).click();
    await page.getByText("Team Registration").waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Phase: Register your team ──
    const field = (label: string) => page.locator("label.form-control").filter({ hasText: label }).getByRole("combobox");
    await chapter("Register your team");
    await say("The booking page does both steps. The first part is your team, and you register it once for each contest.", { aside: true });
    await narrate("A team is you and, if you have one, {a co-pilot}. Leave this empty when you fly alone.", async () => {
      await highlight(page.locator("label.form-control").filter({ hasText: "Co-pilot (optional)" }), { durationMs: 3500 });
    });
    await narrate("Type {the registration of your aircraft}.", async () => {
      await highlight(field("Aircraft Registration"), { durationMs: 1200 });
      // The list of aircraft holds every aircraft of the site: the text goes in at once, so only what matches it is ever listed
      await field("Aircraft Registration").focus();
      await page.keyboard.insertText(aircraft);
      await page.keyboard.press("Enter");
    });
    await narrate("Set {your airspeed} in knots. Your planned times are worked out from it.", async () => {
      await page.getByRole("spinbutton").first().fill(AIRSPEED);
    });
    await narrate("And {your club}.", async () => {
      await highlight(field("Club"), { durationMs: 1200 });
      await field("Club").focus();
      await page.keyboard.insertText(CLUB);
      await page.keyboard.press("Enter");
    });
    await say("The next time you book in this contest, the team is already filled in.", { aside: true });

    // ── Phase: Book a start time ──
    await chapter("Book a start time");
    await narrate("Say {how you will fly}. Choose a real aircraft: positions from the wrong kind of flight are ignored.", async () => {
      await page.locator("select").selectOption("real");
    });
    await narrate("{The starting point time} is when you plan to cross the start gate, in the contest's local time. It is filled in an hour from now.", async () => {
      await highlight(page.locator("input[type=datetime-local]"), { durationMs: 4500 });
    });
    await say("Choose a time inside the hours the list showed: a time outside them is refused.", { aside: true });
    await narrate("Enter {the forecast wind}: its speed in knots, and the direction it blows from in degrees.", async () => {
      await page.getByRole("spinbutton").nth(1).fill(WIND_SPEED);
      await page.getByRole("spinbutton").nth(2).fill(WIND_DIRECTION);
    });
    await say("Your planned gate times are worked out with this wind.", { aside: true });
    await narrate("Tick {Adaptive Start} if you do not want to hit one exact minute.", async () => {
      await page.getByRole("checkbox").check();
    });
    await say(
      "You can then cross the start line any time from one hour before to one hour after, and your gate times count from the minute you cross it.",
      { aside: true },
    );
    await narrate("Press {Book start time}.", async () => {
      await highlight(page.getByRole("button", { name: "Book start time" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Book start time" }).click();
    await page.waitForURL(/competition-map/);
    await page.locator(".leaflet-container").waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate("That is {the booking} made. The website takes you to the task's live map, where the flights are followed on the day.", async () => {
      await highlight(page.locator(".leaflet-container"), { durationMs: 3500 });
    });

    // ── Phase: Your flight and flight order ──
    await chapter("Your flight order");
    await narrate("Your booked flight is under {My flights}.", async () => {
      await highlight(page.getByRole("link", { name: "My flights" }), { durationMs: 2500 });
    });
    await startHidden();
    await page.getByRole("link", { name: "My flights" }).click();
    await page.addStyleTag(NO_MAIL_NOTE);
    await page.getByRole("button", { name: "Cancel flight" }).waitFor();
    await page.getByRole("tab", { name: "My Upcoming Flights" }).scrollIntoViewIfNeeded();
    await page.evaluate(() => window.scrollBy(0, 330));
    await page.waitForTimeout(800);
    await endHidden();
    await say("The card has the start of your tracking window, your airspeed and the wind you gave.", { aside: true });
    await page.getByText(/Your flight order is ready/).waitFor({ timeout: 120_000 });
    await narrate("When {the flight order} is ready, it says so here. It is made for you, and a copy is sent to your e-mail address.", async () => {
      await highlight(page.getByText(/Your flight order is ready/), { durationMs: 4500 });
    });
    await narrate("{Cancel flight} takes the booking away. To change the time, cancel the flight and book again.", async () => {
      await highlight(page.getByRole("button", { name: "Cancel flight" }), { durationMs: 4500 });
    });
    const orderLink = await page.getByRole("link", { name: "Download flight order" }).getAttribute("href");
    await narrate("Press {Download flight order}.", async () => {
      await highlight(page.getByRole("link", { name: "Download flight order" }), { durationMs: 1800 });
    });
    await startHidden();
    await showPdf(orderLink!, { pages: [1], width: 0.62 });
    await endHidden();
    await narrate("The {briefing} has your aircraft, airspeed and wind, and the start point time you booked.", async () => {
      await highlight(await pdfRegion(1, { x: 0.04, y: 0.17, width: 0.58, height: 0.23 }), { durationMs: 4500 });
    });
    await narrate("As adaptive start is ticked, {this line} says your start time is the minute you cross the starting line.", async () => {
      await highlight(await pdfRegion(1, { x: 0.03, y: 0.395, width: 0.94, height: 0.05 }), { durationMs: 4500 });
    });
    await startHidden();
    await showPdf(orderLink!, { pages: [4], width: "page" });
    await endHidden();
    await narrate("The last page has {the map} with your route.", async () => {
      await zoomPdf(4, { y: 0.12, height: 0.7, x: 0.04, width: 0.92 });
    });
    await say("Print it before you leave home, and take it in the aircraft.", { aside: true });

    // ── Phase: The same in the app ──
    // A phone recording (public/media/sign-up-app.mp4, cut with app/cut-clip.mjs from app/cuts/sign-up-app.json, one recording of the
    // scenario fly-today as an ordinary pilot of the public club)
    await chapter("The same in the app");
    await say("The phone app does the same, and it is the quicker way when you are at the airfield.", { aside: true });
    // The clip's lines start when this aside has been spoken: the pause is as long as the speech still to come
    await pause(1800);
    await showClip(APP_CLIP, {
      frame: "phone",
      says: [
        { at: 0.1, text: "Tap Register today." },
        { at: 2.5, text: "Search for your club." },
        { at: 8.5, text: "Tap Register a flight." },
        { at: 10.8, text: "The booking page opens with your team filled in." },
        { at: 15.9, text: "Set the time and the wind, then tap Book start time." },
        { at: 19.8, text: "Home shows your flight, and the order is being made." },
        { at: 23.6, text: "When it is ready, download it here." },
      ],
    });
    await say(
      "On the day you fly, you track the flight with the app. Make and fly your own test task shows that. The next video signs up for a task that asks you to declare your flight first.",
      { aside: true },
    );
  },
});
