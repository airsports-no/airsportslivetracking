import { defineTutorial } from "../src/runner/tutorial";

// A starting point: copy this file, record the clicks with windows/codegen.ps1 (see README.md) and paste them into run().
export default defineTutorial({
  title: "Finding your way around",
  subtitle: "Where to find your contests",
  // Shown above the title and in the header during the video
  series: "Getting started",
  // On the end screen, when there is a next tutorial to watch
  next: "Creating a contest",
  startUrl: "/",
  async run() {
    camera("wide");
    await say("Welcome to Air Sports Live Tracking. This short tour shows where to find your contests.");
    await overlay("Use the top navigation bar to switch between contests, routes, and live tracking.", {
      title: "Quick tip",
      position: "top-right",
    });
    camera("auto");
    await highlight(page.locator("#main-menu"), { label: "The main menu" });
    await say("Everything you manage starts from the menu at the top.", { wait: false });
    await page.getByRole("link", { name: "My contests" }).click();
  },
});
