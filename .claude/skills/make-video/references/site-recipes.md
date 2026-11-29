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

**Unknown-leg points, extension waypoints and the bend warning (checked 2026-11-29, after commit 2b6ac387).**
- The first extension click after choosing an unknown-leg point works (the old "select it again" step is gone), and the
  guide panel stays open during the step, so `page.locator('[data-step="unknown_leg_point"]').getByRole('button', { name:
  'Add more' })` can be clicked straight after "Done, next step" (do not click "Task Wizard" then: it toggles the panel).
- While the first extension waypoint is placed a faint amber dotted line (opacity 0.55, 2 px) shows the continuation of
  the inbound leg; it is hard to see on the busy map in a 1080p frame (use `overlay` and `camera("wide")` to point it
  out). A click within 8 screen pixels of it lands exactly on it (verified: clicked 4 px beside, no warning follows).
  The map snaps to WHOLE zoom levels: `map.view(lat, lng, 11.5)` becomes 12.
- A bend over 2.5 degrees: red dashed ring and a red label "line bends 35 deg" on the point (the label is
  `div[title^="Contestants can see where the line bends"]`, and the DOM holds several copies: use `.first()`), an alert
  in the guide under the extension card (`[data-step="extension_waypoint"]` `getByRole('alert')`; it is at the bottom of a
  long card and needs scrolling), a "Warnings" block above the point list when the guide is closed
  (`getByTestId('route-warnings')`), and toasts when saving. The warning vanishes as soon as the extension is dragged onto
  the line (`map.drag` from the marker's own position; the drag does not snap, so compute the target on the continuation).
- Extension on the continuation: compute it with the spherical formulas of `react_vite/src/utils/geoUtils.ts`: bearing
  = `(bearing(point, previous) + 180) % 360`, `getDestinationPoint(point, 4000, bearing)`, and click 4 px beside it.
- Unknown-leg point on a curve: tick "Add Curved Leg" (checkbox, shown only while placing backbone points; the control
  point is then placed by the editor, 0.2 of the chord to the left) before clicking the curve's END, which must be an
  ordinary turn point followed by at least one more waypoint (the real route continues from the new point to it). In the
  unknown-leg step click ON the curve (`map.click` at the Bezier point). The curve is cut, the end waypoint becomes the
  extension, undo restores it in one step. Bezier point: `(1-t)^2 P0 + 2(1-t)t C + t^2 P1` in latitude/longitude.
- Creating a task from a route with a curved leg shows a "Add a navigation task" dialog with corridor "sharp turn"
  warnings (the curve is tested as short legs, so any curve gives them); press "Continue".
- Extension waypoints get the NAME of the backbone point they replaced ("TP 1 (extension)" next to "UL Unknown leg 1").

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
PDF of about 20 MB. The script helper `flightOrder(taskId, contestantId)` (tool, `windows/flightorder.mjs`) posts to
the address the site's own button uses and polls until the contestant's order is complete, and returns the path
`showPdf` takes (the `flight_order_path` of `tutorial_flights --json`). (Moved into the tool; not yet run against the
site when written.)

- Find regions once with `npm run pdf-grid -- <file.pdf>` and copy the fractions.
- `zoomPdf` fills the frame's width, so a 16:9 frame shows a band about 0.4 of an A4 page's height. For the 2.A5 order
  the map is page 4 (a band is placed round the route: `y 0.34, height 0.28, x 0.14, width 0.70` for the 7-point route of
  the 2026-11-29 tutorial, which fills the frame; measure again for another route); the unknown-leg photos are page 5,
  `x 0.04, y 0.05, width 0.92, height 0.27`. Other task types lay their pages out differently: measure.
- Known fault (fixed in the code in b3cef74a; the worker must run the fix): a hidden gate on a leg that IS drawn on the
  contestants' map appeared on that map as "Secret n". The 2026-11-29 route keeps its hidden gates on legs after unknown-leg points.
- 2.A5 flight order map: the contestants' line passes each unknown-leg point unmarked and goes on to the extension (the circle
  and red label "TP n" are the EXTENSION waypoints); a curved extension is drawn as the curve.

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

## 2.A3 Contract navigation (checked 2026-11-29, making the 2.A3 tutorial)

- Route: choose `getByRole('button', { name: /2\.A3 Contract navigation/ })`. The guide has two required steps: exactly
  three route waypoints (the editor names them SP, MP, FP by order; the step ends by itself after the third click) and
  the free catalogue turn points, placed with the "Catalogue" toolbar tool (it stays on; "Done, next step" in the banner
  ends it). Catalogue points are named TP 1.. in click order. No hidden gates, no extension waypoints.
- A route of SP (60.795, 11.14), MP (60.835, 11.285), FP (60.795, 11.43) and five catalogue points between 60.765 and
  60.872 N, 11.19 and 11.36 E fits one screen at `map.view(60.8225, 11.2811, 12)` and saves cleanly. Task type option:
  `{ name: "2.A3 Contract navigation with time controls", exact: true }`.
- `tutorial_flights` makes the pilots' declarations for 2.A3 at random (which catalogue points, before or after MP, and
  T): never name a point in the narration. The pilots now get errors (late or early at MP and FP, a declared point not flown): the best has 1000 and the others follow (changed 2026-11-29, not yet seen in a recording).
- The pilot's declaration page for a contestant is `/declaration/<contestant id>`; the tutorial account is the pilot
  "Ace Demo" of the first contestant, so the page opens as it would for the pilot. Wait for
  `getByRole('heading', { name: 'Your period T' })`. Cards are `<section>`s: `page.locator('section').filter({ has:
  page.getByRole('heading', { name: 'Your turn points, in order' }) })`. "Add a point" opens the choice of points
  (click it again to close it without declaring); nothing is saved until "Save declaration". The page is a phone page
  in a desktop window: a narrow column in the middle.
- Flight order PDF (4 pages): 1 briefing and rules, 2 start and finish photos, 3 table of declared points with gate
  times (`pdfRegion(3, { x 0.04, y 0.03, width 0.66, height 0.17 })`), 4 map of the declared route (route within
  y 0.30 to 0.66: `zoomPdf(4, { y: 0.295, height: 0.37, x: 0.035, width: 0.93 })`). The flight order of the first
  contestant must be generated first (`flightOrder(...)`) and the task page is a 2-contestant list
  only after a reload.
- Live map: with nobody selected only SP, MP and FP are drawn (short bars, no lines). Selecting the pilot (the ranking
  rows are `getByRole('list', { name: 'Ranking' }).getByRole('button', { name: /Ace Demo/ })`; `getByText('Ace
  Demo')` also matches hidden header text) draws the declared route with the planned times and opens the score log.
  The flight 06:20 to 06:34 takes about 45 s at `&speed=20`.
- Known faults seen: the flight order's rules text on page 1 shows raw LaTeX ("50\%", "90$^{\circ}$").
  After "Create navigation task" the page is blank for a moment: hide it (`startHidden()` right after the click).

## tutorial_flights on a route with a curved leg (checked 2026-11-29)

`tutorial_flights` with the default recipe fails on a route with a curved leg ("Deviations do not fit: ... followed by Curve
7.1"): its random errors are put on the curve's points too. `--recipe clean` works (both pilots score 1000). Pass it in the
script's `backend(...)` arguments for such routes.

## How long things take (2026-11-29, this development machine)

| Step | Time |
|---|---|
| `npm run check` of a full task-type tutorial | about 50 s |
| `tutorial_flights`, two pilots | 12 to 17 s |
| A real flight order | 15 to 20 s |
| Recording a 4-minute tutorial | 3 to 4 min (6.5 min for 2.A3 with a 45 s flight and a flight order) |
| Draft render of it | about 2.5 min |
| Draft render of an 18 s ad, per shape | about 16 s |
