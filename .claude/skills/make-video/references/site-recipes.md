# Site recipes

Locators, waits and page behaviours that worked when a video was made. The website changes: each entry has the date it
was checked. Verify an entry against the current code or with `npm run check` before relying on it, correct it when it
is wrong, and add what you learn.

Recording size in these notes is 1920x1080 unless stated.

## Route editor (checked 2026-11-29, making the 2.A5 tutorial)

**Opening a new route.** `/routeeditor/create` opens with the task choice window ("What is this route for?") over the
map. Nothing behind it can be clicked until a task is chosen or it is closed.
- A task: `page.getByRole('button', { name: /2\.A5 Navigation with unknown legs/ })` (the button's name starts with the
  task's label).
- Choosing a task opens the guide panel with its first unmet step active.

**The guide panel.** Each step is a card with `data-step="<tool>"`: `route_waypoint`, `unknown_leg_point`,
`extension_waypoint`, `hidden_gate`, `photo`, and the other tools of `react_vite/src/features/route-editor/guideTools.ts`.
Every card has buttons with the same names (Add, Done), so scope them: `page.locator('[data-step="hidden_gate"]')
.getByRole('button', { name: ... })`. The toolbar's "Task Wizard" button reopens the panel.

**The mode banner** on the map: `page.getByTestId('map-mode-banner')`. Its "Done, next step" and "Stop" have the same
names as buttons in the panel: scope them to the banner.

**Toolbar tools.** `getByRole('button', { name: 'Hidden gate', exact: true })` needs `exact`, because the guide's
"Place hidden gates" also matches. Below 1536 px wide the placing tools show icons only, but keep their accessible
names. "Gate widths" is under "More".

**The map.**
- `map.view(lat, lng, zoom)` and `map.click(lat, lng)` wait for the map to exist and be still; no extra wait is needed.
- The top 175 px of the map is under the toolbar and the banner. A click there lands on them, not the map. Plan the
  route so every point is below about 190 px from the top at the view you use.
- At zoom 12 near 60.8 N: about 2900 px per degree of longitude and 5970 px per degree of latitude. A route spanning
  0.12 degrees of latitude and 0.26 of longitude fits one screen.
- Legs shorter than about 2.5 NM or turns sharper than 90 degrees bring a "turn is too sharp" warning and a "Save
  anyway?" dialog on saving. Legs of 5 km or more with turns of 70 to 85 degrees save cleanly.
- Prefer `map.view` to recorded `map.drag` pans: it is shorter in the script and steadier in the video.

**Saving.** Route name: `getByRole('textbox', { name: 'Route Name' })`. Save: `getByRole('button', { name: 'Save Route' })`.
Back to the list is a link named "Back".

**Known faults seen (report again if still present).**
- After clicking a backbone waypoint to make it an unknown-leg point, the first map click for its extension waypoint
  does nothing; selecting the point again makes the next click work.
- While an unknown-leg step runs, the guide panel is replaced by the point list although the banner still offers
  "Done, next step"; "Task Wizard" brings the panel back.

## Creating a task from the route list (checked 2026-11-29)

- Search the route by name first (`getByRole('searchbox', { name: 'Search routes by name' })`), then "Create task" on
  its card: with several cards the card's own actions are ambiguous.
- Task type: `getByRole('combobox', { name: 'Task type Choose a task type' })`, then `getByRole('option', { name: '<exact
  label>', exact: true })`. Without `exact` the list filter's select matches too.
- Contest: `getByRole('combobox', { name: /Contest/ })`, then the option by the contest's name.
- Start and finish are datetime-local text boxes: fill `` `${day(0)}T06:00` ``. An early start keeps generated flights
  in the past.
- Creating goes straight to the task page. Wait for the address `/mission-dashboard/<contest>/task/<task>` before the
  next step, and read the ids from it if you need them.

## Flight order (checked 2026-11-29)

The development environment makes real flight orders (Celery worker and map tiles running), in 15 to 20 seconds, as a
PDF of about 20 MB. `tutorials/scripts/task2.a5.ts` has `generateFlightOrder(page, taskId, contestantId)`: it posts to
the address the site's own button uses and polls until the contestant's order is complete. Then
`showPdf(contestant.flight_order_path)` with the path from `tutorial_flights --json`.

- Find regions once with `npm run pdf-grid -- <file.pdf>` and copy the fractions.
- `zoomPdf` fills the frame's width, so a 16:9 frame shows a band about 0.4 of an A4 page's height. For the 2.A5 order
  the map is page 4, band `y 0.315, height 0.37, x 0.035, width 0.93`; the unknown-leg photos are page 5,
  `x 0.04, y 0.05, width 0.92, height 0.27`. Other task types lay their pages out differently: measure.
- Known fault seen: a hidden gate on a leg that IS drawn on the contestants' map appears on that map as "Secret n".

## Live map and replay (checked 2026-11-29)

- Path: `/competition-map/<contest>/<task>`; replay: add `?mode=playback&autoplay=true&speed=12`. Add
  `&contestant=<id>` for one flight.
- Wait for `.leaflet-container`, inside a hidden part.
- The replay starts a minute before the first start gate. A 5 km leg at 100 knots takes about 8 seconds at 12x.
- A running replay is not cut as dead time, but a line spoken over it freezes the picture if the line is longer than
  the `pause` given: make the pause at least as long as the line.
- Secret elements: `getByRole('button', { name: 'Map settings' })` (a div with the button role), then
  `getByRole('checkbox', { name: /^Secret gates/ })`. The menu stays open while it has focus: blur it with
  `await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())` before the next shot. The toggle
  is only offered when the task has "display secrets" on.
- The phone layout's map view has no leaderboard; the desktop layout shows it in the side panel.
- Labels on the map call hidden gates "Secret n"; the documentation says "hidden gate". Use the documentation's word in
  narration and expect the other on screen.

## How long things take (2026-11-29, this development machine)

| Step | Time |
|---|---|
| `npm run check` of a full task-type tutorial | about 50 s |
| `tutorial_flights`, two pilots | 12 to 17 s |
| A real flight order | 15 to 20 s |
| Recording a 4-minute tutorial | 3 to 4 min |
| Draft render of it | about 2.5 min |
| Draft render of an 18 s ad, per shape | about 16 s |
