# Mobile app change log

What has been built for the new Air Sports Live Tracking mobile apps (Android and iOS), split into **Backend** (this repository:
API, push, admin, website) and **App** (the Kotlin Multiplatform app in `airsports-no/airsports-mobile`). The new apps replace the
legacy `airsports_android` and `airsports_ios` apps and keep their store ids.

**How this file is kept:** the first part describes the initial development (10-12 October 2026) as one finished whole, without
the intermediate steps. Every later change is added under its own date heading at the top of "Changes after the initial development",
newest first, with a Backend and an App part. Add the entry in the same work item as the change, in either repository, as one line
that says what a pilot, an organiser or an admin gets.

---

## Changes after the initial development

### 2026-12-28
#### Backend
- **2.B2 targets score from any direction (no app release needed; scores change, see below):** in a limited fuel turnpoint hunt a point (target or compulsory point) counts when the aircraft passes within half its gate width, at the moment it is nearest, instead of when it crosses a gate line laid by an assumed order of the points; without a declared sequence a target whose line lay along the pilot's track was never scored. Recalculated 2.B2 flights can gain such targets, and a point passed off its centre can be timed a few seconds differently.
- **Hunts on the live map (no app release needed; the apps show the website's live map):** the navigation task's `task_catalogue_targets` of a turnpoint hunt (2.A6, 2.B2) also lists its three compulsory points, with `kind` `known_time_gate`, so the map without a pilot selected shows them as well as the targets; a selected 2.B2 pilot's points off the declared sequence (all of them without one) are drawn as named points, not as a route with placeholder times. The hunt's flight order no longer has a second page holding only the time it was generated (now a row of the briefing table).
- **2.A3 declaration page reads a sequence without SP (no app release needed; the app embeds the page):** a declared sequence stored without SP (made through the API's `declared_before_mp`/`declared_after_mp` or for a test flight) is shown with its points before and after MP where the server scores them, instead of losing the points before MP and moving the others before it; saving it no longer changes the declaration. Scoring is unchanged.

### 2026-12-27
#### Backend
- **Turnpoint hunt and circle scores on the live map (no app release needed):** the score log the live map gets (websocket `score_log` and `score_data`, now format 8) also has every entry with points whatever its type (turnpoint hunt targets, time gates and the sequence bonus, 2.A3's declared points, 2.B3's duration, the 2.A7 circle's result), so a hunt pilot's replay ranking, follow bar and log are no longer 0 or empty and a circle pilot's no longer the full 250; in `gate_results` the hunt's sequence bonus and the deadline penalties are no longer the gate's points or offset, the gates table shows the bonus as its own row and total, and in a replay it shows only what had happened by the replay time. The navigation task payload has a new `relative_term_values` (what 2.A3's V and 2.A4's S are worth to the best pilot), with which the replay turns those measures into points of Q as the server does; the gates table shows them as measures, not penalties. Scoring is unchanged.
- **2.A7 circle on the live map (no app release needed; the app's embedded live map gets it):** selecting a pilot keeps the circle's rings and legs instead of SP, X and WP gate lines, and the score log's explanation follows the scorecard's Qmax policy (the circle's score is Q itself, not "scaled to the best flight in the task"); the penalties window's `gate_times` also sends `qmax_absolute_reference`.
- **AI flight summaries stay with the organisers while a task hides its secret gates (no app release needed):** `flight_summaries/<contestant id>/` and `flight_summaries/available/` answer as if no summary was written, unless asked with `?organiser_view=true` by someone who may change the contest; once the task displays secrets everybody reads them as before.
- **Task rules name the procedure turn penalty and keep hidden gates out (no app release needed):** the flight order's rules box and the task information (`task_information` on the navigation task, also behind the live map's task info) say what an incorrect procedure turn costs when the route has procedure turns, and the gate width range counts only the gates the pilot is told of: no secret or unknown-leg gate while the task hides secrets.
- **2.A1 hidden gates have no required time on the live map (no app release needed):** in `gate_results` a hidden gate of a task whose hidden gates are not timed (2.A1) has `time_check` false and no `offset_seconds`, and every gate whose time does not score has `planned` null (the schedule stays in the contestant's `gate_times`), so the debrief's gates table and the map labels show no required time for it and its missed-gate points count under "Gates" instead of "Gate timing"; the navigation task payload has a new `hidden_gates_timed` (false for 2.A1). Scoring is unchanged.
- **Poker cards are dated at the gate (no app release needed; additive):** the score log entry and map annotation of a dealt card carry the time the gate was crossed instead of when it was scored (an uploaded or recalculated flight now has its cards during the flight), and each card in `playing_cards` (websocket `playing_cards` message and a contestant's `score_data`) gains `time` (when it was dealt; null for older cards; migration `0223`); while a task hides its secret gates, a card dealt at a hidden gate keeps its value but has `gate`/`waypoint` and `time` null. The score data format is now 7 (`score_data/<track>-<score>-f7s<secrets>/`). `contestants/<id>/assign_playing_card/` (website only) answers 400 for a gate that already has a card or a card already in the hand, instead of 201 with nothing changed.
- **The live map's replay follows the selected pilot (no app release needed; the apps show the website's live map):** selecting another pilot (in the ranking or with `&contestant=`) after a replay has reached the end of the first pilot's flight shows the new pilot's flight finished, instead of stopping the clock at the first pilot's landing with the later gates still to come; clearing the selection goes back to the replay of everyone as it is now.

### 2026-12-24
#### Backend
- **The API needs a signed-in user unless an endpoint is public on purpose (no app release needed; nothing the app calls changes):** a REST endpoint that does not name its own permissions now answers 401/403 to an anonymous caller instead of being open; the public contest, task, results, tracking and score endpoints, the scorecards and the newsletter sign-up stay open as before. `POST /api/v1/contestant/` and `/api/v1/contestant/create_with_team/` (no task in the URL) answer 403; contestants are created through `contests/<id>/navigationtasks/<id>/contestants/`. The actions on one contestant at `/api/v1/contestant/<id>/...` (the app's `photo_observations` and `observation_photos`) are unchanged.

### 2026-12-23
#### Backend
- **Clear contestants keeps flown flights; a saved flight gets a new finish (no app release needed):** `navigationtasks/<id>/remove_contestants/` (website only) deletes only flights that have not flown and answers `{"deleted": n, "kept": [{"id", "label", "reason"}]}`; `{"include_flown": true}` deletes every flight as before. Saving a flight with `PUT`/`PATCH` `contestants/<id>/` works out `finished_by_time` again when `air_speed`, `wind_speed`, `wind_direction` or `minutes_to_starting_point` change and no finish was typed in the same request (the stored finish, or the one the form derives from a moved take-off, counts as not typed) (not for a flight that has started or has a track or a score), answers 400 on `wind_speed` when the wind leaves no ground speed, and keeps the seconds of an unchanged time sent back without them (minute only); the finish is worked out under the contest lock, so it follows a take-off a scheduling run moved meanwhile.
- **Hidden gates and tracker device ids stay on the server (no app release needed; the app reads none of these fields):** while a task keeps its secret gates hidden (`display_secrets` off), the route in the navigation task payloads leaves out the secret and unknown-leg gates (the current-task endpoints do not include the route at all), contestants' `gate_times` leave out their times, and the track's `last_gate`/`current_leg`/`last_timed_gate` are null. `tracker_device_id` is never in the websocket `contestant` message, and is in the HTTP contestant payloads only for those who may change the contest: with `?organiser_view=true`, or in one contestant's details (`contestants/<id>/`). `?organiser_view=true` applies to HTTP only. Contestants are serialised from an explicit field list, which drops `annotation_index`, `has_been_tracked_by_simulator`, `self_registered` and `scorecard_rules`. The app's own training feedback endpoint is unchanged.

### 2026-12-13
#### Backend
- **Contest results no longer say whether the viewer may change the contest (no app release needed unless the app reads it):** `results_details` (public and cached by the CDN) and the websocket `contest.results` message no longer have `permission_change_contest`, which could reach other viewers from the cache; the new uncached `contests/<id>/my_permissions/` answers `{"change_contest": true|false}` for the requesting user.
- **Live map score messages are coalesced (no app release needed):** a calculator sends a contestant's `score_log`, `annotations` and `basic_information` websocket messages at most once every 2 seconds each (an isolated score entry still goes out at once, the last of a burst within 2 seconds, the final state when the flight ends); a recalculation or GPX import sends them every 5 seconds and at the end instead of after every entry. Every message is still the complete current state, with the same keys and entries as before.
- **Recalculation and GPX import send their positions in batches (no app release needed):** the `position_data` websocket messages of a recalculation or GPX import carry all positions of the last 2 seconds (at most 500 per message, in time order, interpolated positions included) instead of one message per position; the keys are unchanged, `positions` simply holds many entries and `progress` and `gate_times` are the newest. A live calculator still sends one message per position.
- **Administrative penalties no longer say who applied them in the score data (no app release needed unless the app reads them):** `administrative_penalties[]` in a contestant's `score_data` (public and cached by the CDN) no longer has `actor_id` and `actor_email`; `id`, `score_log_entry`, `category`, `reason` and `created_at` are unchanged.
- **"Pilot's app" flights use only the pilot's phone (no app release needed):** a flight with `tracking_device` `pilot_app` is tracked, recalculated from Traccar and kept apart in scheduling by crew member1's phone only, as live tracking and `get_current_app_navigation_task` already did; the co-pilot's phone no longer counts for it, so a flight the co-pilot starts on their own phone no longer ends it early and is not a tracker clash. `pilot_app_or_copilot_app` (either phone, locked onto the first that sends) and `copilot_app` are unchanged.

### 2026-12-12
#### Backend
- **Crew e-mail and phone are only included for contest managers (no app release needed unless the app reads them from these payloads):** in the nested crew (`team.crew.member1`/`member2`) of the navigation task detail, contestants, teams and contest team lists, and in the websocket `contest.teams` message, `email`, `phone`, `validated`, `creation_time` and `app_aircraft_registration` are left out for everyone except users who may manage the contest and the person themselves; names, picture, country and id are unchanged. The `tracker` of a pilot or co-pilot entry in `tracker_id_display` (the person's e-mail) is an empty string for the same viewers. The app's own profile endpoint is unchanged.

### 2026-12-07
#### Backend
- **Task detail: faster and one additive key (no app release needed):** the detail of a navigation task (`navigationtasks/<id>/`, which the scheduling page and the task page read) works out the clashes with other tasks (`overlap_warnings`, `overlapping_tasks`, with the same `visible` and `null` values for a user without access) and the first/last position times of all flights together, so the number of queries no longer grows with the number of flights; the values are the same as before. It gains the read-only key `contest_name`. The batch update of the flights of a task (website only) now answers 400 with a message for an invalid change and lists the flights it skipped; nothing in the app's endpoints changed.
- **A clash with a task the user may not open is no longer named (no app release needed):** in the contestant data of a task, `overlapping_tasks[]` has `task_id`, `task_name` and `contest_id` as `null` (and the additive `visible: false`) and `overlap_warnings` says "another flight you do not have access to ..." when the other task is one the requesting user cannot open (a private task or contest they have no view access to); an app that shows `task_name` should handle `null`. Scheduling previews and runs say the same.
- **The website sign-up (also in an app's web view) no longer asks for a password (no API change, no app release needed):** the form asks for name and address, and the address is sent a link where its owner chooses the password, which also verifies the address; so nobody can make an account in somebody else's name. The apps sign up through Firebase directly and are unaffected.

### 2026-12-06
#### Backend
- **The website sign-up (also in an app's web view) answers the same whether or not the address already has an account (no API change, no app release needed):** the confirmation page now says "If this address can be used, we have sent a message to it", and an address that already has an account is sent a short message (sign in, reset password, or a new verification link) instead of the page saying so; the apps sign up through Firebase directly and are unaffected.
- **Tracking window of a flight booked in the app (no API change):** the tracker window of a flight a pilot books now opens 15 minutes before take-off (was 10) and closes 5 minutes after the planned landing (was the landing allowance plus 2 minutes after the landing, because the allowance was counted twice: about 32 minutes with the default 30 minute allowance, 12 with a 10 minute one). With adaptive start the window still opens an hour before the starting point time (the pilot chooses when to cross the line; the tracker start equals the take-off time), and now closes 5 minutes after the latest landing, an hour after the starting point time plus the route and the landing allowance.
- **A person added by an organiser is created even when Traccar is down (no app release needed):** the person's Traccar devices are then registered later: by a periodic job (every 5 minutes), when a flight is given to the person, and when the app asks for its profile (`retrieve_profile`) or current flight (`get_current_app_navigation_task`, `get_current_sim_navigation_task`). For a pilot still waiting for registration these requests make one synchronous attempt that can take as long as the Traccar timeout; after a failed attempt no further synchronous attempt is made for that pilot for 60 seconds, so during a long outage at most one request a minute per pilot is slowed. Responses are unchanged: the internal `traccar_devices_registered` mark on `Person` (a migration) is excluded from the profile and team serialisers.

### 2026-12-05
#### Backend
- **The original task types no longer carry the word "Legacy" in their names (no API change, no app release needed):** `task_subtype_definition.display_name` (task and contestant data, Now endpoint `task_type`), `task_information.subtype_display_name` and the explanation's `task_type_name` now read "Precision navigation", "ANR corridor", "Air Sports Race", "Air Sports Challenge", "Poker run" and "Landing" instead of "Legacy precision navigation" etc.; the keys (`legacy_precision` ...) are unchanged, so an app that shows the name shows the new one and an app that compares keys is unaffected. The released app's "Register today" list shows "family · type" unless the two are equal ignoring case (and hid a type name starting with "Legacy "), so until the app is updated to drop a type that merely extends the family it reads e.g. "Precision · Precision navigation" where it showed only the family; Air Sports Race, Air Sports Challenge, Poker run and Landing are unchanged. Nothing breaks and no API value was changed to work around it. The default scorecards of that task type are renamed to "Air Sports Challenge 2025 (Annex 9)" and "Air Sports Challenge 2023" (the `name` field; `shortcut_name`, the key, is unchanged). The `task_templates` endpoint keeps its group key `Legacy` (and `CIMA`) and gains an additive `group_label` ("Standard", "CIMA") for display.
- **`flight_order_status` gains `mail_pending` (additive):** `true` while a `ready` flight order is still being e-mailed (the download `path` is already given and `state` stays `ready`, so an app that does not know the field behaves as before); the website asks again until it is `false`, then shows `reason` if the e-mail failed. A successful resend by an organiser clears that `reason`.
- **A failed flight-order e-mail no longer turns the flight order into "failed" (no API change):** the flight order stays `ready` with its download path, and `flight_order_status.reason` (otherwise `null` for `ready`) then says that the e-mail could not be sent, which the Home card may show next to the download.
- **Booking your own flight checks the task's hours (no API change):** `contestant_self_registration` (the booking page, also in the app's web view) refuses a Starting Point Time outside the task's start and finish time with a 400 whose message names the allowed hours in the contest's time zone; with adaptive start the chosen time is what counts. Organisers adding contestants and the MSFS practice flight are not affected.
- **A saved partial declaration survives a visit to the live map (no API change):** loading a contestant's score data (`/api/v1/contestant/<id>/score_data/`) for a flight whose declaration is not complete no longer replaces the saved declaration by an empty one, so "Declaration needed" no longer comes back after the pilot opened the map.
### 2026-11-30
#### Backend
- **Development-only filming support, update:** `tutorial_app_flights --open-club-flight` makes the small club contest "Starmoen Flying Club" with a task named for the day that is open for registration today (the app's "Register today" list), with the account's team (aeroplane and club) in it and a few fictional club pilots ahead; nothing is booked for the account, which books it itself in the app. No API change, no production effect.
- **Development-only filming support, tools (no app or API change):** `tutorials/app/record-app.mjs` now logs every tap of a filmed clip (`<clip>.taps.json`) and `tutorials/app/cut-clip.mjs` cuts a clip down with the taps carried along, so an advertisement can draw a ring at each tap of the app; the fly-today ad was re-recorded in daytime for natural flight times.
#### App
- **Debug builds only: the web views can use the local site too (release builds compile a no-op):** `debug-server.json` may also hold `webBase` and session `cookies`; the Android web view then sets those cookies for that address and loads its pages from there (no Firebase login) and accepts the host. Without them the web views are unchanged. Nothing changes for a pilot.

### 2026-11-29
#### Backend
- **The live map of a 2.A3 task shows the free catalogue points (no API change):** with no contestant selected the map now draws every free turn point of the task (from the existing `task_catalogue_targets`) as labelled amber rings without legs, and a selected contestant's declared route replaces them as before.
- **Development-only filming support (no API change, no production effect):** `tutorial_account` can print a DRF API token (`--api-token`) and give the account free app tracking (`--app-tracking`); `tutorial_app_flights` gives that account its own flights (over, upcoming or on now, with a GPX of the flight) so the mobile app has something to show on an emulator. Both refuse unless the site runs in development.
- **Development-only filming support, update:** `tutorial_app_flights` now puts the account's own flights in a contest of their own ("Starmoen Club Day", marked like the other seeded contests) instead of the demonstration contest "Starmoen Open", and removes what it earlier put there; the app's contest name in the filming data changes accordingly. No API change, no production effect.
#### App
- **Debug builds only: a local-server switch for filming (`DebugSeam`, release builds contain a no-op):** a debug build reads `files/debug-server.json` at start-up and can use another API address, a fixed DRF token (`Authorization: Token ...`, `AirsportsApi` takes the scheme as a parameter, default `JWT` unchanged) and another position-upload address; cleartext http only to `localhost`/`127.0.0.1`/`10.0.2.2` through a debug-only network security config. Nothing changes for a pilot.

### 2026-11-28
#### Backend
- **Test flights of a task (additive):** the contestant data (`/api/v1/contests/<id>/navigationtasks/<id>/contestants/`), the contestant ticker and the live map's contestant message gain `is_test_flight` (read-only, `true` for a contestant an organiser generated to test the scoring of a task, which does not count against the contest's pilot limit; `false` otherwise; migration `0221`), and `navigationtasks/<id>/test_flights/` (`GET`, `POST`, `DELETE`, organisers only) lists, creates and removes them.
- **Provisional flag and scores of flights in progress (no API change):** `scores_provisional` is no longer held `true` by a contestant who never flew once their `finished_by_time` has passed, and in a best-in-task CIMA task a flight that is still in progress no longer sets the best score while a flight is finished (its own score is capped at the task value; 0 until its first score log entry), so the score of a pilot still flying may change when they land.
- **Overall result by standings points (additive):** a contest has `overall_result_method` (`sum_of_scores` default, `standings_points`) and `standings_points_table` (points for first, second, third… place in a task); with standings points `ContestSummary.points` is the sum of the points for the place in each task (highest total wins, `summary_score_sorting_direction` is then reported as `desc`), and `results_details` gains `standings_points` (`null` otherwise; else `points_table`, `ranks` by team id with countback, and `tasks` by task id then team id with `place` and `points`); contests left on the default are unchanged (migration `0219`).

### 2026-11-27
#### Backend
- **Air Sport Challenge tasks are now created with the Annex 9 scorecard (no API change):** a new scorecard "Air Sport Challenge 2025 (Annex 9)" (`shortcut_name` `Air Sport Challenge 2025`, family `airsportchallenge`) is listed first for the family in `/api/v1/scorecards/choices/`; existing tasks and "Air Sport Challenge 2023" are unchanged.
- **CIMA scoring rules aligned (no API change):** a hidden gate of 2.A4 and 2.A5 is worth 100 (scorecard field `observation_hidden_gate_value`) so the scores of the active flight and the scoring explanation use that, a 2.A7 circle flown beside CM gets a 100% percentage penalty (score type `circle_centre_outside`) instead of an incomplete-circle loss, and an organiser can set Tmax of 2.A1 in the task's update dialog (`curve_navigation_tmax_seconds` on `update-details`).
- **The Now endpoint's active-contestant entry gains `score_scale`, `scores_provisional` and `provisional_explanation` (additive):** next to `score` (same rules for when it is sent): what the score is out of (1000, a circle 250; `null` for a legacy task or no score), `true` while a better flight of another pilot can still lower it (CIMA, until every flight in the task is finished) and the short "Provisional: ..." text of the scoring explanation (only while provisional, otherwise `null`); one extra query (two while provisional) per task, none for a legacy task.
- **The booking dialog on the contest dashboard also continues to the declaration step (website pages, also in the apps' web view):** a pilot who books on the dashboard for a task with a required or optional declaration goes on to `/declaration/<contestant id>?booking=1&contestId=..&navigationTaskId=..&returnTo=<dashboard>` (the same step as the booking page, which ends with the usual `airsportsapp://registered` signal in the web view and returns to the dashboard on the website), and the pilot's past flights show the declaration read-only ("View declaration") where the flight had one.
- **A pilot's declaration page and the flight order status (additive):** the own-flight lists (`my_future_flights`, `my_previous_flights`, the active-flight list) gain `flight_order_status` (`state` `waiting_for_declaration`/`being_made`/`ready`/`failed`/`not_available`, `path` the download page when `ready`, `created_at`, `reason` in plain language when `failed`; `null` for anybody but the flight's crew and organisers), the same field and `contest_id`, `navigation_task_id`, `contest_name`, `navigation_task_name`, `time_zone` and `read_only_reason` are in the response of `/api/v1/declarations/<contestant id>/`, whose `form` gains `asks_for_period`; a pilot's `declaration_status.edit_url` is now the pilot page `/declaration/<contestant id>` (made for a phone, organisers still get `/contestant-declaration/...`), saving a changed declaration removes the old flight order and queues a new one (an incomplete declaration makes none), and the embedded booking flow (`/schedule-flight`) has an extra page for a task with a required or optional declaration: after booking it goes to `/declaration/<id>?booking=1&contestId=..&navigationTaskId=..`, and only when the pilot finishes it, skips it or taps "Do this later" does the page send the usual `airsportsapp://registered?contestId=..&navigationTaskId=..` (so the web view must stay open until that signal, and may be on that page for minutes).
- **A pilot can read and change their own declaration until take-off (additive):** the own-flight lists (`my_future_flights`, `my_previous_flights`) gain `declaration_status` (`need` `not_needed`/`optional`/`required`, `state` `missing`/`incomplete`/`complete`, `errors` in plain language, `can_edit`, `edit_until` (the take-off time, or the tracker start with adaptive start) and `edit_url`, the website page to open for editing; the same fields are added to `declaration_status` of the contestant data), `GET`/`PUT` `/api/v1/declarations/<contestant id>/` reads and replaces the declaration for the flight's crew and organisers (a pilot gets 403 with a readable message after the cut-off, others 404), declared times may be sent as seconds after the start point (`time_reference` `start_point`) and follow the real start of an adaptive-start flight, the task payload gains `score_scale` (a circle task is out of 250 and not the task value), and the "provisional" flag is now false for tasks whose score does not depend on other pilots (2.A7, 2.A8, a theoretical 2.A1/2.A2).
- **CIMA 2.A1-2.A5: backtracking and hidden gates follow the catalogue:** a backtrack takes 50% of the task score (a `percentage_penalty` log entry with `score_type` `backtracking`, one for each backtrack, new scorecard field `backtracking_penalty_percentage`) and only counts inside the corridor of the leg and outside the turn point radius, and a hidden gate crossed again or against the route gets one log entry of `score_type` `curve_navigation_repeated_crossing` (the gate counts as missed); legacy and Air Sports Race tasks are unchanged.
- **A CIMA task's score is now the task score P (best pilot = the task value, whole numbers) instead of a per-pilot normalised score:** the `score` of a flight in a task of 2.A1-2.A8 and 2.B3 follows the other pilots of the task (it is provisional until every flight is finished and changes when a better flight comes in), and the flight data gains `raw_quality` and `percentage_penalty`; legacy and Air Sports Race tasks are unchanged (migration `0218`).
- **Scoring display fields (additive):** the score log entries of the map and score data gain `score_kind` (`penalty`, `achievement`, `percentage_penalty`) and `score_type` (for a CIMA task `points` is a raw quality contribution, or the percentage itself for a percentage penalty), the contestant track gains `quality_start`, `quality_theoretical_maximum` and `quality_breakdown`, a CIMA task always sorts highest first (`score_sorting_direction` is `desc`), and the "flight scored" push says "874 of 1000 points" with a note that the score can still change.
- **CIMA 2.A1 and 2.A2 follow the catalogue's formulas, and a 2.A2 declaration covers the turn points and the finish only:** a 2.A1 hidden gate is worth 1000 / Nh points and a missed 2.A2 hidden gate costs its 180 plus 180 for its time (score log `points` are raw quality, not always 180 per gate; the start point and, in 2.A1, the finish point no longer score), and the compiled declaration of a 2.A2 flight lists only the visible turn points and the finish point in `expected_prediction_names` (the times of the hidden gates are estimated by the organisation; an older declaration with start point or hidden gate times still works, the extra times are ignored).
- **CIMA 2.A3 and 2.A4 follow the catalogue's formulas:** in 2.A3 a declared turn point flown in order adds one to V and a declared point not flown (SP, MP and FP too, and a post-MP point flown before the time of MP) takes one off, logged as `score_type` `contract_points` entries of one `points` each, and Qp = 1000 x V / Vmax follows the best V of the task (the `quality_breakdown` of the contestant track shows it as points); in 2.A4 the speed term is one `speed_term` log entry whose `points` is the ground speed in knots (Qv = Vs x S / Smax, new scorecard fields `speed_term_value` and `speed_keeping_enabled`, the speed-keeping deviation penalty is now off unless enabled); other task types are unchanged.
- **CIMA 2.A6 and 2.B2 (turnpoint hunts) follow the catalogue:** a time gate crossed scores 200 less 10 points per second beyond the 10 s tolerance, charged once (log entries of `score_type` `turnpoint_hunt_time_gate_value` and `turnpoint_hunt_compulsory_timing`, and the score shown on a time gate's arrow is that timing charge), a gate or target not flown costs nothing, every second the last gate is crossed after the maximum task duration costs 10 points (`maximum_task_duration_penalty` is now points per second), 2.B2 scores every target flown in any order, also without a declared sequence, and neither task has backtracking penalties (new scorecard fields `compulsory_timing_penalty_per_second` and `turnpoint_hunt_time_gate_value`).
- **CIMA 2.A7 (circle) is scored over the 360 degrees between the two crossings of the entry line X:** a correctly flown circle now scores (it scored nothing before), the score log entry `circle_score` says Rmin, Rmax and the points lost of the 250 and the altitude rule is a 20% `percentage_penalty` entry of `score_type` `circle_altitude_penalty`; a circle that is clockwise, leaves the radius limits or is not completed gets one explained entry of 250 points, also when the flight never reaches WP (new scorecard fields `circle_altitude_band_ft` and `circle_altitude_penalty_percent`).
- **CIMA 2.B3 (duration) is scored by the time airborne, and 2.A8 follows the catalogue's time gates:** the duration is one `duration_score` log entry (an achievement, `points` are minutes airborne, the longest flight of the task scores the task value) and landing outside the area is a `percentage_penalty` entry of `score_type` `duration_landing_area_outside` (new scorecard field `duration_landing_area_penalty_percent`, new scorecard "CIMA Duration"), the landing is timed where the aircraft came to rest and an authored landing gate now ends the flight; in 2.A8 SP and FP are 0.6 NM gates (the start point crossed beside its gate is a missing gate, 200 points, and the waypoint `width` of SP and FP is 0.6), one second of grace at SP and FP, 100 points for taking off outside the given time and no maximum on backtracking; FAI ANR and the other task types are unchanged.
- **Score log wording for the measures of 2.A3 and 2.A4:** the `string` of a score log entry of `score_type` `contract_points` now reads "V +1" or "V -1" and that of `speed_term` "S = 62.4 kt" instead of "1.0 points" and "62.4 points" (their `points` are unchanged), the task data gains `score_measures` (score type to symbol, unit and whether an entry is a change), and a 2.A2 route needs at least one hidden gate to be compatible.
- **The task data explains how the task is scored (additive):** the navigation task payload gains `scoring_explanation` (a plain-language headline, what the raw points are made of, how they become the task score, the percentage penalties and why the score is provisional, with `provisional.short` for a "Provisional" badge), the contest results gain `scoring` on a test linked to a navigation task (scoring model, task value, `scores_provisional`, `provisional_explanation` and `not_flown_team_ids`), and creating a task accepts an optional `qmax_policy` (`best_in_task` or `theoretical`) for the CIMA tasks.

#### App
- **The own score says what it is out of and whether it is provisional (both phones):** "Score so far" in the flight facts and the "Flight recorded" dialog show a CIMA score as "874 of 1000" (a circle task "240 of 250") and, while other pilots' flights can still lower it, a "Provisional" note with the server's explanation (the app's own text when none is sent); the dialog's "the final result can change" sentence is replaced by the provisional note while the score is provisional (English and Norwegian). Older servers send none of it and the score shows as before.
- **The flight card shows the declaration (both phones):** where a task needs or allows a pilot declaration the card says "Declaration needed", "Declaration saved, not finished", "Declaration complete" (with the cut-off in the phone's time zone), "You can add a declaration" for an optional one nobody started, or that it is closed, and a **Make declaration** / **Edit declaration** / **View declaration** button opens the website's declaration page in the app. Older servers send no status and the card is as before; a value the app does not know is ignored.
- **The flight card shows the flight order's progress (both phones):** "Waiting for your declaration", "Your flight order is being made" (with a progress indicator; the app asks `declarations/<id>/` every 5 seconds only while that line is on Home or My flights and the app is in front), **Download flight order** when ready (opens the PDF in the phone's browser) and the reason when it failed, with the hint that saving the declaration again retries.
- **Leaving the booking in any way refreshes the flights (both phones):** the booking web view already stays open through the declaration step and reacts to `airsportsapp://registered` whenever it arrives; closing any embedded page without that signal (back, close button), for example after "Edit declaration", now reads the next flights and the flight list again, so a booked flight or a changed declaration shows at once.
- **A flight order download inside the web view goes to the browser (both phones):** the declaration page's "Download flight order" link (a PDF sent as an attachment, which the Android WebView and the iOS WKWebView do not save) is opened in the phone's browser, as the flight card's button does. The app still shows the score as the Now endpoint sends it (`score`): that payload has no `score_scale` or provisional flag, so the "provisional" note and the scale of a CIMA score are not in the app yet.

### 2026-11-23
#### Backend
- **Push reminders to pilots are now actually sent on schedule:** the scheduler that triggers them every minute was never running in production; it is now its own `tracker-celery-beat` deployment.

### 2026-11-08
#### App
- **Photos list view is more compact:** the photo number and its Mark, Set time and Cancel buttons are on one line.
- **Timer page: both timers are on the page, and touching the large one swaps them.** The timer since start is large by default with the countdown to the next gate in a small card below it (or the other way round); the squeezed "Tap to show large" label is gone, and the small card's text ("Waiting for the next gate") shrinks to fit on one line. The page always opens on the start timer (the main timing screen); a swap lasts for that visit only. For a task without adaptive start (no stopwatch) the large timer is the true time, which swaps with the gate countdown the same way; the gate countdown is for every task in training mode, the stopwatch and its countdown buffer only for an adaptive start. Without adaptive start and without training mode the Timer tab is still there, showing the plain true time.
- **Timer page: an optional training aid switches the gate countdown to the large place** a chosen number of seconds (10-120, default 30 when switched on) before each gate, and back a few seconds after it. Off by default: pilots normally compare the clock with the expected crossing time themselves. Touching the large timer during the switch keeps your choice for that gate. The setting is on its own Timer settings screen behind a cog on the Timer page, and the countdown buffer moved there too (the page keeps a small line saying where to find it).
- **Photos page is more compact:** the rule about marking is a small line instead of a box, the GPS box only shows when something blocks marking, and in the list view Mark, Set time and Cancel sit on one line.

### 2026-11-07
#### Backend
- **The live map's photos no longer fail for good on a task whose photos were asked for twice at once** (also in the apps' embedded map): a route could get two photos of one name, after which every request for the task's photos failed (migration `0216` merges such duplicates and makes them impossible).
- **The map in a flight order has the air speed and the wind in its heading** ("Speed: 75 kt - Wind: 180/13 kt", on a line under the track and contestant), in bold so it can be read over the map's grid.

### 2026-11-06
#### Backend
- **The satellite pictures of the route photos no longer have the photo's name printed on them** (it could give away the order of the route), also the ones the app shows for observation photos. Pictures already stored keep the name until `python manage.py regenerate_photo_images` has made them again.

### 2026-11-05
#### Backend
- **Observation photos are numbered by their place in the flight order** instead of by name ("Obs 1" to "Obs 6" gave the order of the route away): the flight order's photo pages and the app's photo list (`name`, plus a new `number`) use the same numbers, and the flight order configuration can randomise the order (the same for every contestant of the task). No app change is needed: the apps show `name`.
- **The live map draws the procedure turns of a precision route** (also in the apps' embedded map), as the navigation map and flight order always have: a turn of 90 degrees or more shows as its turn loop instead of a plain corner.

### 2026-10-31
#### Backend
- **Registering a self-managed flight with a wind at or above the airspeed is refused with a clear message** instead of failing with a server error (the gate times cannot be planned when the wind stops the aircraft on a leg).

### 2026-10-27
#### Backend
- **A live map link can select a contestant without hiding the others.** `/competition-map/<contest>/<task>?contestant=<id>` opens the whole task with that contestant selected, as if clicked in the ranking (a finished flight opens on its navigation log); `contestantIds` still shows only the listed contestants.
#### App
- **Past flights: one "My flight" button again (phone and MSFS client).** It replaces yesterday's "My track" and "Live map" pair and opens the whole task's live map with every contestant, the pilot's own flight selected as if clicked in the ranking.

### 2026-10-26
#### Backend
- **The live map's replay is less cramped on a phone.** The replay bar no longer repeats the time (the panel already shows it), so the timeline is wider, and the replay's slim row under the map drops the "behind / ahead of" lines of the contestants around the followed one.
#### App
- **Past flights: "My track" and a "Live map" of everyone (phone and MSFS client).** The button that opened a past flight on the live map with only the pilot's own contestant followed is now called "My track", and a new "Live map" button beside it opens the whole task with all contestants, so the pilot can compare with the others (not shown for a private task the pilot may not view).
- **Past flights can be searched, and the list stays where it was (phone and MSFS client).** A search box on the past flights finds contest, task, task type or country (every word must match); and going back from "My track" or the live map returns to the same place in the list, with the search kept, instead of the top. A new visit to My flights starts at the top.

### 2026-10-25
#### Backend
- **Signing up with the website's form no longer makes the profile at once.** The form makes the (unverified) Firebase account and sends the verification email; the user and person are made at the first sign-in with the verified address, website or app, with the names from the Firebase display name (the last word is the last name, so "Mary Ann Smith" is Mary Ann, Smith, which the app's first sign-in now gets too where it used to get no name). The form also has a hidden field, a signed minimum time and a limit of five signups an hour from one address, against bots.

### 2026-10-24
#### Backend
- **Training countdown to the next gate.** `training_feedback` on the Now endpoints also gives `next_gate` and `next_gate_time`: the next visible gate with a time check (never a secret gate, unknown leg or curve point) and its required time; with an adaptive start only once the starting point is crossed, with the times that crossing set. Stored by the live gate calculator on `ContestantTrack` (migration `0210`). The live map's gate score arrow now has one large countdown to the required time, ticked in the browser (corrected for the browser clock and the task's calculation delay), with the predicted offset beside it.
- **The live map, which the apps open for "View your flight", is redesigned.** One panel docked to the left (task, clock, Live/Replay, ranking; on a phone across the top, folded while following) and a bar along the bottom (the followed contestant's crew, score, place, gate countdown and a redrawn gate score arrow; the replay timeline in a replay). While following, the panel shows the contestant's flight under the ranking; in a debrief their navigation log, where a click shows the moment on the map and in the replay. Light or dark follows the device, with a choice in the map's settings.
- **The live map behind "View your flight" follows the flight and debriefs it.** A camera keeps the followed aircraft in view, a replay of one pilot covers their own flight, the debrief opens with a gates table (required and actual time, offset and points per gate, with totals) and can compare the flight with another contestant's, each timed crossing shows as a notice at the gate, and the flight list comes from gate results the server now sends (`gate_results` in the score data and `score_log` messages). Phones get a Flight tab and see who is flying and when the others start; penalties read in a few words. `?display=broadcast` and `?display=screen` turn the map into a display for broadcast or an airfield screen.
- **Deleting a task or contest while it is live no longer fails with an internal server error.** The live calculators of its contestants are stopped first and the delete is tried again if a score written meanwhile makes the database refuse it. The gate score arrow also predicts the starting line crossing in the last minute before a set start time, and the live map keeps a track whole when it is refetched (back from a replay).
- **The live map's gate score arrow is steadier.** A gate's result (marked "Passed" or "Missed") stays up five seconds, results queue when gates are close, and the countdown to the next gate starts at once instead of freezing; a task that hides its secret gates counts down to the next visible gate. It shows from before the starting line for a set start time (not for an adaptive start), is the same size however early it is selected, and is more compact on a phone, where the ranking panel is also only as tall as its rows. A contestant that crosses the starting line moves to the flying list at once, and the progress bars stay while one contestant is followed.
- **The live map's gate crossings are the notices at the gate only.** The page-wide "crossed the starting/finish point" toasts are gone; while one contestant is followed only their crossings (and the compared one's) show as notices, the overview shows everyone's. A followed contestant is released with a cross on the folded panel, a big screen no longer folds the panel on selecting, the zone labels (prohibited, penalty, info) look like the gate labels, and a task whose scorecard has a single-string task type no longer crashes the map.
- **Secret gates stay on the server when a task hides them.** For a task without "display secrets" the score data and live messages no longer carry secret or unknown-leg gates (annotations, log entries, gate scores, gate times, crossing estimates, gate results), so the live map in the apps cannot show them; the debrief totals now add up to the whole score.
#### App
- **Gate countdown on the Timer page (phone and MSFS client).** In training mode the Timer page counts down to the next gate's required time and moves on to the next gate when the server does; it also opens for flights without an adaptive start. With an adaptive start too, the pilot chooses which timer is large by tapping the small one; the choice is kept.

### 2026-10-21
#### Backend
- **Flight order waits for the declaration in tasks that require one.** A pilot booking a flight in a curve navigation, precision navigation, contract navigation or turnpoint hunt task no longer gets a flight order without the declared route; it is generated and e-mailed when a valid declaration is saved (again if it is changed). Flights added by a contest manager are not e-mailed automatically. New `Contestant.self_registered` (migration `0208`).
- **Register today says what kind of task it is.** Each task in `open_registration_today` has a `task_type` (`key`, `display_name` such as "2.A1 Curve navigation with time estimation", `coarse_family`, `coarse_family_label` such as "Precision"), or null when the task has no known subtype; one task with an odd subtype no longer can break the list.

### 2026-10-19
#### Backend
- **Squadrons: groups whose members get access to private contests.** Anyone can start a squadron, invite people by name or e-mail (they join when they accept) and make others admins. An organiser, or any squadron member who manages a contest, shares the contest with a squadron; every member can then see it and its private tasks and register for it, but not manage it. A member can take away only the contests they added themselves, an admin any; whoever manages a contest can always take it back. API: `/api/v1/squadrons/` (my squadrons, members, invitations, `contest-access` = my contests per squadron), `/api/v1/squadron_invitations/` (+ `accept`, `decline`), `/api/v1/contests/<id>/squadrons/`. Invitations are also e-mailed (to the invited address, with a link to the website's Squadrons page), and an admin can switch on an invite link (`/squadrons/join/<token>`, opens on the website: log in, press Join, become a member; API `/api/v1/squadron_join/<token>/`). Migrations `0202` and `0203`. The apps do not show squadrons yet, but squadron contests already appear in their contest lists and Register today.
- **Contests and tasks are public or private, no "unlisted".** A contest or task is visible to everybody (public) or only to the people given access (private); what was reachable by a link alone is private now (migration `0201`). The API field `is_featured` stays, always equal to `is_public`, so the current apps keep working; the share endpoints reject `unlisted`.
- **Pilots given access to a private contest can register for it.** An organiser's "view & take part" grant (the old "view") now lets a pilot see a private contest and its private tasks and sign up, register a flight and cancel it, from the website and the apps; Register today (`open_registration_today`) lists those tasks too. Before, only the contest's managers could register in a private task. Organiser screens (flight orders, scorecard, contestant maps) now need manage access.

#### App
- **Cancel flight and the flight's links show again on cards with many facts.** The flight cards on Home and My flights were sized in a way that cut off their bottom lines when the facts wrapped (an adaptive-start flight with wind, airspeed and contestant number): the Home card lost all its buttons and My flights lost **Cancel flight**. The cards now always take their full height. Both phones.

### 2026-10-18
#### Backend
- **Organizers see when a pilot's phone reported simulated positions.** The phone apps send `mock=true` with a position the phone itself reports as simulated (a fake-GPS app); Traccar keeps it as an attribute, the position processor notes the first one on the flight (`Contestant.mock_positions_at`, migration `0200`) and the contestant list shows a red "fake GPS" badge. The positions are still scored.

#### App
- **Tracking review, both phones.** Android: the pre-flight check says when location or GPS is switched off on the phone (with the GPS receiver's own positions there are none at all then, also in Android 8's battery-saving location mode); the app no longer crashes when the location permission is taken away while tracking; GPS runs on its own thread. Both: the debug view shows how long the first fix took, the satellites in use (Android) and how often GPS was restarted; positions the phone itself reports as simulated (a fake-GPS app) are flagged to the server; the database work no longer runs on the screen's thread. iPhone: on iOS 17 and later tracking also runs as a background activity session, Apple's current way of keeping a tracking app running; iOS 16 is still supported.
- **iPhone tracking starts again by itself if iOS ends the app during a flight.** iOS ends apps when memory is short. While tracking, the app now also listens for significant moves; if iOS ended the app, the next significant move starts it in the background and tracking resumes (only if it began less than 12 hours ago and location access is still given). When you open the app yourself, nothing starts by itself. The iPhone also tells the system that the positions are for an aircraft. Not yet built or tested on an iPhone.
- **Position tracking fixes after the first iPhone test** (the phone sent 6-7 positions, went silent for 30 minutes, then sent 6-7 more). iPhone: the location listener was not kept alive and could be removed by the system a few seconds after tracking started; it is now. Old (cached) and invalid fixes are no longer sent, fixes a little early are no longer dropped (the track had gaps of about two seconds), and a changed or refused location permission is handled. Both phones: when no position arrives for 20 seconds the app asks the location service to start again, and a position upload that stalls fails after 15 seconds instead of blocking the queue. Not yet tested on a real iPhone.
- **Android uses the GPS receiver's own positions.** The fused location provider smooths and blends positions with network and sensor data; Android now uses the platform GPS provider, like the old app, so the scored track is not smoothed. A weak GPS signal (indoors) takes longer to get a first fix than before.
- **The MSFS client's My flights and Register today look like the phone app's.** My flights uses the same flight strips as Home under day headings (Today, Tomorrow, Sat 24 Oct), with a tab bar, a progress ring, Refresh and an empty state that leads to Register today; Register today is a list in the client: one card per contest, nearest the simulator aircraft first, "Open now", directions and a **Register a flight** button that opens the website's form for that task. The aircraft's position stays on the PC and is only used for sorting. `--preview past` and `--preview open-today` show the new screens.
- **Register today names the day when a window is not today** (phone apps and MSFS client): "Tomorrow 04:00 and 12:00" instead of times that could be read as today's.

### 2026-10-17
#### Backend
- **Deleting the account in the app no longer fails with a server error.** The removed Firebase login package left two tables in the database with a foreign key to the user, so deleting any user failed (Sentry `PYTHON-DJANGO-1Z`, 500 from `delete_account/`). Migration `0199` drops the two unused tables, which also fixes deletion from the admin.
- **The profile no longer carries `is_public` and `last_seen`.** Both fields on the person (profile and crew in the API) are gone: nothing read them (neither the apps nor the MSFS client), and `last_seen` cost a database write for every received position. The tracker list of a contestant no longer has `is_active`. Migration `0198`.
- **The task wizard asks "Who will fly this task?" first.** Real aircraft only, simulators allowed, or simulator only, as three plain choices at the top of the task details (also when editing a task), instead of a buried drop-down.
- **The results page's "Replay track" link works, and links to the contest.** Website only.
- **Task wizard sends `rounded_corners=false` when the checkbox was never touched** (16 October). Website only.

#### App
- **My flights looks like the rest of the app.** Upcoming and past flights are the same flight cards as on Home (contest logo, task type, tracking window, take-off, airspeed and wind), under day headings (Today, Tomorrow, Sat 24 Oct), with tabs, a spinner, a Refresh button and, when there is nothing to show, a button to find an event. Cancel, flight orders, directions and the map or results work as before.
- **"Register today" is a list in the app.** The events open for self-registration today are cards with the country, the distance from the phone (nearest first), an "Open now" label, directions and a **Register a flight** button that opens the website's form for that task. The phone's position stays on the phone and is only used to sort the list. If the list cannot be loaded, the website's list is offered. Android first; the iOS build was not run for this change.
- **Training mode on by default in the phone apps too** (as in the MSFS client). It is on at every app start, shows only where the organizer allows it for the navigation task, and the pilot can switch it off.
- **MSFS client: training mode on by default.** It is on at every start (and after sign-out), and still only shows where the organizer allows it; the pilot can switch it off.
- **MSFS client: photo marks update in place.** A new photo mark could stay hidden until the screen was reopened; each card is now updated in place.
- **MSFS client: build 43 on flightsim.to**, with crash reports mentioned in the README and listing.
- **Home asks the server again when the next window opens** (app PR #3). While the pilot is on Home and not tracking, the app waits until the next flight's window opens, then asks for the current flight (retrying every 10 s for up to 2 minutes), so the "not active yet" note goes and Timer and Photos appear without pressing Refresh. The card also uses a ticking time. While tracking, the existing poll already did this.
- **Home says plainly when the next flight is not active yet** (app PR #2; the MSFS client got the same in its PR #18). Before the tracking window opens the server has no current flight, so positions are not scored. The header now reads "Next flight, not active yet", the card starts with the tracking window (date and time, with the end date too if it runs past midnight) and an amber note says when it opens and that positions are not scored until then. The note is only shown for a window that opens later: an open window with no current flight (positions ignored, request failed) keeps the plain "Next flight".

### 2026-10-14
#### Backend
- **Sign in to the MSFS client with Google or Apple.** The client opens `accounts/desktop_sign_in/` in the browser, where
  the person signs in with the website's Google / Apple buttons. The browser is then sent back to the client on the same
  PC (`http://127.0.0.1:<port>/callback`) with a one-time code, which the client trades, together with a secret only it
  holds (as in OAuth PKCE), for a Firebase custom token (`accounts/desktop_sign_in/token/`): the same Firebase user as on
  the website and in the apps. Codes expire after two minutes and work once. Off when `SOCIAL_LOGIN_ENABLED` is off.

### 2026-10-13
#### Backend
- **The MSFS client counts in the app statistics.** Its requests (`X-App-Platform: msfs`) are now recorded like the phone apps',
  so the admin "Mobile apps" panel lists it as "MSFS client" with its version and build, and shows where the pilot's simulator
  aircraft is (the simulator tracking id) instead of their phone. It still cannot register for push notifications.
- **Flight notifications for the MSFS client.** It has no push, so the notifications the phones get (tracking opens soon, no
  positions, scoring started, tracking still on, flight scored) are also kept for a pilot who used the MSFS client in the last 30
  days, with wording for the client ("press play"), and `GET userprofile/client_notifications/?after=<id>` returns the new ones
  of the last 24 hours. "Tracking still on" now also looks at the simulator tracking id: the client is told about the simulator,
  the phone only about the phone. Still only while `PUSH_NOTIFICATIONS_ENABLED` is on. Admins see them under "Client
  notifications".
- **The MSFS practice flight is always flown at the quickstart's speed.** A pilot already signed up for the practice contest got
  their team's speed (e.g. 200 kt) on "Go flying"; the flight now gets the quickstart's speed (70 kt by default). Their team and
  its speed in the contest are not changed, and the website's own registration still uses the team's speed.

### 2026-10-16
#### Backend
- **Organizers can delete their own account in the app.** `DELETE userprofile/delete_account/` now accepts organizers (members of
  "ContestCreator", or anybody with the global add-contest permission); only staff and superusers are still refused (409, "Staff and
  administrator accounts must be deleted by support. Contact support@airsports.no."). The organizer's contests, routes, tasks, teams
  and every result are kept: the login, the profile (deleted, or anonymized when it is in a team, as before), the management rights and
  the uploaded maps go, and the contest no longer names a creator. Contests that nobody else can manage afterwards are listed in an
  e-mail to support (marked when running) so they can get a new manager. If a contest still runs on a token the organizer bought, the
  login row stays as an anonymous, deactivated tombstone (no name, address, password or rights) instead of being deleted. The deletion
  is one transaction together with the Firebase deletion: if the Firebase account cannot be deleted nothing is changed and the app gets
  503 with a message to try again. The 204 on success is unchanged.
- **The current-flight endpoints say when positions are ignored.** `get_current_app_navigation_task` and `get_current_sim_navigation_task` return a
  flight whose positions the task's simulator policy or the declared flight mode rejects (they used to hide it, so the pilot saw nothing),
  with `positions_accepted: false` and `positions_ignored_reason` in words for the pilot.
- **Terms and privacy page updated for 2.0** (`airsports_static/src/pages/terms_and_conditions.astro`, English and Norwegian), (merged to `main`, with the Crashlytics and MSFS-client Sentry wording): what the apps collect (precise location in the background while tracking, account data, push token, crash reports, app version activity), the SafeSky position feed (registration only), in-app account deletion, Google Cloud hosting in Finland, the third-party list (Firebase, Apple, Google, Sentry), version 2.0 of 16 October 2026.
- **The live map only shows observation photos for tasks that use observation registration.** The task `photos` endpoint now leaves the
  observation photos out for everyone but the organizers while "allow observation registration" is off; the route's waypoint photos stay.
- **Real flights and simulator flights are kept apart (`documentation/PLAN_simulator_separation.md`).** Every navigation task has a
  simulator policy: not allowed (the default, also for all existing tasks), allowed (simulator flights count like any other and carry
  a simulator badge) or simulator only. The position processor drops the positions the policy does not accept (a simulator tracking id
  on a task that does not allow simulators, a tracker or app on a simulator-only task) before any calculator starts, and notes the
  first time on the flight (`blocked_positions_at`, shown to organizers as "ignored"). The same filter decides the Traccar device ids
  used when a track is recalculated and which flight `get_current_sim/app_navigation_task` returns.
- **A flight now has a declared flight mode (real aircraft or simulator).** The website's "Book start time" has a required drop-down
  "How will you fly this?" (empty by default, with the consequence of a wrong choice spelled out; options the task does not accept are
  disabled). The MSFS client and the phone apps are recognised by the server and do not ask: from `X-App-Platform`, or from
  `?client=msfs|android|ios`, which their embedded web pages now send and `EmbedModeMiddleware` keeps in a cookie. A registration the task
  does not accept is refused with a clear message, a flight only uses positions of its own kind, and `open_registration_today` lists only
  the tasks that accept the asking client's flights. Registration without a flight mode now needs the website's choice (400 otherwise).
- **The MSFS practice flight only offers a task that accepts simulators.** `current_quickstart` skips a quickstart whose task is "not
  allowed", the admin refuses to save one, and the one-press registration declares a simulator flight.

#### App
- **"Your flight is not being recorded".** The phone apps and the MSFS client show a notice on Home with the server's reason when their
  positions are ignored for the current flight (for example a simulator pilot on a flight booked as a real one).
- **MSFS client crash reporting is built.** Release builds of the client send unhandled exceptions and startup sessions to Sentry: the DSN is built into the release (`SENTRY_DSN` repository variable or secret), the release is `msfsclient@<version>+<build>`, and the pilot's Airsports user id (never the name or e-mail) tags the report. `documentation/msfs_client_sentry.md` keeps the plan. It sends nothing until `SENTRY_DSN` is set in the client repository.
- **Training banner readable.** The gate label ("SP on time") was dark on the dark dock; it is now light. The preview run used for store screenshots got sample images, a running flight with score and training, and a synthetic GPS track. Store screenshots (iPhone, and cropped for Play) and the 2.0 store listing (English and Norwegian) are in `docs/store-screenshots/` and `distribution/store-listing/` of the app repository.
- **Web pages opened in the app say which client opens them** (`embed=app&client=android|ios`), so a flight booked there is a real
  flight and the open-today list only shows tasks that accept real flights. The MSFS client does the same with `client=msfs`.
- **Cancel on Home follows My flights.** Home now looks the flight up among all upcoming flights (it used to fetch only the first three), so the Cancel flight button shows exactly when the same flight can be cancelled on the upcoming flights page.
- **Home layout.** The link buttons on the next-flight card now wrap, so "Cancel flight" is no longer cut off on narrow phones (it still shows only when the server allows cancelling). The footer links are compact text links with the version line. The "Flight cancelled." note on the flights list disappears after four seconds and when the page is left or reopened.
- **First Android test build on Google Play.** Version 2.0.0 (201) was built by `android-release` and uploaded to the internal testing track.
- **Production path in the Android release workflow.** `android-release` can release to production: it needs `publish` typed in a confirmation
  field, runs from `main` only, rolls out in stages (10, 25 or 50 percent, or 100), runs in the GitHub environment `production` (required reviewers can be
  set there), sends release notes from `distribution/whatsnew/` and tags the commit `android-v<version>-<build>`.

### 2026-10-15
#### App
- **Android test builds can be uploaded to Google Play from CI.** The manual `android-release` workflow builds the signed release bundle with the
  new upload key (version name from `version.properties`, build number 200 plus the run number), checks that it is signed and uploads it, with the
  R8 mapping file, to a Play track (internal testing by default). It needs the keystore, the real `google-services.json` and a Play
  service-account key as repository secrets.

### 2026-10-14
#### App
- **"Restore purchases" now really restores.** The button used to re-read the subscription only; it now asks the store to sync first (iOS
  `AppStore.sync()`, which may ask for the Apple ID password) and then says what it found ("Your subscription was found" or why not). On iOS
  the message notes that App Store purchases are not visible in TestFlight builds, which use a test store.

### 2026-10-12
#### Backend
- **MSFS quickstart: a practice flight for new simulator pilots.** Admins set up a `SimulatorQuickstart` (Django admin): a
  self-managed navigation task, where to start in the simulator as text (e.g. "Kjeller (ENKJ), runway 30") and an altitude for an
  in-air start. `GET userprofile/msfs_quickstart/` gives the MSFS client the newest active one (404 when none): task, start text,
  a ground start (take-off gate, runway heading) and an air start (2 NM before the starting point on course) computed from the
  route, the registration page and the pilot's own registration.
- **MSFS quickstart: one-press registration.** `POST userprofile/msfs_quickstart_register/` signs the pilot up for the practice
  contest with the quickstart's aircraft, club and speed (defaults "MSFS", "MSFS pilots", 70 kt; a pilot already signed up keeps
  their own team) and sets up the flight with no wind and an adaptive start whose window is open now (two hours to cross the
  starting line). Registering again returns the same flight. The flight order is made in the background and e-mailed as on the
  website; `registered_flight.flight_order_path` in `msfs_quickstart` is set once it is ready, so the client can poll for it. The
  website's self-registration now shares the code that creates the flight (`services/self_registration.py`).
- **MSFS quickstart follows the website's visibility rule.** A practice flight in a non-public task or contest is only offered
  (`msfs_quickstart`, otherwise 404) and registered for (`msfs_quickstart_register`, otherwise 400) when the signed-in user may view
  the contest; a public task in a public contest is offered to everybody, as before. A new pilot who has no profile yet can press
  register straight away, and a double press makes one flight.
- **Photo observations close five minutes after the tracking window, and until then everything can be changed.** The registration
  grace period was 12 hours; it is now five minutes at most (`OBSERVATION_REGISTRATION_GRACE_MINUTES` can only shorten it). Until then
  the crew can mark, change (replace) and cancel observations; after that nothing can be registered, changed or cancelled (409). The
  earlier "marks are final when the flight is over" rule is removed (`may_change_marks` and the `locked` answer are gone).
  `observation_photos` carries `registration_closes_at` and `registration_grace_minutes`; the task option's help text and
  `documentation/photo_observations_api.md` state the rule. The observation time must still lie within the flight.

#### App
- **Photos page states the marking deadline** ("you can mark, change or cancel photos until 5 minutes after your tracking window
  closes (12:05:00). After that nothing can be marked or changed") and says "Marking has closed" once it has passed. The "(final)" marks
  and the "marks are final" note are gone.
- **Cancel flight on Home.** The next-flight and tracking cards get a "Cancel flight" button whenever the flight can be cancelled from
  My flights (same server rule and confirmation, also for a flight underway).

_Add new dates above this line, newest first, each with a Backend and an App part._

---

## Initial development (10-12 October 2026)

### Backend

**Mobile API**
- Device registration for push notifications (FCM), a public `mobile/config` endpoint with the minimum supported app version per
  platform, and self-service account deletion.
- The pilot's current flights (`get_current_app_navigation_task`) carry what the app shows while tracking: whether the live
  calculator runs, when the server last received a position (not held back by the calculation delay), the task's calculation
  delay, whether the pilot may open the live map and its path, whether observation registration is on, the pilot's score so far,
  the newest flight order, and the training-mode fields below.
- The pilot's own flights (upcoming and past) are listed also in private contests, with a slim payload (schedule, contest and task
  names, images, venue, no route), which is much faster. Upcoming flights say whether the pilot may cancel them and offer the newest
  generated flight order.
- Free app tracking: an `app_tracking` entitlement grant (Django admin, with expiry and notes) and staff accounts are reported on
  the pilot's own profile, so the app needs no store subscription for them. It is separate from task and contestant budgets.

**Registration and web views**
- "Open for registration today": a web page and public endpoint (also a tab on the mission dashboard) with search, dates in the
  venue's time zone, private-task rules, and the nearest venue first when the app sends the phone's position.
- Embed mode for the apps' web views, and registering a flight in the app returns the pilot to the app
  (`airsportsapp://registered`) instead of the live map.
- `firebase_login` (the app signs web views in through a header) honours a safe same-host `?next=` redirect, logs in with a backend
  that keeps the session, and does not follow `?next=` after a failed token login.

**Photo observations**
- Crews register observation photos from the app while a flight is tracked: registration, scoring (photo ids, scorecard options,
  CIMA millimetre rules, tolerances configurable per scorecard), a 12 hour registration grace period and live-map markers
  (following the task's "Display secrets" setting).
- A crew endpoint that works for private tasks and carries no score; crews can cancel a mark, register by time only (the position is
  taken from the position reports) and correct to an earlier time. Marks are final when tracking stops or the finished-by time
  passes; unmarked photos can still be marked from an offline queue.
- Task option "Allow observation registration in the app"; observation photos are kept apart from waypoint photos. API description:
  `documentation/photo_observations_api.md`.

**Live feedback in the app**
- Task option `show_live_score_in_app` (default on; task creation form and Update task details): pilots get a running score and
  training mode. A calculation delay holds both back. The score appears only where the pilot may see the results.
- Training mode: `training_available` and `training_feedback` give the last gate with a time check and how far from its required
  time it was passed (seconds, positive is late). The server keeps the last timed gate separately on the contestant track; gates
  without a time check give no feedback.

**Notifications and messages**
- Push notifications: tracking window opens soon; flight started but no positions received; scoring has started; tracking is still
  on 10 minutes or more after the window closed (not when another flight is open or within the hour); live scoring has finished with
  the points (after the calculation delay plus a settling time, only for people who may see the results). Each is sent once per
  flight and only when push is enabled.
- Organiser announcements: `POST contests/<id>/announce/` (contest editors only) sends up to 500 characters to the crews of a contest
  or one task, as a push and as a notice in the app for 24 hours (`userprofile/announcements/`). The contest page has a "Message the
  pilots" panel in the left column below the team list.

**Hangar flyer and app links**
- The flyer's QR code points to `https://app.airsports.no/get-app/?next=<registration page>` for navigation sign-up and poker
  quick-register. The page offers Google Play (carrying the target through the install referrer) or the App Store, and "Continue in
  the browser". `/.well-known/assetlinks.json` (Play App Signing key and the developer debug key) and
  `/.well-known/apple-app-site-association` (team `3ZGT84Y36H`) let the apps open the link. Only paths on this site are accepted.

**Admin**
- Statistics, new "Mobile apps" tab (site admins only): which apps are connected (last request within 15 min, 1 h, 24 h or 7 days),
  platform, version and build, a count per version, and the phone's last position when the tracking stream has one. It is fed by
  `X-App-Platform`, `X-App-Version` and `X-App-Build` headers (written at most once a minute per user); the position processor also
  caches each phone's latest coordinates (refreshed every 5 seconds, kept 6 hours).
- `send_test_push <email>` management command and read-only admin pages for registered phones and the push log.

**Website changes made alongside**
- Sign in and sign up with Google or Apple on the website (Firebase auth domain `auth.airsports.no`, 60 seconds of clock-skew
  tolerance, an explanation of Apple's Hide My Email).
- Pilot dashboard (my flights first, app hand-off panel, cancel confirmation, replay link), concepts guide with contextual help,
  organiser and task-creation guidance, type-ahead person pickers that never expose email addresses, registration edits in place,
  a documentation refresh.
- Helm: a rolling update no longer removes the old pods before the load balancer has the new ones.

**Database migrations:** `0183` mobile devices and push log, `0184` scoring-started push, `0185` free app tracking grant, `0186`
photo observation, `0187` observation registration option, `0188` last timed gate, `0189` still-tracking push, `0190` announcements and
flight-scored push, `0191` `show_live_score_in_app`, `0192` mobile app activity.

### App

**Architecture and release**
- One Kotlin Multiplatform project with a Compose Multiplatform UI shared by Android and iOS (SwiftUI host, XcodeGen project): shared
  API client, durable offline position queue (SQLDelight), Traccar uploader at one position per second, and one app state machine.
- One version name for both platforms in `version.properties`; build numbers are separate per platform (iOS 200 plus the
  `ios-release` run number, Android `-PversionCode`). The version is shown on the login, home, profile and update-required screens.
- CI: Android build, tests and lint; iOS build and tests on the macOS runner (only when shared or iOS files change); a manual
  simulator run with sample data, screenshots and logs, and the `.app` as an artifact (for Appetize); a manual TestFlight workflow
  with automatic signing; the simulator build is ad-hoc signed with a keychain access group so Firebase sign-in works.
- Crash reports: Crashlytics on Android and on iOS (release builds only, with symbol upload); the iOS privacy manifest lists crash
  data. A hidden debug view (seven taps on the app version) shows GPS accuracy and what it means for gate timing at the current
  speed.

**Sign-in and account**
- Email and password with email verification, Google, and Sign in with Apple on iPhone; password reset; profile editing with photo;
  in-app account deletion; a first-start tour (five skippable pages, replayable from the profile).
- Subscription: tracking needs a store subscription (Play Billing, StoreKit 2; a simulated store in debug builds) or the free-access
  flag. Subscription and "keep tracking reliable" live under the profile. Free access from the saved profile applies at once.
- Server-driven minimum version (blocking "update required" screen).

**Tracking and reliability**
- Foreground location service with wake lock (Android) and CoreLocation (iOS, plain GNSS accuracy without sensor-fusion smoothing);
  precise-location and permission help; GPS status; battery tips; the screen stays on while tracking.
- Pre-flight check: flight scheduled, subscription, precise location, battery saver, battery level, internet, clock and GPS, each
  problem with a button that fixes it.
- Dock warnings: low battery, GPS lost, upload problems and "no position received" (also on the Timer and Photos pages), a warning
  after 4 hours of tracking and when tracking stays on after the flight window closed; tracking stops by itself after 12 hours with a
  message (and a notification on Android). Stopping asks for confirmation and names the flight and how long it has run.
- Faster start: returning pilots see Home at once from the saved profile; profile, flights and announcements load in parallel.
- Track history: every session is recorded on the phone (one fix per second); share a GPX 1.1 file with UTC times, delete one
  session or all finished ones.

**Home, flights and the flight deck**
- Redesign: Barlow type, ink/paper/indigo theme in light and dark, a flight strip for the next or active flight (contest and task,
  window, take-off, airspeed, wind, contestant, score so far), typographic menu tiles, and a bottom "flight deck" with tracking
  state, play/stop and a Flight / Timer / Photos switch.
- My flights (upcoming and past, cancel with the server's verdict, also while underway), the live map and results in a web view signed
  in by header, "Open for registration today" with the phone's position, view your flight after stopping, private contests named from
  their own metadata, a link to the website dashboard, terms and privacy.
- After the flight: your score so far, a notice when live scoring has finished, flight orders (opened in the browser) and a share
  button for the live link. Organiser announcements show as dismissible cards on Home.
- Training mode (on by default, the pilot can switch it off; it shows after each timed gate how early or late it was; only where the server offers it).

**Timer and photos**
- Adaptive-start timer on the nearest whole minute (GPS time on Android, phone clock checked against network time on iOS), an
  optional countdown buffer on the timer page, a pinned START button that fits small screens.
- Photo observations: thumbnail grid or list, mark with the current GPS fix, an offline queue, cancel a mark, set the time by typing
  it, marks final when the flight is over, no scoring feedback to the crew.

**Links and notifications**
- Push notifications (FCM; over APNs on iOS) with foreground banners; the hangar flyer's link opens the app (Android app link and Play
  install referrer, iOS universal link) and continues the registration after sign-in; the app sends its platform, version and build
  as headers for the admin Mobile apps tab and posts nothing extra for it.

**iOS specifics**
- iPhone only, a persistent Back button on every screen with somewhere to go back to, Sign in with Apple, photo picker, location
  permission flow, StoreKit 2 with the existing product ids, associated domain for the flyer link.
