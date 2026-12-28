import { defineTutorial } from "../src/runner/tutorial";

const ROUTE = "Task 2.A3 Contract";
const CONTEST = "Starmoen Training Day";

// SP, MP and FP, and five free catalogue turn points between and around them, all below the toolbar and banner at zoom 12.
const VIEW = [60.8225, 11.2811, 12] as const;
const SP = [60.795, 11.14] as const;
const MP = [60.835, 11.285] as const;
const FP = [60.795, 11.43] as const;
const C1 = [60.87, 11.19] as const;
const C2 = [60.765, 11.215] as const;
const C3 = [60.872, 11.36] as const;
const C4 = [60.765, 11.355] as const;
const C5 = [60.805, 11.285] as const;

// Every pilot declares these three points; on this route the generator puts TP 1 before MP and TP 2 and TP 4 after it
const TARGETS = "TP 1,TP 2,TP 4";

export default defineTutorial({
  title: "Task 2.A3 Contract navigation with time controls",
  subtitle: "Build the route, make the task, and follow the pilots' declarations from the flight order to the live map and the score.",
  series: "Route creation",
  next: "",
  description: [
    "Contract navigation with time controls (CIMA task 2.A3) lets each pilot plan their own flight. The organiser fixes " +
      "three points, the start, a middle point and the finish, and publishes a catalogue of free turn points. Each pilot " +
      "declares which of the free points they will fly, before and after the middle point, and a period T: the middle point " +
      "is due T after the start, the finish two T after it. The more declared points flown in order, the higher the score.",
    "This tutorial is for contest organisers, and useful for pilots who want to see what is expected of them. It builds " +
      "the route and the task in Air Sports Live Tracking, then shows a pilot's declaration and the flight order made from it. " +
      "On the live map it shows the free turn points everyone may choose from, a pilot's own declared route, and three " +
      "scored flights: a perfect one, one with the middle point 8 seconds late, and one that leaves out a declared point.",
  ],
  learn: [
    "Build the route: the three fixed points and the free turn points",
    "Create the navigation task from the route",
    "See what a pilot declares, and read the flight order made from it",
    "Tell the free turn points from a pilot's declared route on the live map",
    "Understand the score: declared points shared against the best pilot, and three time gates",
  ],
  links: [
    { label: "Route editor", url: "/routeeditor/" },
    { label: "CIMA task guide, 2.A3 contract navigation", url: "airsports.no/docs/11_CIMA_Task_Guide" },
    { label: "Register for a navigation task", url: "airsports.no/docs/16_Register_for_a_Navigation_Task" },
    { label: "The live map", url: "airsports.no/docs/15_Live_Map" },
  ],
  // What the tutorial creates, deleted before every recording. The fictional pilots are replaced by tutorial_flights itself.
  cleanUp: {
    routes: [ROUTE],
    navigationTasks: [ROUTE],
    contest: CONTEST,
  },
  startUrl: "/routeeditor/create",
  async run() {
    await say(
      "This tutorial builds a route for task 2.A3, contract navigation with time controls, and follows it to the pilots' declarations, the live map and the score.",
      { aside: true },
    );

    // ── The three points ──
    await chapter("The three points");
    await narrate("Choose {2.A3, contract navigation}.", async () => {
      await page.getByRole("button", { name: /^2\.A3 Contract navigation/ }).click();
    });
    await map.view(...VIEW);
    await narrate(
      "In this task the pilot picks the route, so yours is only {three points}: the start point, the middle point and the finish point.",
      async () => {
        await highlight(page.locator('[data-step="route_waypoint"]'), { label: "Exactly three waypoints", durationMs: 3500 });
      },
    );
    // The three clicks follow each other at the pace they were recorded, about as the names are said
    await narrate("{Click them} in the order they are flown. The editor names them SP, MP and FP.", async () => {
      await map.click(...SP);
      await map.click(...MP);
      await map.click(...FP);
    });

    // ── Catalogue points ──
    await chapter("Catalogue points");
    // The first point is placed a moment into the sentence, the next four follow at the pace they were recorded
    await narrate(
      "Next comes the catalogue: free turn points the pilots may choose to fly. Place at least one. Here we place five.",
      async () => {
        await map.click(...C1);
        await map.click(...C2);
        await map.click(...C3);
        await map.click(...C4);
        await map.click(...C5);
      },
    );
    await say("A pilot may fly any of them, before or after the middle point, but each only once.", { aside: true });
    await page.getByTestId("map-mode-banner").getByRole("button", { name: "Done, next step" }).click();
    await narrate("Give the route {a name}.", async () => {
      await page.getByRole("textbox", { name: "Route Name" }).fill(ROUTE);
    });
    await narrate("Then {save it}.", async () => {
      await page.getByRole("button", { name: "Save Route" }).click();
    });
    await page.waitForURL(/\/routeeditor\/edit\/\d+/);
    await page.waitForTimeout(1500);

    // ── Create the task ──
    await startHidden();
    await page.goto("/routeeditor/");
    await page.getByRole("searchbox", { name: "Search routes by name" }).fill(ROUTE);
    await page.getByRole("button", { name: "Create task" }).waitFor();
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(800);
    await endHidden();
    await chapter("Create the task");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose 2.A3}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.getByRole("option", { name: "2.A3 Contract navigation with time controls", exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(ROUTE);
      // Early today: the generated flights must be in the past
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate(
      "It gets the {CIMA scorecard}. The box explains in words how the task is scored.",
      async () => {
        await highlight(page.getByText("How this task is scored", { exact: true }).locator("xpath=../.."), { durationMs: 4500 });
      },
    );
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1500 });
    });
    await camera("wide");
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    const proceed = page.getByRole("button", { name: "Continue" });
    if (await proceed.isVisible({ timeout: 3000 }).catch(() => false)) await proceed.click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);

    // Still hidden: three fictional pilots, flown and scored. All declare TP 1 before MP and TP 2 and TP 4 after it. The first
    // flies perfectly, the second is 8 s late at MP, the third leaves TP 2 out. tutorial_flights saves each declaration with SP
    // first, as the pilot's page does (a sequence without SP shows wrong on that page: finding 2026-12-28).
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", ROUTE, "--contest", CONTEST, "--flights", "3",
      "--recipe", "paths", "--paths", "MP:8s;TP 2:skip", "--targets", TARGETS, "--spacing-seconds", "40-60", "--json",
    ]);
    const contestId: number = flown.contest.id;
    const taskId: number = flown.task.id;
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    const names: string[] = flown.contestants.map((c: any) => c.name);
    await page.goto(`/declaration/${ids[0]}`);
    await page.getByRole("heading", { name: "Your period T" }).waitFor();
    await page.waitForTimeout(1000);
    await endHidden();
    await camera("auto");

    // ── The declaration ──
    await chapter("The declaration");
    await say(
      "Three fictional pilots have entered and flown the task. Before take-off each declared a plan on this page, made for a phone.",
      { aside: true },
    );
    const lanes = page.locator("section, .card").filter({ has: page.getByRole("heading", { name: "Your turn points, in order" }) }).last();
    await narrate(
      "The pilot {chooses catalogue points} in two lanes: before the middle point and after it. This one flies TP 1, then MP, then TP 2 and TP 4.",
      async () => {
        await highlight(lanes, { label: "Chosen turn points", durationMs: 6000 });
      },
    );
    await say("More points can earn more, but a declared point that is not flown takes one off.", { aside: true });
    const period = page.locator("section, .card").filter({ has: page.getByRole("heading", { name: "Your period T" }) }).last();
    await narrate(
      "The pilot also chooses {the period T}. The middle point is due T after the start point, and the finish point two T after it.",
      async () => {
        await period.evaluate((el) => el.scrollIntoView({ block: "center" }));
        await highlight(period, { label: "Period T", durationMs: 5000 });
      },
    );
    // Not pressed: the declaration shown is the one the pilot flew
    await narrate("{Save} makes the flight order from the declaration. The declaration is required in this task.", async () => {
      await highlight(page.getByRole("button", { name: /Save declaration/ }), { label: "The pilot saves here", durationMs: 4000 });
    });

    // ── Flight order ──
    // The flight order takes a while to draw, and each showPdf is a blank pane until it has: load it hidden
    await startHidden();
    // Made in the command's own process, with the code on disk (the development Celery worker may be older)
    await backend("tutorial_flight_order", ["--owner", account.email, "--contestant", String(ids[0]), "--json"], { timeoutMs: 180000 });
    const flightOrderPath = await flightOrder(taskId, ids[0], { saveTo: "out/findings/task2.a3-fo.pdf" });
    await showPdf(flightOrderPath, { pages: [3, 4], width: 0.62 });
    await page.waitForTimeout(1000);
    await endHidden();
    await chapter("Flight order");
    await say("The flight order shows the declared route, so declarations come first.", { aside: true });
    await narrate(
      "The {table} lists the declared turn points with their leg times, and the times at SP, MP and FP that the pilot must hit.",
      async () => {
        await highlight(await pdfRegion(3, { x: 0.04, y: 0.03, width: 0.66, height: 0.17 }), {
          label: "The declared points and gate times",
          durationMs: 5000,
        });
      },
    );
    await narrate("The {map} shows the pilot's own route, with the planned time at each point.", async () => {
      await zoomPdf(4, { y: 0.295, height: 0.37, x: 0.035, width: 0.93 });
    });
    await say("Nothing of the catalogue that this pilot did not choose is on it.", { aside: true });

    // ── The free turn points ──
    // Nobody selected, the replay paused just before the first take-off
    const busyStart = new Date(Date.parse(flown.busy_window.start) - 5 * 1000).toISOString();
    await startHidden();
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=12&time=${encodeURIComponent(busyStart)}`);
    await page.getByRole("button", { name: "Play", exact: true }).waitFor();
    await page.waitForTimeout(1000);
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await chapter("The free turn points");
    await camera("wide");
    await say("On the live map, with nobody selected, the route is only the gates of SP, MP and FP.", { aside: true });
    await narrate(
      "Every free turn point is drawn {as an amber ring} with its name, and no line between them: it is the catalogue the pilots chose from.",
      async () => {
        await highlight(page.locator(".available-point-label").filter({ hasText: "TP 3", visible: true }), { label: "A free turn point", durationMs: 4500 });
      },
    );
    await narrate(
      "Press {Play}. Spectators see every option, and each track shows the choice a pilot made.",
      async () => {
        await page.getByRole("button", { name: "Play", exact: true }).click();
      },
      { wait: false },
    );
    await pause(14000);

    // ── A pilot's route ──
    await chapter("A pilot's route");
    await narrate(
      `{Select ${names[2]}}, and the free points give way to her declared route, with the planned time at each point.`,
      async () => {
        await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[2]) }).click();
      },
      { wait: false },
    );
    await pause(5000);
    // Hidden: the replay clock to 20 s before her MP (scored on time), then on towards TP 4
    await startHidden();
    // Her planned time at MP, from the contestants API (the planned times are gate_times)
    const mp: number = await page.evaluate(async ([contest, task, id]) => {
      const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/${id}/`);
      const contestant = await response.json();
      return Date.parse(contestant.gate_times.MP);
    }, [contestId, taskId, ids[2]]);
    {
      await page.getByRole("slider", { name: "Replay time" }).evaluate((element, time) => {
        const input = element as HTMLInputElement;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(time));
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }, mp - 20 * 1000);
    }
    // Moving the slider pauses the replay: play on
    const play = page.getByRole("button", { name: "Play", exact: true });
    if (await play.isVisible()) await play.click();
    await page.waitForTimeout(800);
    await endHidden();
    // At 12x from 20 s before her MP: MP after about 2 s, TP 4 after about 39 s
    await say("She has crossed MP on time. Her plan says TP 2 next, but she flies straight on towards TP 4.", { wait: false, aside: true });
    await pause(32000);
    await say("At TP 4 the log scores V plus one, and V minus one for TP 2: declared, and not flown.", { wait: false, aside: true });
    await pause(12000);

    // ── The result ──
    const after = new Date(Date.parse(flown.busy_window.end) + 15 * 60 * 1000).toISOString();
    const gates = page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) });
    const summary = page.getByText(/of best/).locator("xpath=..");
    const choose = async (index: number) => {
      // The Ranking tab exists once a pilot is selected
      const tab = page.getByRole("tab", { name: "Ranking", exact: true });
      if (await tab.isVisible()) await tab.click();
      await page.getByRole("list", { name: "Ranking" }).getByRole("button", { name: new RegExp(names[index]) }).click();
    };
    await startHidden();
    // Nobody selected, after every landing: the ranking shows the final scores
    await page.goto(`/competition-map/${contestId}/${taskId}?mode=playback&speed=8&time=${encodeURIComponent(after)}`);
    await page.locator(".leaflet-container").waitFor();
    await page.getByText(/Downloading data/).waitFor({ state: "hidden", timeout: 60000 });
    await page.waitForTimeout(1500);
    await endHidden();
    await camera("auto");
    await chapter("The result");
    await narrate("{The ranking}: 1000, 995 and 567.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4000 });
    });
    await say("Each declared point flown in order adds one to V. The best V gets the full share of a thousand.", { aside: true });
    // Selecting a pilot sets the replay clock to that pilot's flight: the switches are hidden
    await startHidden();
    await choose(1);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate(`{${names[1]}} flew the same points, but crossed MP 8 seconds late.`, async () => {
      await highlight(gates, { durationMs: 4000 });
    });
    await narrate("SP, MP and FP are worth 180 each, less a point per second: {1532 of 1540}, and 995.", async () => {
      await highlight(summary, { durationMs: 4000 });
    });
    await startHidden();
    await choose(2);
    await gates.waitFor();
    await page.waitForTimeout(1500);
    await endHidden();
    await narrate(`{${names[2]}} has two points flown and one missed: V is one, a third of the share.`, async () => {
      await highlight(page.getByText("Measure, compared with the best flight").locator("xpath=.."), { durationMs: 4500 });
    });
    await narrate("With her three time gates on time, {that is 567}.", async () => {
      await highlight(summary, { durationMs: 3500 });
    });
    await say("Declare only what you can fly.", { aside: true });
    await say("That is task 2.A3: a catalogue for everyone, a contract for each pilot.", { aside: true });
  },
});
