import { defineTutorial } from "../src/runner/tutorial";
import { teaserReplayPath } from "../src/runner/demo";

// Footage for the pilot teaser (ads/pilot-teaser.ts): one pilot followed over a gate, the score log beside the map. Wide page.
// Companions at the other pages: ad-teaser-gate-square (1080x1080), ad-teaser-gate-phone (540x960, the phone layout).
// Needs the contests from: docker exec tracker_daphne python manage.py seed_tutorial_data --owner tutorials@demo.invalid
export default defineTutorial({
  title: "Teaser: a gate (square)",
  subtitle: "Footage for the pilot teaser",
  viewport: { width: 1080, height: 1080 },
  async run() {
    // Pilot number 2, from 11 s before the PLANNED time of TP4: Chuck is 8 s early, so he crosses the gate three seconds into the shot
    const path = await teaserReplayPath(page, { contestant: 2, gate: "TP4", before: 11, speed: 1 });
    await startHidden();
    await page.goto(path);
    await page.locator(".leaflet-container").first().waitFor();
    await page.waitForTimeout(1500);
    // Zoom in on the pilot (the map follows the aircraft, so the zoom stays on it)
    await page.mouse.move(715, 520);
    await page.mouse.wheel(0, -70);
    await page.waitForTimeout(1200);
    // Following a pilot starts the replay by itself, and loading takes a variable time: stop it, set the clock to the start of
    // the shot, and press play as the last thing in the hidden part, so that the replay clock starts with the shot
    const pauseButton = page.getByRole("button", { name: "Pause", exact: true });
    if (await pauseButton.count()) await pauseButton.click();
    const startMs = new Date(new URL(path, "http://x").searchParams.get("time")!).getTime();
    await page.getByRole("slider", { name: "Replay time" }).evaluate((input: HTMLInputElement, ms: number) => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(ms));
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }, startMs);
    await page.waitForTimeout(1500);
    await page.getByRole("button", { name: "Play", exact: true }).click();
    // Mouse off the map and the controls: no hover label, no open menu
    await page.mouse.move(1060, 1070);
    await endHidden();
    await chapter("Gate");
    await pause(13000);
  },
});
