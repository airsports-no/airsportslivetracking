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
