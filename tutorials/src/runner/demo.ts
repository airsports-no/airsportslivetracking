import type { Page } from "playwright";

type ContestPage = {
  next: string | null;
  results: { id: number; name: string; navigationtask_set?: { pk: number; name: string }[] }[];
};

// The address of a task's live map by the names of the contest and the task, read from the site (logged in) when the
// script runs, so a script does not hold ids that differ on every machine. The contests are the ones
// `python manage.py seed_tutorial_data --owner tutorials@demo.invalid` makes ("Starmoen Open", "Precision navigation").
// query: what follows the ? of the address, for the replay: "mode=playback&autoplay=true&speed=8"
export async function liveMapPath(page: Page, contestName: string, taskName: string, query = ""): Promise<string> {
  let url: string | null = "/api/v1/contests/";
  const seen: string[] = [];
  while (url) {
    const response = await page.request.get(url);
    if (!response.ok()) throw new Error(`The site's contest list answers ${response.status()} (${url})`);
    const contests = (await response.json()) as ContestPage;
    for (const contest of contests.results) {
      seen.push(contest.name);
      if (contest.name !== contestName) continue;
      const task = (contest.navigationtask_set ?? []).find((item) => item.name === taskName);
      if (task) return `/competition-map/${contest.id}/${task.pk}${query ? `?${query}` : ""}`;
    }
    url = contests.next;
  }
  throw new Error(
    `No task "${taskName}" in a contest "${contestName}" for this account (contests seen: ${seen.join(", ") || "none"}). ` +
      "Make it with: docker exec tracker_daphne python manage.py seed_tutorial_data --owner tutorials@demo.invalid",
  );
}

type TeaserContestant = { id: number; contestant_number: number; gate_times: Record<string, string> };

// The address of a purpose-made replay shot of the demonstration task ("Starmoen Open", "Precision navigation"): where the
// replay clock starts and how fast it runs. `contestant` (the number on the map) follows that pilot with the score log open;
// `gate` + `before` start the clock that many seconds before that pilot passes the gate, so a gate crossing is in the shot.
// `time` is a UTC time of the flight day, "HH:MM:SS". Used by the ad-teaser-* recording scripts.
export async function teaserReplayPath(
  page: Page,
  options: { time?: string; speed: number; contestant?: number; gate?: string; before?: number },
): Promise<string> {
  const base = await liveMapPath(page, "Starmoen Open", "Precision navigation");
  const [, contest, task] = base.match(/competition-map\/(\d+)\/(\d+)/)!;
  const response = await page.request.get(`/api/v1/contests/${contest}/navigationtasks/${task}/contestants/`);
  if (!response.ok()) throw new Error(`The contestants of the demonstration task answer ${response.status()}`);
  const contestants = (await response.json()) as TeaserContestant[];
  const pilot = options.contestant === undefined ? undefined : contestants.find((item) => item.contestant_number === options.contestant);
  if (options.contestant !== undefined && !pilot) throw new Error(`No contestant number ${options.contestant} in the demonstration task`);
  let start: string;
  if (pilot && options.gate) {
    const gateTime = pilot.gate_times[options.gate];
    if (!gateTime) throw new Error(`Contestant ${options.contestant} has no gate ${options.gate}`);
    start = new Date(new Date(gateTime).getTime() - (options.before ?? 5) * 1000).toISOString();
  } else {
    const day = Object.values(contestants[0].gate_times)[0].slice(0, 10);
    start = `${day}T${options.time}Z`;
  }
  const query = [`mode=playback`, `speed=${options.speed}`, `time=${start}`];
  if (pilot) query.push(`contestant=${pilot.id}`);
  return `${base}?${query.join("&")}`;
}
