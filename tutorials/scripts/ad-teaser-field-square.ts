import { defineTutorial } from "../src/runner/tutorial";
import { teaserReplayPath } from "../src/runner/demo";

// Footage for the pilot teaser (ads/pilot-teaser.ts): the whole field on the route, nobody selected. Square page (1080x1080).
// Needs the contests from: docker exec tracker_daphne python manage.py seed_tutorial_data --owner tutorials@demo.invalid
export default defineTutorial({
  title: "Teaser: the field (square)",
  subtitle: "Footage for the pilot teaser",
  viewport: { width: 1080, height: 1080 },
  async run() {
    // From 09:15:00 UTC the ten aircraft are in the air on the route; 6 times real time
    const path = await teaserReplayPath(page, { time: "09:15:00", speed: 6 });
    await startHidden();
    await page.goto(path);
    await page.locator(".leaflet-container").first().waitFor();
    await page.waitForTimeout(1500);
    // Zoom in a little on the route: it fills the page's height
    await page.mouse.move(715, 560);
    await page.mouse.wheel(0, -40);
    await page.waitForTimeout(1200);
    // Press play as the last thing in the hidden part, so the replay clock starts with the shot
    await page.getByRole("button", { name: "Play", exact: true }).click();
    // Mouse off the map and the controls: no hover label, no open menu
    await page.mouse.move(1060, 1070);
    await endHidden();
    await chapter("Field");
    await pause(11000);
  },
});
