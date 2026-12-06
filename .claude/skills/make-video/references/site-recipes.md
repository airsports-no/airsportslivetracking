# Site recipes

Locators, waits and page behaviours that worked when a video was made. The website changes: each entry has the date it
was checked. Verify an entry against the current code or with `npm run check` before relying on it, correct it when it
is wrong, and add what you learn.

Recording size in these notes is 1920x1080 unless stated.

## The contest page and its windows (checked 2026-12-06, making contest-admin)

- **Facts** (code: `react_vite/src/features/mission-dashboard/ContestDashboard.tsx`, `components/ContestSetupChecklist.tsx`, `TaskCard.tsx`, `AnnouncementPanel.tsx`, `contest-management/components/ContestSettingsForm.tsx`, `ContestPermissionsPanel.tsx`, `src/display/services/contest_visibility.py`, `contest_permissions.py`, `access_resolver.py`, `capacity_enforcement.py`, `models/contest.py` `make_public`/`make_private`, `scoring_table_models.py` `ContestSummary.update_sum`): visibility has two states only, public and private (no "unlisted" any more), for the contest and for each task. A public contest with public tasks is open to anybody, logged in or not, and listed; a private contest, and a private task of any contest, only to the audience: people with a view grant (Permissions "view & take part") and members of squadrons the contest is shared with; the audience may take part (register, book) but never manage. A public task makes its contest public; a private contest makes all its tasks private. Permission levels: view & take part (`view_contest`), manage (`change_contest` and `add_contest`: contest, tasks, teams, scheduler, flyer), manage & delete (also `delete_contest`, and giving or taking that level); only organisers (`add_contest`) can be given manage or manage & delete; you cannot remove or lower yourself. The overall result is `ContestSummary`: with "Automatically sum scores across tasks" ticked it is the sum of `task.points * task.weight` (the weight is the "(w 1)" in the results table header), or, with "Standings points per task placing", the points of each team's place in each task from the table (25, 20, 16, ...; ties share a place), highest total wins. Changing the method recomputes the totals. The set-up list has five steps (create, route and task, teams, start times, who can see it) and a sixth that appears when a task has self-management on. Access & limits shows the tier badge (Free Training Tier, club pass, token) with its source, and "Competing pilots used / limit": only started pilots count, the organiser's own team and test flights do not, removed pilots stay counted; the token panel appears only when there is no more room; on the local site the limit is unlimited. Hangar Flyer (task card, only with self-management): one-page PDF with the QR code that opens `/schedule-flight?contestId=&navigationTaskId=` through the app link. Message the pilots: push to the crews of the contest or one task plus a notice in the app for 24 hours; the answer says how many people the push reached (0 here: demonstration pilots have no phones).
- **Findings seen (not fixed)**: (1) the Access & limits panel's "Navigation tasks" row prints " / Unlimited" with no number: the API no longer has `tasks_used`/`task_limit` (`out/findings/access-panel-tasks-row-empty-2026-12-06.png`); the script hides the row with CSS (`div.opacity-70.mt-2, div.opacity-70.mt-2 + div.font-semibold`, again after each full page load). (2) After "Save settings" with a changed overall result the contest page's leaderboard keeps the old totals until the page is loaded again (`out/findings/contest-leaderboard-stale-after-settings-2026-12-06.png`); the results table is fresh. The script goes back to the contest with a hidden `goto`. (3) The Hangar Flyer's QR code does not draw in the tool's pdf.js (blank space above "Scan to Register"; the PDF has the image, CCITT G4 with BlackIs1 and DeviceGray: probably pdf.js, not confirmed in a real viewer; `out/findings/hangar-flyer-qr-code-blank-in-pdfjs-2026-12-06.png`): the video zooms to the steps only.
- **Locators**: contest page `getByRole("button", { name: "Contest settings" }).first()` (the set-up list has a second one); `Permissions (n)` button `getByRole("button", { name: /^Permissions/ })`; modals are in `#app-portal-root`, closed with `getByRole("button", { name: "✕" })`. Settings modal: the public/private buttons `getByRole("button", { name: /^public/ })` / `/^private/` save at once and CLOSE the modal (wait for the heading "Contest settings" to be hidden), fields "Contest name", "Timezone" (react-select), "Overall result" is a native `select` (`selectOption("standings_points")`; the points field then shows). Permissions modal: the person picker is `.my-react-select__control` (click the control, the placeholder is covered), `keyboard.insertText("helper@demo.invalid")` finds exactly that account (a full e-mail address is searched at once), then click the option "Nimbus Tailwind"; the level select is `select:has(option[value='view']):not(:has(option[value='nothing']))` (`selectOption("change")` is "manage"); Add; the row appears as "Nimbus Tailwind" with a masked address. The helper is made hidden with `backend("tutorial_account", ["--email", "helper@demo.invalid", "--first-name", "Nimbus", "--last-name", "Tailwind"])` (idempotent).
- **Add navigation task** from the contest page: three steps (type, route, details). The route box lists every route of the account: `focus()` it and `keyboard.insertText(<name>)` instead of clicking, so that only the match is listed; choosing the route goes straight to the details (no Next). A route made by the script (five clicks, the zigzag of own-test-task) creates with no corridor warning (the seeded "Starmoen" routes ask "Continue"). Tick `getByLabel(/Allow self-management/)`; the Hangar Flyer and the private-task warning then show on the card (`taskCard.getByRole("alert")`).
- **Duplicate**: task page, `getByText("Manage", { exact: true })`, `getByText("Duplicate…")`, then the dialog (heading "Duplicate task"; `getByLabel("Name")` is ambiguous on the task page, so scope to `div` with that heading): name, `select` Route (needs a choice, value from `option` text), Duplicate goes to the new task's page.
- **Several tasks with the same teams**: Quick Add's Team select lists the contest's teams, option `i` is team `i` (a team can be added twice, so choose by index); `tutorial_flights --task B --contestant <id> --recipe typical --seed <id>` flies each. The results table (`View Full Results`, "Σ" column) then sums the tasks; with standings points each cell reads "45 · 2nd · 20 p" and the page says "Overall result by standings points: ...".
- **Hangar Flyer PDF**: `showPdf(await link.getAttribute("href"), { width: "page" })` hidden, then `zoomPdf(1, { y: 0.44, height: 0.26, x: 0.04, width: 0.92 })` for the steps.
- **Times**: before 08:00 use `DAY = -1` for tasks and entries so the generated flights are over. A full recording of this video takes 8 min, the whole make about 25 min. `make --from` fails when ids differ between runs (here the route id in the duplicate dialog): record the whole video.

## Re-recording zones, sign-up and sign-up-declaration after the product changes (checked 2026-12-05 evening)

- **Another recording at the same time**: before every `make`/`record`/render/emulator run look at `pgrep -af "tsx src/runner|remotion render|record-app"` WITHOUT the bash wrappers (`grep -v "bash -c"`): a waiting shell of another agent matches too. A recording under a running render nearly reaches the renderer's 10,000-file limit (zones: 9957 frames).
- **Flight order text (verified on a fresh one)**: page 1 now says "A penalty zone has no maximum penalty." (or a real maximum), "90°" and one "Task family" line only. The rules box lies at y .41 to .71 of page 1 and its zone sentences at y .59 to .69: `zoomPdf(1, { y: 0.54, height: 0.3, x: 0.04, width: 0.92 })` keeps them above the caption. There is no `pdftotext` here: `npm run pdf-pages -- <file.pdf>` and look at the image.
- **Info zone on the live map**: `path[stroke="#3b82f6"][stroke-dasharray]` (blue dashed outline, light blue fill, tooltip with its name); `stroke="lightblue"` is gone. `page.mouse.wheel(0, -240)` over it zooms only half a level in a recording: `-720` brings the zone to about a third of the window.
- **Dashboard map**: the dashboard has a `Hide map` button (`getByRole("button", { name: "Hide map" })`, the choice is remembered per browser in `localStorage`, so one click in the hidden start is enough for later loads of the dashboard in the same run). It leaves the heading "Contest Map" and a "Show map" button: used in sign-up and sign-up-declaration instead of the marker CSS (no real contest can be on the map, whatever its markers are).
- **E-mail note on the local site**: a ready flight order shows "The e-mail with the flight order could not be sent. Download it here." (no e-mail backend in development; `settings.py` has no environment switch for the e-mail backend, so it cannot be changed without restarting the containers: not done). It is the paragraph `[data-testid="flight-order-ready"] > p.opacity-80`: `page.addStyleTag({ content: '[data-testid="flight-order-ready"] > p.opacity-80 { display: none !important; }' })` after each page load that can show it (My flights, the declaration page; the tag lives as long as the document). In a phone clip the note is inside the web view's declaration page: `app/cut-clip.mjs` takes `bands: [{ y: 0.688, h: 0.05, color: "0xffffff" }]` per segment (a white strip over the two lines; the gap shows). The native Home card has no note.
- **Names**: the club task is "Saturday evening navigation" / "Saturday evening contract navigation" after 17:00 (afternoon before it, morning before 12:00); the dashboard card has no type label line any more, the app's cards say "Precision navigation" and "2.A3 Contract navigation with time controls". A website recording and the phone clip must be made in the same part of the day or their names differ.
- **Booking page**: its frame (title "Book start time" and grey placeholders) shows at once, the form fills in about a second later; in the APP's web view the screen is white for 5 to 6 s after "Register a flight" before the placeholder (cut out). The task window is enforced: a start time outside it is refused with a message naming the hours (not shown).
- **Declaration**: after "Do this later" -> map -> My flights the card says "Declaration saved, not finished" with the button "Edit declaration" (the reset of the saved declaration is gone). After a second save the panel shows "being made" and then the NEW link by itself within about 25 s: wait with `page.waitForFunction` for the link's href to change (hidden), no reload.
- **App recorder `declare-today`** (app/record-app.mjs, retuned 2026-12-05): the list of points of an open lane stays open and the chooser lists all five points: lane 2 first at the top of the page (Add a point (260, 2013), TP 3 (570, 2150), TP 4 (570, 2213)), then lane 1 (Add (260, 1599), TP 2 (385, 1735), TP 1 (200, 1798)); then two swipes to the foot of the page; the fields are placed from the indigo "Save declaration" button (`findIndigoButton()`, rgb 66,42,213: minutes 225 px above its centre; a swipe's fling differs from run to run, so nothing below a swipe is aimed at by fixed position); the keyboard scrolls the page, so the seconds field is reached with `KEYCODE_TAB`; `back()` only when `keyboardShown()` (otherwise it leaves the page). A first start after `up` may fail with "Hello, " not shown: run the clip again. Booking in the app ends on the declaration page with "Do this later" under the form (so the foot of the page lies lower than for "Edit declaration" from Home).

## Re-recording after the task-name changes (checked 2026-12-05, route-editor-basics and one-route-four-tasks)

- The local database keeps the old scorecard names until `docker exec tracker_daphne python manage.py createdefaultscores` has been run (idempotent); then "Air Sports Challenge 2025 (Annex 9)" and "Air Sports Challenge 2023" show. Check with the Scorecard query in the task before recording.
- Page times: route-editor-basics records in 4.5 min, one-route-four-tasks in 10 min (the flown tasks), a final render of either takes 8 min, the review 5 to 8 min.
- `scripts/zones.ts` ticked "Legacy Air Sports Race" by label: now `#task-type-...` ids (not re-recorded).
- Length: the end screen adds about 6 s to the file; `npm run steps` prints the video's length without it. A replay at `&speed=45` of a 15-minute flight is 20 s; a line over it plus `pause()` of 11 to 13 s is enough for 20 words.
- A tidy way to find the pause a replay needs is the lint `frozen-replay`: it names the line whose replay had already ended.

## Signing up as a pilot: Open for Registration, the booking page, My flights (checked 2026-12-05, making sign-up)

- **Facts** (code: `react_vite/src/features/open-today/OpenTodayPage.tsx`, `mission-dashboard/components/ScheduleFlightForm.tsx`, `ScheduleFlightPage.tsx`, `TaskCard.tsx`, `UpcomingFlightCard.tsx`, `display/services/open_registration.py`, `self_registration.py`, `NavigationTaskViewSet.contestant_self_registration` and `delete_self_managed_contestant`, `permissions.py`): a pilot can book only when the task has "Allow self-management" AND the task and contest are public (or the pilot is in the audience of a private contest: `visible_navigation_tasks_q`; a private task shows the organiser a warning on the task card). The list "Open for Registration Today" (dashboard tab, also the page `/open-today`, and the app's "Register today") shows such tasks whose window reaches into today and that are not over. The QR code of the organiser's Hangar Flyer opens `/schedule-flight?contestId=&navigationTaskId=`. That booking page does BOTH steps: its Team Registration part registers the team (done automatically when none is registered; it is filled from the registered team otherwise and an edited team is updated in place), then Flight Details books. The contest page's "Register my team" / "Edit team" / "Withdraw" (withdraw is refused while a future flight exists) and the task card's "Book start time" (a dialog with the same form) are the other road. The form asks: co-pilot (optional), aircraft, airspeed, club, "How will you fly this?" (required on the website, chosen by the app; "In a real aircraft" is value `real`), starting point time (default one hour from now, contest time zone), wind speed 0-40 and direction 0-360 (speed must stay below the airspeed), Adaptive Start (start time = nearest whole minute crossed within one hour before/after the time given). NO check of the task's window, no minimum spacing between pilots (only overlap warnings on a shared tracker). After the booking the website goes to the task's live map (no declaration), the app returns to Home. The flight order is made by the Celery worker (about 10 s; "being made" then "ready" with "Download flight order", a link to `/display/maplink/<uuid>/`; the e-mail fails silently in development). A booking cannot be edited: "Cancel flight" (a `window.confirm`, which the tool accepts) removes it (a flight already started is ended instead), then book again.
- **A pilot's view, not the organiser's**: `tutorial_app_flights --owner <account> --open-club-flight --as-pilot` makes the club contest public and takes the account's organiser rights away, so the contest page has no settings, set-up list, permissions or "Message the pilots" (without the flag the account owns a private contest and sees all of that). A run without the flag puts it back. The recorder: `record-app.mjs clip fly-today` is as a pilot by default (`--organiser` for the old view).
- **A script as that pilot** (`scripts/sign-up.ts`): hidden start: `backend("tutorial_app_flights", [... "--as-pilot", "--json"])`; read the account's aircraft (`LN-TA<id>-C1`) from `/schedule-flight?contestId=&navigationTaskId=` (`label.form-control` "Aircraft Registration" text); on `/mission-dashboard/<contest>` click Withdraw (the dialog is accepted; the run's seeding has removed the bookings) so the form starts empty; `/?tab=openRegistration`, `getByRole("searchbox", { name: "Search contest or task name" }).fill("Starmoen Flying")` (NOT "Starmoen": other contests of the development database begin with it, real ones). The dashboard's world map above the tabs shows a marker for every public contest: since 2026-12-05 click `Hide map` in the hidden part instead (the old marker CSS still works). The page is too short to scroll the map out of the picture.
- **Booking page selectors**: aircraft and club `label.form-control` + `getByRole("combobox")` (fill by `focus()`, `keyboard.insertText`, Enter); airspeed `getByRole("spinbutton").first()`, wind speed `.nth(1)`, direction `.nth(2)`; how you fly `locator("select").selectOption("real")`; start time `input[type=datetime-local]`; Adaptive Start `getByRole("checkbox")`; submit `getByRole("button", { name: "Book start time" })` (in the contest page's dialog there are two such buttons: use `#app-portal-root`). Click, `waitForURL(/competition-map/)` and the map are hidden. The "My flights" link loads `/?tab=upcoming` (a dashboard with the map: hidden load, wait for "Cancel flight").
- **Pilot flight order** from "Download flight order": `getByRole("link", { name: "Download flight order" }).getAttribute("href")` goes to `showPdf` (the manager's `downloadflightorders` URL answers a pilot with HTML). A precision task with adaptive start, 4 pages: page 1 briefing box at `x .04, y .17, width .58, height .23`, the adaptive-start sentence at `x .03, y .395, width .94, height .05`, page 4 the map (`zoomPdf(4, { y: 0.12, height: 0.7, x: 0.04, width: 0.92 })`).
- **A line right after a hidden showPdf** must be tied (`narrate` with a `highlight(pdfRegion(...))` or `zoomPdf`): an aside there starts before the PDF has faded in (lint `before-page`), and when two hidden showPdf follow each other the video shows the second one under the first line.
- **The emulator**: on a cold start it can show "System UI isn't responding" over the app; `freshApp` now taps Wait. Cut of the app clip: `app/cuts/sign-up-app.json` (9 segments of one recording, offset 1.0 for the taps, the unfiltered list from 5.5 s to 10.8 s is never in the file, the search box segment masked below y 0.26).

## Signing up for a task with a declaration (checked 2026-12-05, making sign-up-declaration)

- **Facts** (code: `display/utilities/task_types.py` `declaration_required`/`declaration_optional`, `services/declaration_access.py`, `services/self_registration.py` `send_flight_order_after_declaration`, `viewsets_declarations.py` (`/api/v1/declarations/<contestant id>/`), `services/contestant_task_compiler.py` strategies, `calculators/gate_calculator.py` `_score_declared_point_flown`; React `features/pilot-declaration/`, `bookingFlow.ts`): required for 2.A1, 2.A2 (times at the visible turn points and FP), 2.A3 (the sequence before and after MP, and the period T), 2.A6 (times for the three compulsory points and the sequence); optional for 2.A4 (times that replace calculated ones) and 2.B2 (compulsory times, sequence, fuel endurance); none for 2.A5, 2.A7, 2.A8, 2.B3 and the legacy tasks. The booking (website booking page, the contest dialog, or the app's web view) goes on to `/declaration/<contestant id>?booking=1&contestId=&navigationTaskId=` when the task has a declaration (a phone-width page in a desktop window); "Do this later" (or "Done" when complete) ends the booking: the website goes to the task's live map, the app gets the `registered` signal and shows Home. Booking saves a first declaration (the sequence MP, FP), so the page opens with "Saved, but not finished yet" and, for 2.A3, "Give your period T". The page says "You can change this until HH:MM on D Month (Europe/Oslo time)": the cut-off is the take-off time (adaptive start: the earlier of take-off and tracker start); after it, or once the live calculator has started, the page is read-only and the organiser (contestant menu "Edit declaration") must change it. A self-booked flight's flight order is made (Celery, 10 to 20 s) only when the declaration is valid and again after every change; the old one is deleted. 2.A3 scoring: each declared point flown in order +1 to V, each not flown (or flown out of order) -1; points share Qp = 1000 x V / Vmax (always against the best pilot); SP, MP, FP are time gates worth 180 each, 1 point per second of error; MP is flown T after SP, FP 2T after SP.
- **Seeding**: `tutorial_app_flights --owner <account> --open-club-flight --as-pilot --task-type contract_navigation` (route of the 2.A3 tutorial: SP, MP, FP and catalogue points TP 1 to TP 5, public, self-management on, the account's team already registered). The booking page is then prefilled (aircraft, airspeed 90, club); only how-you-fly (`select` = real) needs choosing; Book start time goes to the declaration page: `waitForURL(/declaration/)`, heading "Your period T".
- **Declaration page locators**: banner `getByTestId("declaration-unfinished")`, cut-off `getByTestId("declaration-cutoff")`, lanes `page.locator("section").filter({ has: getByRole("heading", { name: "Your turn points, in order" }) })`; "Add a point" is a toggle per lane (`.first()` lane 1, `.last()` lane 2; a lane stays open while points are added, so click the button once per lane); the offered points `getByRole("group", { name: /^Points to add/ }).getByRole("button", { name: "TP 2", exact: true })`; "Take TP 4 out", "Move TP 4 up" buttons; period fields `section(Your period T).getByLabel("Minutes")` and "Seconds"; `getByRole("button", { name: /Save declaration/ })`; status `getByTestId("flight-order-being-made")`-text "Your flight order is being made", then `getByTestId("flight-order-ready")` with the link "Download flight order" (a pilot's `/display/maplink/<uuid>/`; the manager's download address answers a pilot with HTML). My flights card: `getByTestId("declaration-label")` and a link named "Make declaration" / "Edit declaration" (match `/declaration$/`).
- **Findings seen (not fixed)**: (1) [FIXED 2026-12-05: the new link shows by itself] after a SECOND save the page keeps showing the old flight order as "ready" with its link, which now answers 404, until the page is reloaded (`out/findings/declaration-stale-flight-order.png`); the script reloads in a hidden part until the link changes. (2) [FIXED 2026-12-05: the card now says "Declaration saved, not finished"] Opening the task's live map after booking (before declaring) resets the saved partial declaration: the declaration page said "Saved, but not finished", My flights then says "Declaration needed" / "Make declaration" (probable cause, not confirmed: `ContestantNestedTeamSerialiserWithContestantTrack.get_compiled_effective_route_payload` recompiles the stored payload on a GET; the reset happens within 5 s of the map loading).
- **Live map for a 2.A3 entry that has not flown**: with nobody selected SP, MP, FP and the free points as amber rings named TP 1.. (`camera("wide")` shows all five); selecting the account's row (`getByRole("list", { name: "Ranking" }).getByRole("button", { name: /Ace Demo/ })`) draws the declared route with the planned time at SP, MP, FP and the points, and lists them in the log. A fictional club pilot who has not declared is drawn with the straight SP-MP-FP route.
- **Flight order of the declared 2.A3**: 4 pages: page 3 table "Turning points and time gates" (`pdfRegion(3, { x 0.04, y 0.03, width 0.66, height 0.17 })`), page 4 map (`zoomPdf(4, { y: 0.28, height: 0.4, x: 0.05, width: 0.9 })`).
- **The app** (`record-app.mjs clip declare`, file `app-declare.mp4`, cut in `app/cuts/sign-up-declaration-app.json`): the declaration page is the same web page in the app's web view; Home then shows "Declaration saved, not finished" or "Declaration complete" with "You can change it until ..." and "Edit declaration" (native). Taps by position at 1080x2400 are in the scenario; a keyboard (numeric) opens on the T fields (`adb shell input text 9`, then Back). The Save button moves about 70 px when the keyboard closes. A swipe that starts at y 700 can pull the notification shade (start at 800 or lower, x 1055).

## Zones: drawing them, flying through them, seeing them (checked 2026-12-05, making zones)

- **Facts** (code: `react_vite/src/features/route-editor/components/EditPolygonView.tsx`, `MapCanvas.tsx`, `EditableRoute.amend_route_with_additional_features`, `calculators/prohibited_zone_calculator.py`, `penalty_zone_calculator.py`, `Scorecard.calculate_penalty_zone_score`): the Zone tool draws a polygon (click corners, click the first again, at least 3 corners); it is called "Zone n" and is *prohibited* until changed. Edit Zone (click the zone): Name, Type = prohibited (red), penalty (orange), info (blue), duration_landing_area (green, the 2.B3 landing area), corner handles, a faint dot on an edge adds a corner, drag the zone to move it, Delete Zone. The label is always centred (the model's `tooltip_position` is never set by the editor). The route's zones become `Prohibited` rows of the task's route; every pipeline (precision, ANR style, circle, hunts, poker) runs both zone calculators, the landing task does not. Zones are flat: altitude is never looked at. Info zones have no calculator: they are drawn on the live map and the flight order only. Prohibited: `prohibited_zone_penalty` once per entrance that lasts longer than `prohibited_zone_grace_time` (leaving and entering again counts again), capped by `prohibited_zone_maximum` (0 = no cap). Penalty: `penalty_zone_penalty_per_second` for each second after `penalty_zone_grace_time`, written when the aircraft leaves the zone, capped by `penalty_zone_maximum` (0 or below: no cap). Defaults: FAI Precision 2020 prohibited 0 (grace 3), penalty 3/s after 3 s max 100; FAI ANR 2022 prohibited 200 (grace 3), penalty 3/s after 5 s no cap; Air Sports Race 2025 and Air Sports Challenge 2025 prohibited 100 (grace 5), penalty 1/s after 5 s no cap.
- **Editor locators**: toolbar `getByRole("button", { name: "Zone", exact: true })`; the new zone is not selected: `map.click` on its centre selects it (sidebar "Edit Zone"). Name: `page.locator("label", { hasText: "Name" }).locator("xpath=following-sibling::input")`, type: same with "Type" and `following-sibling::select` (`selectOption("penalty")`, values prohibited, penalty, info, duration_landing_area), `button[title="Close"]`, `getByRole("button", { name: "Delete Zone" })`. The sidebar's list: `page.locator("h3", { hasText: "Zones" }).locator("xpath=following-sibling::ul")` (below the fold: `scrollIntoViewIfNeeded()`), one `li` per zone with a type badge, shown only while no zone is selected. Draw at zoom 14 (4.7 m/px at 60.8 N) so a 1 km zone is 200 px; a drag of a corner or of the whole zone is `map.drag` with pixel offsets from the lat/lng (see `dragPoint` in `scripts/zones.ts`).
- **A flight through a zone**: `tutorial_flights --recipe paths --paths "WP 2:700;WP 3:-700;WP 4:-900"` (added 2026-12-05): the first pilot perfect, pilot n flies the (n-1)th path, offsets `<gate>:<metres>` joined by `,` inside a path, positive = right of the gate. The generator moves the gate AND the point flown straight on past a sharp turn by that many metres perpendicular to the INCOMING leg, then flies straight lines to the next points. So `WP 2:700` at a right turn cuts the corner (the track runs from a point on leg 1 to a point 700 m beside WP 2, then follows leg 2 a little to the right), `WP 3:-700` at the left turn flies a chord from WP 2 to a point 700 m inside WP 3 (a long straight line across the inside of the turn), `WP 4:-900` runs outside the turn and then beside the last leg, 150 to 400 m to its left. Check a design by pulling the track of each pilot (`ContestantReceivedPosition`) and testing it against the polygon before drawing anything (the scratch plot is easy in the container: matplotlib is installed there). Cutting corners makes the pilot early at the gate: 12 to 15 s early is 20 to 26 timing points in the race, shown in the log next to the zone entry. Flights are placed on the day before when the task day is not over yet (recording at night).
- **The live map for one pilot**: `/competition-map/<c>/<t>?mode=playback&speed=10&contestant=<id>` opens paused with that pilot's log in the side panel. Clicking a log line ("Entered prohibited zone Inner corner", "In penalty zone Narrows, 35 s": `getByText(/penalty zone Narrows/i).last()`) moves the replay clock to it, flies the map to the place and opens a popup; then `page.mouse.move(1136, 500)` + `page.mouse.wheel(0, -120)` zooms about one level on the zone (-240 is too much: the track is blurred and the zone fills the screen), and `getByRole("button", { name: "Play", exact: true })` plays on. `&time=<ISO UTC>` starts the clock elsewhere (use the first log entry's time plus 30 s from `/api/v1/contests/<c>/navigationtasks/<t>/contestants/<id>/score_data/`, `score_log_entries[].time`). Zones are drawn in the editor's colours with their names; an info zone is now `path[stroke="#3b82f6"][stroke-dasharray]` (see 2026-12-05 above; `stroke="lightblue"` is gone). A zone penalty is listed under the last gate passed (the start gate before WP 2) and counts under "Other penalties"; an entering penalty zone also writes a 0-point information entry.
- **Flight order**: page 1 has the rules text (a zone sentence: "Entering a prohibited zone currently gives a one-off penalty of 100 points; a penalty zone gives 1 point(s) per second beyond the first 5 s grace. [until 2026-12-05: Each penalty zone is capped at 0 points.]": that "capped at 0" was how a cap of 0 = none was printed; since 2026-12-05 it says "A penalty zone has no maximum penalty."), page 4 the map with every zone by name in its colour (small: `zoomPdf(4, { y: 0.33, height: 0.29, x: 0.15, width: 0.75 })` for this 15 NM route; rules box `zoomPdf(1, { y: 0.42, height: 0.34, x: 0.03, width: 0.65 })`).

## One route, four tasks: task dialog, corridors, reloading a route (checked 2026-12-04, making one-route-four-tasks)

- **The route's tile** (new layout 2026-12-05) shows one chip per ticked "made for" type (Settings of the editor: "Precision navigation", "ANR corridor", "Air Sports Race", "Air Sports Challenge", under the heading "Standard"; tick by id: `#task-type-legacy_precision`, `legacy_anr_corridor`, `legacy_airsports`, `legacy_airsport_challenge`, the ids still say legacy) and a muted "Also suits Poker Run" line. With the mouse over the tile it shows an overlay of the route that covers the chips: `page.mouse.move(1750, 950)` in the hidden part that fills the search.
- **"Add a navigation task" dialog** (route list, "Create task"): steps Task type, Contest, [Parameters], Details. The type box is `getByRole("combobox", { name: "Task type Choose a task type" })` (only while it is the dialog's current step: after a choice the dialog moves on, so the box is gone) with options "Precision", "ANR Corridor", "Air Sports Race", "Air Sports Challenge". Since 2026-12-05 the route list's task filter (a native `select`) has options with the same names, so `getByRole("option", { name, exact: true })` is ambiguous: use `page.locator(".my-react-select__option").getByText(name, { exact: true })`. The open list still has the group heading "LEGACY" (finding: `TaskTemplateStep.tsx` shows `group.group`, not the API's `group_label` "Standard"; `out/findings/task-dialog-legacy-heading-2026-12-05.png`); the contest box `getByRole("combobox", { name: /Contest/ })`. Parameters (stacked: "Rounded corners" above "Corridor width (NM)" since 2026-12-05) exist only for ANR (`getByLabel("Corridor width (NM)")` and `getByLabel("Rounded corners")`, "Next" stays disabled until a width is typed) and for the race and the challenge (rounded corners only); ticking "Rounded corners" shows a yellow warning about sharp turns. Details: `getByRole("textbox", { name: "Name" })`, "Start time", "Finish time", the scorecard shows as text: "FAI Precision 2020", "FAI ANR 2022", "Air Sports Race 2025 (Annex 9)", "Air Sports Challenge 2025 (Annex 9)" (the last two show their new names only after `manage.py createdefaultscores` has run on the local database; checked and run 2026-12-05); "Create navigation task" is disabled with a spinner until the scorecards have loaded (a click waits for it by itself) goes to `/mission-dashboard/<c>/task/<t>`. The dialog also has a "New contest" tab.
- **Live map of a task** (`/competition-map/<c>/<t>`, replay `?mode=playback&autoplay=true&speed=45`; a 15 minute flight is 20 s): precision draws one blue line per gate as wide as the gate (the start's dashed extension too); ANR draws the corridor outline (one width) and red start and finish lines; the race and challenge draw the corridor outline and a line across it at every gate. A task with no contestants shows "No contestants have been added to this task yet" and the route in Live mode (the clock on screen is the wall clock). The ranking is `getByRole("list", { name: "Ranking" })`; a finished replay keeps the final scores.
- **The facts of the corridor** (code: `EditableRoute._create_waypoint_list`, `create_anr_corridor_route_from_waypoint_list`, `corridor_renderer.generate_corridor_polygon`): ANR gives every point the one corridor width, makes all points untimed ANR turning points (start and finish stay timed); the race and challenge use each point's own width and keep the timed gates (a hidden gate stays a timed hidden gate). Between two gates the edge is a straight line from one gate's edge to the next (the width changes linearly); at a turn the edge is a miter (the gate line is longer than the width by 1/cos(turn/2)), the outside corner an arc when "rounded corners" is ticked. All four use take-off and landing gates and zones. Race 2025 and Challenge 2025 scorecards have identical values (checked: `config` equal).
- **Editor settings "Show Corridor"** (`getByLabel("Show Corridor")`, in Settings) draws the corridor of the gate widths as a faint shaded band; it redraws while a width is typed.
- **A changed route and a task**: the task keeps the route it was made with. Task page > Manage: "Edit route" (link) and "Reload route" (button, `window.confirm` is accepted by the tool; a toast "Route reloaded: n waypoints, x NM." shows for 8 s). Reload is refused when the task has contestants (since 2026-12-05 with a message on the page, "This task has contestants, so its route cannot be reloaded. ...", no longer a native alert; not shown in one-route-four-tasks for length); so reload before adding flights. Saving the editor leaves the URL as it is: wait about 1.5 s.
- **`tutorial_flights --recipe wide --wide-gate "WP 3" --wide-metres 600`** (added 2026-12-04): the first pilot perfect, the others fly that far to the side of the gate. On the 15 NM route of the video: 600 m at WP 3 is outside an ANR corridor of 0.5 NM (66 points, 27 s outside) and inside a gate of 1.4 NM (no corridor penalty); 500 m at a gate 0.3 NM wide leaves the corridor and misses the gate (200 + 18).

## The route editor, general tour (checked 2026-12-04, making route-editor-basics)

- **Route list** (`/routeeditor/`): tiles of the account's editable routes, among them those other videos made: fill `getByRole("searchbox", { name: "Search routes by name" })` in the hidden start ("Starmoen" lists only the three seeded routes). "Create new route" is a link (`getByText`), "Import route" a link, tile buttons "Edit route" (link) and "Create task". A saved route's tile has `data-testid="tags-Made for"` (the "Made for" label and chips, only when a made-for type is set) and `tags-suits` ("Suits ..." or "Also suits ...", one truncated line); a tile also has `route-tile-thumbnail`. The camera zooms on the tile and the caption then covers its lower half: highlight `tags-suits` AFTER the line, followed by `pause(2500)` (2026-12-05).
- **Toolbar names**: Select, Task Wizard, Backbone (the guide calls it Route waypoint), Catalogue, Hidden gate, Photo, Zone, Landing, Take-off (all `exact: true`), Undo, Redo (`getByRole("button", { name: "Undo" })`), "More actions" then `getByRole("menuitem", { name: "Gate widths" })`. No place search exists in the editor; the map has the "Map selector" panel (`getByRole("button", { name: /^Map selector/ })`, radios by label: OpenStreetMap, Google Satellite, ...) and wheel zoom.
- **Guide**: the Precision step stays "Current step" after the last click; `[data-step="route_waypoint"]` button "Done, next step" ends it and `div[role="status"]` shows "All required steps are done." (the plain text matches twice, in a toast too). Closing the guide: `getByRole("button", { name: "Close the guide" })`; while a point is selected the sidebar shows "Edit Point" instead, and with nothing selected and no guide the route list with "Route Valid".
- **Edit Point**: type `select.select-bordered`, width `page.locator("label", { hasText: "Width (NM)" }).locator("xpath=following-sibling::input")` (the gate widths window has a field like it, so `input[type=number]` is ambiguous), "Delete Point", close `button[title="Close"]`. Make Curved / Make Straight are at the map's bottom left while a point is selected; the curve handle starts at the middle of the leg's chord.
- **Blue dot on a leg**: drag from the leg's middle; it is only there after the previous change has been drawn again, so in `check` (no pauses) a `waitForTimeout(600)` after a drag is needed before pressing a dot; in a recording the settle waits do it.
- **Gate widths window**: `page.locator("dialog")`; "Turning points only", `getByLabel("New width (NM)")`, `getByRole("button", { name: /^Apply to/ })`, close `dialog` button "Close". Default width 1.00 NM; the circle round a point is the width as diameter.
- **Settings** (gear, `getByRole("button", { name: "Settings", exact: true })`): "This route is made for" ticks (heading "Standard", labels "Precision navigation", "ANR corridor", "Air Sports Race", "Air Sports Challenge", "Poker run", "Landing"; the box's id is `#task-type-legacy_precision` etc.; `getByLabel("Precision navigation")` also matches "2.A2 Precision navigation"). Since 2026-12-05 choosing ANY task in the guide sets made-for itself, so the chosen task is already ticked: highlight `page.locator("#task-type-legacy_precision").locator("xpath=..")` and tick more only for further tasks (`.check()` is harmless on a ticked box).
- Take-off/Landing: two clicks each, "TO Gate 1"/"L Gate 2" under Auxiliary gates. Hidden gate on a leg: click a third of the way along; named "Secret n" on the map, "Hidden gate" in the Type menu. Reverse/Renumber are sidebar buttons; Reverse can be undone.
- A video of about 5.5 minutes records 10 minutes (steps wait for the page); a full run takes 14 minutes to a draft.

## Route editor (checked 2026-11-29, making the 2.A5 tutorial)

**Opening a new route.** `/routeeditor/create` opens with the task choice window ("What is this route for?") over the
map. Nothing behind it can be clicked until a task is chosen or it is closed.
- A task: `page.getByRole('button', { name: /2\.A5 Navigation with unknown legs/ })` (the button's name starts with the
  task's label).
- Choosing a task opens the guide panel with its first unmet step active.

**The guide panel.** Each step is a card with `data-step="<tool>"`: `route_waypoint`, `unknown_leg_point`,
`chained_unknown_leg_point`, `hidden_gate`, `photo`, and the other tools of `react_vite/src/features/route-editor/guideTools.ts`.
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

**2.A5: segments connected by unknown legs (checked 2026-11-29, after commit 73bbbe84; replaces the old "backbone, then extension
waypoints" procedure).**
- Guide steps: 1 "Draw the segments the contestants see (SP first, FP last)" (`route_waypoint`), 2 "Connect the segments with unknown
  legs" (`unknown_leg_point`), optional "Further unknown-leg points" (`chained_unknown_leg_point`), "Hidden gates", "Photos".
- Segments: click SP, the waypoints (tick "Add Curved Leg" before a curve's END), then the card's button "Start a new segment"
  (`page.locator('[data-step="route_waypoint"]').getByRole("button", { name: /new segment/i })`: disabled until the current segment
  has two points; while waiting its label is "Click the map where the new segment begins", pressing it again cancels), then click where
  the next one begins. There is NO leg between two segments (no line, no marker: the start of a segment looks like any waypoint). The
  last click is the FP. "Done, next step" on the card goes on to step 2 (the banner's button of the same name is the same).
- Connect: step 2 stays active for the next click ("the step stays active"). `map.click` ON a leg: a straight leg gives a point exactly
  there, a curve is cut there (shape kept), an existing waypoint becomes the point (a RED "line bends N deg" ring if the segment has a
  corner there), the last waypoint of the segment is allowed. The point shows orange with "UL Unknown leg n", the unknown leg is an
  orange dashed line to the next segment's first point, the rest of the segment keeps its blue line with grey "(extension)" waypoints.
  A click on a connected segment again moves the point. Notices (toasts, 6 s, they stack and are not de-duplicated; the toasts cover the
  top right of the toolbar): last segment ("The last segment ends at FP ..."), first point of a segment ("That is where the segment
  begins ...", and the click ALSO selects the point, so the sidebar turns into "Edit Point" and the guide is gone). A click on empty
  map gives NO notice (only clicks on a leg are handled).
- Clicks hit the leg, not its length label: the "n.n NM" chip sits at about the middle of a leg and swallows a click there, so click a
  third of the way along (`between(a, b, 0.35)`).
- Curve geometry for a click: the editor's control point is `((a.lat+b.lat)/2 + 0.2*(b.lng-a.lng), (a.lng+b.lng)/2 - 0.2*(b.lat-a.lat))`
  in DEGREES (not pixels), bezier in lat/lng; `curveAt(a, b, 0.5)` in `scripts/task2.a5.ts`. Midpoint of a 0.1 degree chord is about
  60 px off the chord at zoom 12.
- Further point: `[data-step="chained_unknown_leg_point"]` button "Add a further point", then click the dashed leg. It is placed exactly
  on the leg (both legs then have the same course): press Escape and drag it (`map.drag`, `at` its position) to give the second leg its own
  course. Labels are numbered through the route ("Unknown leg 2" is the further point), and can overlap the "(extension)" labels.
- Hidden gate: toolbar "Hidden gate" (`exact`), click a leg, Escape to stop. On a segment before the point and on an unknown leg it
  works (label "Secret n", a grey dot); on the part of a segment past the point the toast says "That part of the segment is past the
  unknown-leg point: the pilot does not fly it."
- Dragging a waypoint next to a point, or the point itself, removes a hidden gate on a leg that changed (orange toast with Undo). The
  point stays on the segment. One undo does NOT put the point back exactly (see the findings of 2026-11-29).
- The guide closes on a reload; "Task Wizard" reopens it but no step is active: press the step's button ("Connect segments") before
  clicking. A saved half-built route (segments not connected) reloads as the same segments; the sidebar says "Route Valid" while the
  guide's step 2 is unmet.
- Escape leaves the active tool (banner gone). Keyboard undo/redo: `Control+z`, `Control+Shift+z`.
- Creating a task from a route with a curved leg shows a "Add a navigation task" dialog with corridor "sharp turn" warnings (the curve
  is tested as short legs, so any curve gives them); press "Continue".
- The route of the 2026-11-29 tutorial fits `map.view(60.83, 11.36, 12)` exactly (three segments, a curved leg, two unknown legs in a
  row, a hidden gate on an unknown leg).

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
  the map is page 4 (`y 0.35, height 0.28, x 0.15, width 0.70` for the 8-point route of the 2026-11-29 tutorial, which fills the
  frame; measure again for another route); the unknown-leg photos are page 5, in a grid of two per row (three photos fill
  `x 0.04, y 0.05, width 0.92, height 0.53`). One photo per unknown-leg point, the further one too, each with its own course
  number; no decoy photos were seen. Other task types lay their pages out differently: measure.
- Known fault (fixed in the code in b3cef74a; the Celery worker must be restarted to run the fix, which had NOT happened on
  2026-11-29): a hidden gate on a leg that IS drawn on the contestants' map (a segment) may appear on that map as "Secret n". Keep the
  video's hidden gate on an unknown leg.
- 2.A5 flight order map (seen 2026-11-29): the segments are drawn as separate pieces exactly as the organiser drew them (a curve
  as the curve), with the TP circles and red "TP n" labels; nothing marks an unknown-leg point, nothing is drawn between segments,
  the further unknown-leg point is not there, and the hidden gate on an unknown leg is not there.

## Live map and replay (checked 2026-11-29)

- Path: `/competition-map/<contest>/<task>`; replay: add `?mode=playback&autoplay=true&speed=12`. Add
  `&contestant=<id>` for one flight.
- Wait for `.leaflet-container`, inside a hidden part.
- The replay starts a minute before the first start gate. A 5 km leg at 100 knots takes about 8 seconds at 12x.
- A running replay is not cut as dead time. A line spoken over it is `say(text, { wait: false, aside: true })` followed by
  `pause(ms)` for as long as the replay should run; the edit never freezes a replay for a tied line (it slows it, at most to half
  speed), and reports a blocking line over a moving page.
- Secret elements: `getByRole('button', { name: 'Map settings' })` (a div with the button role), then
  `getByRole('checkbox', { name: /^Secret gates/ })`. The menu stays open while it has focus: blur it with
  `await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())` before the next shot. The toggle
  is only offered when the task has "display secrets" on.
- The phone layout's map view has no leaderboard; the desktop layout shows it in the side panel.
- 2.A5 live map (seen 2026-11-29): with secrets shown the organiser sees the TRUE route: the unknown-leg points (label "Unknown leg
  n"), the unknown legs, the further point, the hidden gate ("Secret n") and the rest of a segment past its point only as a grey
  extension circle; with "Secret gates" unticked only the segments remain (a curve drawn whole), and the aircraft's track crosses the gaps.
  A flight of the 8-point route lasts about 75 s at `&speed=12` (not timed exactly). At about 22 s into the chapter (4:15 in the draft) the aircraft is at the first unknown-leg point.
- Labels on the map call hidden gates "Secret n"; the documentation says "hidden gate". Use the documentation's word in
  narration and expect the other on screen.

- **Live map shots for ads (checked 2026-11-29).** `?time=<ISO UTC>` sets the replay clock (the page shows local time, GMT+1); with
  `?contestant=<id>` the map follows that pilot, opens the score log (planned vs actual time, offset, points) and shows a popup
  "<gate> <name> <offset>" at each gate. The replay of "Starmoen Open" has all ten pilots in the air between 09:14 and 09:20 UTC,
  first take-off 09:00 UTC; scores there run 0 to 100 and reorder at the gates. Replay buttons: `getByRole("button", { name: "Play",
  exact: true })` / "Pause" / "Back to the start"; slider `getByRole("slider", { name: "Replay time" })` (value in epoch ms,
  React reads a native-setter + `input` event). The phone layout (540x960) has no side panel until its top-left toggle (click at
  about 30, 56) is pressed; then the ranking lists above the map. The demonstration field is exactly ten pilots (since 2026-11-29 the account's own flights are in a contest of their own,
  "Starmoen Club Day", and the first demonstration pilot is "Skipper Slipstream", not the account's name), so the ranking has ten
  rows and no "Not started yet" row. Contestants API: `/api/v1/contests/<c>/navigationtasks/<t>/contestants/`
  has `contestant_number`, `gate_times` (planned), `id`.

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

## Timing of a line and its action (changed 2026-11-30: narrate() ties them in the edit)

The tool, not the script, keeps a line and the action it talks about in step. Write the line with the steps it is about,
`narrate("Press {Connect segments}, then click {on the segment}.", async () => { ...steps... })`, and the edit places the
voice and the picture from the recording: each action is seen as its {marked phrase} is spoken (by default about a second into
the sentence), the picture never moves on to the next line's action before this line has ended, and a wait for a page that
never stands still is played faster, not left in. The README's "How narration and picture are kept in step" has the
mechanism; what to know when writing:

- **What a recorded step is.** Before every page action (a click, a fill) the recorder waits up to 4 s for the page to stand
  still, and a running replay never does: such a click is made about 5 s after the step before it, and each further action in
  the replay costs the same wait (opening a menu, then unticking a box in it are 6 s apart). That wait is recorded (`begin` and
  `t` of each step) and is exactly what the edit shortens or slows around, so it no longer needs a `delayMs` or a `pause()`.
- **Two actions in one sentence need room.** Two steps cannot be seen closer than about 2.3 s on a page that stands still
  (the camera's lead and the pause after a click are kept), and typing a name takes about a second more; on a running replay
  about 3 s. Phrases of a sentence closer than that cannot both be met: the edit places the sentence between the two and the
  lint (`npm run steps -- <name> --lint`, `tie-offset`) says which action is how far off. Split the sentence at the action
  ("Give the route {a name}." and "Then {save it}.") rather than hand-tuning.
- **A line that is not about an action is an aside**: `say(text, { aside: true })`. Over a running replay make it
  `{ wait: false, aside: true }` and follow it with `pause(ms)` as long as the replay should run: the replay keeps playing and
  the next line waits for this one, not the picture. A blocking line over a moving page is a frozen replay and is reported.
- **Heavy loads inside a step** (a PDF, the page after a button) still belong between `startHidden()`/`endHidden()`. A tied
  line, and an aside, right after the hidden part start only once the new page has faded in (0.6 s after the cut): no `delayMs`.
  A `say` right before `startHidden()` is no longer cut with it.
- **`showPdf` of the 20 MB flight order** draws for several seconds and leaves a blank pane: load each page hidden and say the
  line after `endHidden()`; put the `chapter()` after it too.
- **The page after "Continue" of the task dialog** (and after "Create navigation task" for a task without a warning) is blank
  for a moment: `startHidden()` straight after the click, then `waitForURL`.
- `pause()` does not wait for stillness. It is for letting a replay run or the viewer look, not for lining up a line.

## How long things take (2026-11-29, this development machine)

| Step | Time |
|---|---|
| `npm run check` of a full task-type tutorial | about 50 s |
| `tutorial_flights`, two pilots | 12 to 17 s |
| A real flight order | 15 to 20 s |
| Recording a 4-minute tutorial | 3 to 4 min (6.5 min for 2.A3 with a 45 s flight and a flight order) |
| Draft render of it | about 2.5 min |
| Draft render of an 18 s ad, per shape | about 16 s |

## What the listening review gets wrong (2026-11-29, five runs on two drafts; reworked 2026-11-30)

- It used to cut the video into 50 s pieces and report a sentence at a cut as "heard differently" with the end missing. Pieces
  are now cut in the silences between narration lines, and every not heard / heard differently finding is re-checked with a
  short clip centred on the line; only a finding that repeats is reported, marked "confirmed on re-check". A remaining one is
  worth listening to; one in a stretch where the reviewer gives a different answer each run is its hearing.
- Its words/picture findings still move from run to run on the same picture. They are marked "agrees with the edit's own
  numbers", "not supported by the edit" or "not checkable": for a tied line the edit knows how far each action is from its
  words (the report's "Tied lines" table), so trust those numbers, not the reviewer's seconds. A line about a feature shown
  elsewhere (photo management) or only by an overlay is reported "never shown" every time: the edit has the overlay at that time.
- What is left for the reviewer: pronunciation, accent, music over the voice, and a picture that contradicts the words.

## The app's booking flow against the local site (checked 2026-11-30, making fly-today)

- **Seed**: `manage.py tutorial_app_flights --owner tutorials@demo.invalid --open-club-flight` (a precision task of "Starmoen Flying Club",
  named for the day, window from local midnight to 21:00 or five hours ahead, the account's team in the contest with aeroplane
  `LN-TA<owner id>-C1` and the club; three fictional club pilots ahead; nothing booked for the account). The owner of a contest can book
  in it (`NavigationTaskParticipantPermissions` lets whoever may change the contest take part). Running it again removes every flight in
  the contest and moves the window to the clock.
- **The booking page in the app's web view works against the local site** with the debug seam's `webBase` and `cookies` (`record-app.mjs up`
  writes them): the form is prefilled from the account's team (aircraft, airspeed, club) and a start time one hour ahead; one press of
  "Book start time" books; the Home card then shows "Flight registered", the take-off time and "Your flight order is being made" and
  about ten seconds later "Your flight order is ready" with a download button (the Celery worker makes it).
- **The web content's buttons are not in the uiautomator tree** (only its headings and hints are): tap the button by position (the form's
  "Book start time" is at 805, 2225 on the 1080x2400 device when the form is scrolled to its end). A swipe that STARTS on an input field
  focuses it and raises the keyboard: swipe from the right margin (x 1055).
- **Venue distances**: the emulator's position is in California ("8143 km away"). The list reads Google's last known position, which only
  moves while something requests GPS: start tracking in the app, send `adb emu geo fix <lon> <lat>` four times, stop (`primeLocation` in
  `record-app.mjs`). This leaves "N recorded" on Home's Track history tile.
- **Mail in development**: the flight order's e-mail goes through SMTP with an empty host, so it fails after the order is made
  (`SMTPServerDisconnected` in the Celery log); nothing is sent, the order still shows "ready".
- **Flight order of a booked flight**: take the PDF from `EmailMapLink.orders` (`manage.py shell`, `docker cp`); page 1 is the
  welcome page with the contest and task names, page 4 the map.

## A first test task: contest form, Precision route, Quick Add (checked 2026-11-30, making own-test-task)

- **Contest form** is Django, at `/display/contest/create/` (the dashboard `/` and "My contests" show a world map of every public contest, real
  ones among them: keep that page off screen and `goto` the form hidden). Fields: `getByRole("textbox", { name: "Name" })`, `#id_start_time`,
  `#id_finish_time` (datetime-local, fill `${day(0)}T06:00`). The location is a read-only text field set by clicking a Leaflet map that opens at
  0,0 and showed no tiles here (openstreetmap over http), so a click stores 0.27,0 and the map does not move: do not show the map step.
- **Route list**: the "Create new route" control is not a button role: `page.getByText("Create new route")`. Top bar: `getByRole("link", { name: "Route editor", exact: true })`.
- **Precision route**: choose `getByRole("button", { name: /^Precision/ })`; the guide has one step, "Route waypoint" (SP, turn points, FP; points are labelled "Start", "WP 2".., "Finish"). Four legs of 3.8 NM with 80 degree
  turns around `map.view(60.8, 11.315, 12)` save as "Route Valid" with no warning: SP (60.765, 11.12), (60.813, 11.203), (60.7815, 11.315), (60.83, 11.398), FP (60.7985, 11.51).
- **Task dialog** type option `{ name: "Precision", exact: true }`; the scorecard defaults to "FAI Precision 2020".
- **Task page** of an empty task: "Quick Add" (button) opens "Quick add contestant" with Team (a registered team of the contest), "Time at starting point" (`getByLabel`) and "Adaptive start"; Create stays disabled until a time is set.
- **Precision flight order** (4 pages): page 1 briefing (box with departure and start point times at `x .04, y .17, width .58, height .23`) and rules text ("3 point(s) per second after 2 s grace, maximum 100"), page 4 the map (route within y .40 to .60: `zoomPdf(4, { y: 0.34, height: 0.32, x: 0.1, width: 0.8 })`).
- **File limit**: a 6-minute recording is about 1500 frames. A tutorial render sees only its own recording (fixed 2026-11-30), so other tutorials' recordings no longer count against the renderer's 10,000-file limit and nothing needs deleting.

## Registering yourself and flying that entry; clips in a tutorial (checked 2026-11-30, finishing own-test-task)

- **The solo pilot's path on the website**: contest page `/mission-dashboard/<contest>`: "Register my team" (aircraft, airspeed, club: required; "Withdraw" undoes it, so a script starts by withdrawing: hidden, `if (await getByRole("button", { name: "Withdraw" }).isVisible())`), then on the task page "Quick Add" (Team select, "Time at starting point", Create). Self-booking ("Book start time" on the task card) also needs "Allow self-management" on the task, so Quick Add is the shorter road for one person. The site accepts a start time in the past. The contestant's id: `GET /api/v1/contests/<c>/navigationtasks/<t>/contestants/` (the one whose `team.aeroplane.registration` is the script's).
- **Fields**: `page.locator("label.form-control").filter({ hasText: "Aircraft Registration" }).getByRole("combobox")` (also "Club"). Clicking them lists every aircraft and club of the development database, real ones: `highlight(field)`, `field.focus()`, `page.keyboard.insertText("Starmoen")` (the text goes in at once, so only matches are ever listed; typing key by key lists the real ones as it goes), then Enter. Quick Add's Team option: `page.locator("select option", { hasText: "(LN-DEMO)" }).getAttribute("value")` then `selectOption({ value })`; `account.displayName` can differ from the person's name on the site.
- **The flight**: `tutorial_flights --owner <email> --task <t> --contest <c> --contestant <id> --recipe typical --json` flies that existing contestant at its own times and refuses (changing nothing) when its tracking window is not over yet, so the form's start time is early today (06:30 for a 06:00 task). Run it hidden right before the replay, so the task page never shows "Waiting..." and "Finished" within one scene. Replay at `&speed=20&contestant=<id>`: 54 s for a 18 minute flight, the gate notices at 17, 27, 37 and 49 s.
- **A start page that must not be seen** (the contest form's blank map): `startHidden()` as the FIRST statement cuts from 0 (no crossfade), zoom the card with `style.zoom = "1.6"` (the map is then below the picture) and `waitForTimeout(800)` before `endHidden()` so the zoomed frame is captured.
- **showClip**: footage from `app/out/app/` was cut with `app/cut-clip.mjs app/cuts/own-test-task-app.json` (several recordings in one file; taps written by hand for the recordings made before taps were logged are in `app/cuts/taps/`, on the file's clock, offset 0). Lines go in `says: [{ at, text }]`; the lint's `clip-length`/`clip-overrun` say when a line is too long for its moment.

## Creating the tutorial's own contest; hiding page loads; a phone clip beside its line (checked 2026-11-30, own-test-task cleaned up)

- **A new contest, for real**: the form at `/display/contest/create/` now opens with the location filled in (the organiser's last contest) and the note "Starts at your last contest's location. Click the map to change it." The map is visible without any zoom trick (`page.locator(".leaflet-tile-loaded").first().waitFor()` in the hidden start). Name `getByRole("textbox", { name: "Name" })`, `#id_start_time`, `#id_finish_time`, submit `#submit-id-submit` (an `input`, not a button role). Submit goes to `/mission-dashboard/<id>`: take the id from the URL. A new contest page is empty (leaderboard, "No teams registered yet", "Set up your contest 1 of 5", whose "Route editor" link is `page.locator("#root").getByRole("link", { name: "Route editor", exact: true })`: the top bar has the same link, so a plain locator is ambiguous).
- **Contest names are unique** on the site: use a fictional name only the tutorial uses, and list it in `cleanUp: { contests: [...] }`: deleted by exact name, and only when `created_by` is the tutorial account (`tutorial_account` prints `userId`; the tool keeps it in `.auth/account.json`) and the account may change it; a contest of that name made by someone else stops the clean-up. The contest takes its tasks, teams and results with it (`DELETE /api/v1/contests/<id>/`). Pilots made by `tutorial_flights` for it are removed the next time that command runs.
- **A new contest needs nothing else**: the dialog's contest list shows it, the default scorecard "FAI Precision 2020" is set, "Register my team" and Quick Add work, and `tutorial_flights --owner --task --contest <name> --contestant <id>` finds any task of a contest the owner manages (it never needed the seeding). Seen once in `check` (fast replay, no narration gaps): "Choose a scorecard" under a scorecard that shows "FAI Precision 2020" when "Create navigation task" is pressed at once after the contest was chosen; not seen in recordings.
- **Hide the load of a page that is white for a moment** (a form post, "Create navigation task", a link to a list page): a click returns (and the tool records the step) a good second after the press, so a `startHidden()` AFTER the click still shows the white page. Do it the other way round: `narrate("Press {Submit}.", async () => { await highlight(button, { durationMs: 1800 }); })`, then `await startHidden(); await button.click(); await page.waitForURL(...)` / `waitFor` the next page, `await page.waitForTimeout(800)`, `await endHidden()`. The viewer sees the highlighted button and then the new page. Check with ffmpeg at 0.1 s steps: a frame whose inner area is nearly one white (mean above 225, standard deviation below 14) is a flash.
- **Before 08:00 the entry's 06:30 is in the future**: a script that creates its flight for "today 06:30" uses `const DAY = new Date().getHours() < 8 ? -1 : 0` and `day(DAY)` (the site accepts dates in the past), or `tutorial_flights` refuses.
- **A phone clip now fills the frame's height** (`phoneClipLayout` in `src/shared/clip.ts`): the phone on the right, about 900 px high, and the narration line being said set large on the left (the bottom captions are not drawn meanwhile). Give `says` lines moments of the clip; a line waits for the one before it, so a spoken line longer than its slot pushes the rest later and the lint says `clip-length`: leave about 1 s of slack per line, or cut the footage longer.
- **The app clip from ONE recording**: `node app/record-app.mjs clip own-flight` (about 80 s: pre-flight, play, Later, Timer, stop and confirm); the status bar clock stays the same through the file, so cuts of it never jump (cuts of several recordings did). Taps on the file land about 1.0 s after their logged time (`"offset": 1.0` in the cut spec). `app/cut-clip.mjs` now cuts several segments of one file.
