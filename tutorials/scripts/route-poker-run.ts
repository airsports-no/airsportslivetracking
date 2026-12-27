import { defineTutorial } from "../src/runner/tutorial";

// Everything the video creates has a fictional name only this tutorial uses, and is in cleanUp
const ROUTE = "Bluff Creek Poker Route";
const CONTEST = "Bluff Creek Poker Run";
const TASK = "Bluff Creek poker";
// The width every gate gets: a card is dealt within half of it of the point
const GATE_WIDTH = "1.5";

// Five gates near Starmoen, legs of 3 to 3.5 NM with turns of 60, 30 and 60 degrees. The bend at WP 3 is gentle on purpose: a pilot
// who leaves WP 3 out flies straight from WP 2 to WP 4 and passes about 300 m outside its circle. The whole route fits one screen at
// zoom 12 around VIEW, below the toolbar
const ZOOM = 12;
const VIEW = [60.772, 11.24, ZOOM] as const;
const SP = [60.76, 11.1] as const;
const TP1 = [60.811, 11.16] as const;
const TP2 = [60.811, 11.28] as const;
const TP3 = [60.782, 11.383] as const;
const FP = [60.732, 11.383] as const;
// The three pilots: #1 flies through every gate, #2 leaves WP 3 out (straight from WP 2 to WP 4, about 300 m outside its circle), #3 flies
// the gates from the finish to the start. The seed deals the same hands every time: #1 two pairs, #2 a high card from four cards, #3 a pair
const FLIGHTS = ["--flights", "3", "--recipe", "clean", "--skip-gates", "2:WP 3", "--reverse-gates", "3", "--seed", "278"];

export default defineTutorial({
  title: "A poker run",
  subtitle: "Gates that deal playing cards, their width, any order, a missed gate, and the hands at the end.",
  series: "Route creation",
  description: [
    "A poker run is a relaxed flying event. Every gate of the route deals the pilot a playing card the first time the track crosses it, in any order, " +
      "and at the end the best poker hand wins. A gate is a circle round a waypoint, as wide as the gate: there is no area to draw and no time to meet.",
    "This video is for organisers. It draws a poker route in the route editor, widens its gates, makes a Poker run task of it, and follows three generated flights on the live map: " +
      "one through every gate, one that passes just outside a gate and gets no card for it, and one that flies the route backwards. It ends with the cards and hands, and where an organiser can change a hand.",
  ],
  learn: [
    "Draw a poker route, where every waypoint is a gate that deals one card",
    "Set the gate widths, and understand that a card is dealt for crossing the circle",
    "Know that the gates can be flown in any order, and that a missed gate only costs its card",
    "Read the pilots' cards and hands on the live map",
    "Find a pilot's cards on the task page, and deal or remove one by hand",
  ],
  links: [
    { label: "The route list", url: "/routeeditor/" },
    { label: "Organizing and flying a poker run", url: "airsports.no/docs/09_Quick_Start_Poker_Run" },
    { label: "Route creation and task configuration", url: "airsports.no/docs/04_Route_Creation_and_Tasks" },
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
    await page.getByRole("button", { name: /^Poker run/ }).waitFor();
    await page.waitForTimeout(800);
    await endHidden();

    // ── Introduction ──
    await chapter("Introduction");
    await say("In a poker run, every gate the pilot flies through deals a playing card. At the end, the best poker hand wins.", { aside: true });
    await say("This video draws a poker route, makes a task of it, and follows three flights.", { aside: true });

    // ── The route ──
    await chapter("The gates");
    await narrate("Choose {Poker run}.", async () => {
      await page.getByRole("button", { name: /^Poker run/ }).click();
      await map.view(...VIEW);
    });
    await narrate("Click {the start point}.", async () => {
      await map.click(...SP);
    });
    await narrate("Then {a waypoint} over each airfield or landmark of the run.", async () => {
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
    await say("Every point of the route is a gate, and every gate deals one card. Five gates make a hand of five.", { aside: true });
    await say("A gate is a circle round its point. The card is dealt when the track crosses into it: there is no area to draw.", { aside: true });

    // ── Gate widths ──
    await chapter("Gate widths");
    await narrate("The circle is as wide as the gate. To widen them all, open {More}.", async () => {
      await page.getByRole("button", { name: "More actions" }).click();
    });
    await narrate("And choose {Gate widths}.", async () => {
      await page.getByRole("menuitem", { name: "Gate widths" }).click();
    });
    await narrate("Choose {all the gates}.", async () => {
      await page.locator("dialog").getByRole("button", { name: "All", exact: true }).click();
    });
    await narrate("Write {the new width}, in nautical miles.", async () => {
      await page.getByLabel("New width (NM)").fill(GATE_WIDTH);
    });
    await narrate("And {apply it}.", async () => {
      await page.locator("dialog").getByRole("button", { name: /^Apply to/ }).click();
    });
    await page.locator("dialog").getByRole("button", { name: "Close", exact: true }).click();
    await say("A wider gate is easier to hit, which suits a relaxed event. There is no time to meet, and the gates can be flown in any order.", { aside: true });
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
    await chapter("The task");
    await narrate("In the route list, press {Create task}.", async () => {
      await page.getByRole("button", { name: "Create task" }).click();
    });
    await narrate("{Choose Poker Run}.", async () => {
      await page.getByRole("combobox", { name: "Task type Choose a task type" }).click();
      await page.locator(".my-react-select__option").getByText("Poker run", { exact: true }).click();
    });
    await narrate("{Choose the contest}.", async () => {
      await page.getByRole("combobox", { name: /Contest/ }).click();
      await page.keyboard.insertText(CONTEST);
      await page.getByRole("option", { name: CONTEST }).click();
    });
    await narrate("Give the task {a name and its times}.", async () => {
      await page.getByRole("textbox", { name: "Name" }).fill(TASK);
      await page.getByRole("textbox", { name: "Start time" }).fill(`${day(0)}T06:00`);
      await page.getByRole("textbox", { name: "Finish time" }).fill(`${day(0)}T18:00`);
    });
    await narrate("The {scorecard} is the Pilot Poker Run. The hand is the score, and only zones take points off it.", async () => {
      await highlight(page.getByText("Pilot Poker Run", { exact: true }), { durationMs: 4000 });
    });
    await narrate("Then {press Create navigation task}.", async () => {
      await highlight(page.getByRole("button", { name: "Create navigation task" }), { durationMs: 1800 });
    });
    await startHidden();
    await page.getByRole("button", { name: "Create navigation task" }).click();
    await page.waitForURL(/\/mission-dashboard\/\d+\/task\/\d+/);
    const taskId = Number(page.url().match(/\/task\/(\d+)/)![1]);
    const flown = await backend("tutorial_flights", [
      "--owner", account.email, "--task", TASK, "--contest", CONTEST, ...FLIGHTS, "--json",
    ]);
    const ids: number[] = flown.contestants.map((c: any) => c.id);
    // When each card was dealt (UTC), from the pilot's log: "Received card ..." under the gate
    const cardTime = async (id: number, gate: string, leadSeconds: number): Promise<string> =>
      page.evaluate(async ([contest, task, contestant, name, lead]) => {
        const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/${contestant}/score_data/`);
        const data: any = await response.json();
        const entries: any[] = data.score_log_entries ?? data.log_entries ?? [];
        const entry = entries.find((e) => e.gate === name && /Received card/.test(e.message ?? ""));
        if (!entry) throw new Error(`no card at ${name}: ` + JSON.stringify(entries).slice(0, 400));
        return new Date(new Date(entry.time).getTime() - Number(lead) * 1000).toISOString();
      }, [contestId, taskId, id, gate, leadSeconds] as const);
    // The last card of the field, two minutes on (UTC): the replay clock where every pilot is finished
    const afterLastCard = async (): Promise<string> =>
      page.evaluate(async ([contest, task, list]) => {
        let last = 0;
        for (const id of list as number[]) {
          const response = await fetch(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/${id}/score_data/`);
          const data: any = await response.json();
          for (const e of data.score_log_entries ?? data.log_entries ?? []) last = Math.max(last, new Date(e.time).getTime());
        }
        return new Date(last + 2 * 60 * 1000).toISOString();
      }, [contestId, taskId, ids] as const);
    const firstAtWp2 = await cardTime(ids[0], "WP 2", 25);
    const secondNearWp3 = await cardTime(ids[1], "WP 2", -160);
    const finished = await afterLastCard();
    await endHidden();

    // ── Live map ──
    const replay = (id: number, extra = "") => `/competition-map/${contestId}/${taskId}?mode=playback&contestant=${id}${extra}`;
    const log = () => page.getByRole("list", { name: "Navigation log" });
    const gateRow = (gate: string) => page.locator("table", { has: page.getByRole("columnheader", { name: "Required" }) }).getByRole("button").filter({ hasText: gate });
    const setClock = async (time: string) => {
      await page.getByRole("slider", { name: "Replay time" }).evaluate((element, value) => {
        const input = element as HTMLInputElement;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(value));
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }, new Date(time).getTime());
      await page.waitForTimeout(1000);
    };
    // Closer, round the middle of the map: the keyboard zooms by whole steps, the same in a check and a recording
    const zoomIn = async (steps: number) => {
      await page.locator(".leaflet-container").focus();
      for (let step = 0; step < steps; step++) {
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

    // The first pilot shortly before the second gate: the gate's row puts it in the middle of the map (the card's log line would too,
    // but leaves a popup over the map), and the clock is set 25 seconds before the card
    await startHidden();
    await openReplay(replay(ids[0], `&speed=4&time=${encodeURIComponent(firstAtWp2)}`));
    await gateRow("WP 2").click();
    await page.waitForTimeout(2500);
    await setClock(firstAtWp2);
    await zoomIn(1);
    await endHidden();
    await chapter("A card for each gate");
    await camera("wide");
    await narrate("Three generated pilots have flown the task. The first is close to the second gate. {Press Play}.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("As the track crosses into the circle, the card is dealt. Its line in the log lights up, and the score goes up.", { wait: false, aside: true });
    await pause(9000);
    await narrate("{The hand} lies above the pilot's name. In a replay it shows every card from the start; the log says when each was dealt.", async () => {
      await highlight(page.locator('[aria-label="Poker hand"]'), { durationMs: 4500 });
    });

    // The second pilot on the leg to the third gate, which the pilot leaves out
    await startHidden();
    await openReplay(replay(ids[1], `&speed=8&time=${encodeURIComponent(secondNearWp3)}`));
    await gateRow("WP 3").click();
    await page.waitForTimeout(2500);
    await setClock(secondNearWp3);
    // Two steps in: the track passes about 300 m outside the circle, some 60 pixels at this zoom
    await zoomIn(2);
    await endHidden();
    await chapter("A missed gate");
    await narrate("The second pilot cuts the corner at the third gate. {Press Play}.", async () => {
      await page.getByRole("button", { name: "Play", exact: true }).click();
    });
    await say("The track passes just outside the circle, so no card is dealt there.", { wait: false, aside: true });
    await pause(12000);
    await narrate("The log has {four cards}, and none for the third gate.", async () => {
      await highlight(log(), { durationMs: 4000 });
    });
    await say("A missed gate costs nothing but its card. Still, four cards rarely make a good hand.", { wait: false, aside: true });
    await pause(6500);

    // The third pilot, finished: the whole route and the log in the order the cards were dealt
    await startHidden();
    await openReplay(replay(ids[2], `&time=${encodeURIComponent(finished)}`));
    await endHidden();
    await chapter("Any order");
    await narrate("The third pilot flew the route {the other way round}, from the finish to the start.", async () => {
      await highlight(log(), { durationMs: 4500 });
    });
    await say("Every gate still dealt its card. Only the crossing counts, not the order.", { aside: true });
    await camera("auto");

    // ── The hands ──
    await startHidden();
    await openReplay(`/competition-map/${contestId}/${taskId}?time=${encodeURIComponent(finished)}&mode=playback`, page.getByRole("list", { name: "Ranking" }));
    await endHidden();
    await chapter("The hands");
    await narrate("{The ranking} puts the best hand first. Two pairs beat one pair, and a pair beats a high card.", async () => {
      await highlight(page.getByRole("list", { name: "Ranking" }), { durationMs: 4500 });
    });

    await startHidden();
    await page.goto(`/mission-dashboard/${contestId}/task/${taskId}`);
    const secondRow = page.locator("tbody tr", { hasText: "Chuck the Pilot" });
    await secondRow.getByText("Actions").waitFor();
    await page.mouse.move(1750, 950);
    await page.waitForTimeout(1500);
    await endHidden();
    const cards = page.locator("dialog[open]").locator(".modal-box");
    await narrate("On the task page, open the second pilot's {Actions} menu.", async () => {
      await secondRow.getByText("Actions").click();
    });
    await page.getByRole("button", { name: "Playing cards" }).click();
    await cards.getByText(/Current hand/).waitFor();
    await narrate("{Playing cards} lists the cards, the gate that dealt each, and the hand they make.", async () => {
      await highlight(cards, { durationMs: 4500 });
    });
    await narrate("If a tracker loses a pilot over a gate, deal its card here: {choose the gate}, then a card or Random, and Assign.", async () => {
      await cards.locator("select").first().selectOption({ label: "WP 3" });
    });
    await say("A gate that already has a card does not get a second one, so check the gate before you assign.", { aside: true });
    await cards.getByRole("button", { name: "✕" }).click();
    await say("Points that are gates, a width that suits the pilots, and the best hand at the end: that is a poker run.", { aside: true });
  },
});
