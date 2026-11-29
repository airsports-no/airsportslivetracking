import { defineTutorial } from "../src/runner/tutorial";
import { liveMapPath } from "../src/runner/demo";

// Footage for the sample advertisement (ads/sample.ts): the live map replaying the demonstration contest, phone page (540x960).
// Needs the contests from: docker exec tracker_daphne python manage.py seed_tutorial_data --owner tutorials@demo.invalid
export default defineTutorial({
  title: "Live map replay (phone)",
  // The site's phone layout, which is what pilots see: the source for a vertical advertisement
  viewport: { width: 540, height: 960 },
  subtitle: "Footage for the sample advertisement",
  async run() {
    // The ids differ from machine to machine: found by the contest's and the task's names, through the site's API
    const path = await liveMapPath(page, "Starmoen Open", "Precision navigation", "mode=playback&autoplay=true&speed=8");
    // Opening the map is cut from the footage
    await startHidden();
    await page.goto(path);
    await page.locator(".leaflet-container").first().waitFor();
    await page.waitForTimeout(4000);
    await endHidden();
    await chapter("Replay");
    // The replay plays by itself: pause() keeps these seconds in the footage
    await pause(28000);
  },
});
