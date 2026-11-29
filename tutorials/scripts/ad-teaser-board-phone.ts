import { defineTutorial } from "../src/runner/tutorial";
import { teaserReplayPath } from "../src/runner/demo";

// Footage for the pilot teaser (ads/pilot-teaser.ts): the ranking in the side panel while gates are passed. Phone page (540x960): the phone layout.
// Needs the contests from: docker exec tracker_daphne python manage.py seed_tutorial_data --owner tutorials@demo.invalid
export default defineTutorial({
  title: "Teaser: the leaderboard (phone)",
  subtitle: "Footage for the pilot teaser",
  viewport: { width: 540, height: 960 },
  async run() {
    // From 09:14:00 UTC the ten aircraft are in the air on the route; 20 times real time
    const path = await teaserReplayPath(page, { time: "09:14:00", speed: 20 });
    await startHidden();
    await page.goto(path);
    await page.locator(".leaflet-container").first().waitFor();
    await page.waitForTimeout(1500);
    // The phone layout shows the ranking over the map once the side panel is opened
    await page.mouse.click(30, 56);
    await page.waitForTimeout(1200);
    // Press play as the last thing in the hidden part, so the replay clock starts with the shot
    await page.getByRole("button", { name: "Play", exact: true }).click();
    // Mouse off the map and the controls: no hover label, no open menu
    await page.mouse.move(530, 950);
    await endHidden();
    await chapter("Board");
    await pause(11000);
  },
});
