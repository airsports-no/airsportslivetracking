# Tutorial catalogue

The tutorials the platform should have, in the order they are made. Every video is a capture of the website or the
phone app with the seeded fictional data; no generated footage. Each is made with the `make-video` skill and comes
with its upload files (`out/<name>-title.txt`, `-description.txt`, `-chapters.txt`).

Status: **done** (final render exists), **next** (being made), **planned**. Lengths are targets.

## Getting started

| # | Script | Title | For | What it shows | Status |
|---|---|---|---|---|---|
| G1 | `own-test-task` | Make and fly your own test task | a pilot trying alone | contest, short route, task, sign-up, flight order, the app, the replay and score | done |

## Route editor

| # | Script | Title | For | What it shows | Status |
|---|---|---|---|---|---|
| R1 | `route-editor-basics` | The route editor | everyone who draws a route | the tools one by one: the guide, placing, moving and deleting points, curves, gate widths and types, take-off and landing gates, undo, the map selector, validation, save, the route list | done |
| R2 | `one-route-four-tasks` | One route, four tasks | organisers | one saved route used for precision, ANR, Air Sports Race and Air Sports Challenge; what each scores; how the gate widths set the corridor width for the race and the challenge, shown by changing widths and seeing the corridor on the live map | done |
| R3 | `zones` | Penalty and prohibited zones | organisers | drawing prohibited, penalty and information zones; what each costs; ideas that make a task more interesting (a penalty shortcut, a zone that forces a choice, a no-fly area on the direct line), each flown and scored | done |
| R4 | `route-precision` | A precision route | organisers | start and finish, turning points, secret gates, procedure turns, a flown task | draft (awaiting review) (2026-12-27; Display secrets turned on after the contest through the API, as the Update window lacks it, see site-recipes) |
| R5 | `route-anr` | An ANR corridor route | organisers | the corridor, its width, the gates, a flown task | draft (awaiting review) (2026-12-27; no website fault found) |
| R6 | `route-poker-run` | A poker run | organisers | the gates, and that a card is dealt for CROSSING a gate (not for entering an area: gate polygons are no longer used); gate widths, order, a missed gate; the cards and hands; a flown task | draft (awaiting review) (2026-12-27; card log times set to the crossings by the tool, as the site stamps them with the scoring time; five website findings, see site-recipes) |

## CIMA task types

One video per task type, each from an empty map to a flown and scored task, in the form of the two that exist.

| # | Script | Title | Status |
|---|---|---|---|
| C1 | `task2.a1` | Task 2.A1 Curve navigation with time estimation | draft (awaiting review) (2026-12-27; a pilot who cuts the curve made with the new `--paths "WP 3:cut"`; three website findings, see site-recipes) |
| C2 | `task2.a2` | Task 2.A2 Precision navigation | draft (awaiting review) (2026-12-27; a pilot 20 s late at a hidden gate but on time at the turn points, and one who misses a hidden gate; two website findings, see site-recipes) |
| C3 | `task2.a3` | Task 2.A3 Contract navigation with time controls | draft (awaiting review) (2026-12-28; re-made whole: the live map's free turn points (amber rings) with nobody selected, giving way to a pilot's declared route when selected; three pilots: 1000, 995 (MP 8 s late), 567 (TP 2 declared and not flown, V = 1); `tutorial_flights` now saves contract declarations with SP first; website finding: the pilot's declaration page misreads a sequence without SP, see site-recipes) |
| C4 | `task2.a4` | Task 2.A4 Navigation over a known circuit | draft (awaiting review) (2026-12-27; two pilots fly the same late WP 3, one with a declared time made with the new `--declare-times`; hidden gates unticked from Timing Check so they score Vh 100 as the docs say; three website findings, see site-recipes) |
| C5 | `task2.a5` | Task 2.A5 Navigation with unknown legs | done |
| C6 | `task2.a6` | Task 2.A6 Turnpoint hunt | draft (awaiting review) (2026-12-27; three pilots: 1000, 880 with CP2 25 s late, 640 with TP 3 skipped and the 250 sequence bonus lost; no flight order chapter, because the 2.A6 flight order fails; new `--targets`, `<point>:skip` and `tutorial_skip_thumbnail`; website findings, see site-recipes) |
| C7 | `task2.a7` | Task 2.A7 Circle | draft (awaiting review) (2026-12-27; three circles: 249, 159 with the radius 450 to 550 m, 0 with CM outside, made with the new `--paths "radius:450-550;beside:1200"`; no flight order chapter, because the 2.A7 flight order fails like 2.A6; results read from the penalties window, as the live map ranking ignores the circle score; website findings, see site-recipes) |
| C8 | `task2.a8` | Task 2.A8 Precision navigation Air Nav Race | draft (awaiting review) (2026-12-27; three pilots: 1000, 843 with 110 s outside the corridor, 964 with the finish 25 s late; fixed scale of 2000 points; two website findings, see site-recipes) |
| C9 | `task2.b2` | Task 2.B2 Limited fuel turnpoint hunt | draft (awaiting review) (2026-12-28; three pilots: 1000 clockwise, 1000 the other way round, 800 with a 12-minute fuel endurance (TP 3 and CP3 after it); flight order made with the new `tutorial_flight_order`, as the local Celery worker predates #908; new `--reverse-gates` for hunts, `--fuel-endurance`, `--declare-sequence`; website finding: without a declared sequence a target can never be scored, see site-recipes) |
| C10 | `task2.b3` | Task 2.B3 Duration | draft (awaiting review) (2026-12-28; landing area and both gates round the runway of Hamar Stafsberg; three pilots: 1000 (ten minutes), 600 (six), 500 (ten, landed outside the area) made with the new `--paths "airborne:6;landing:outside"`; flight order with `tutorial_flight_order`; website finding: the live map never finds a 2.B3 route and opens over London, see site-recipes) |

## For pilots

| # | Script | Title | What it shows | Status |
|---|---|---|---|---|
| P1 | `sign-up` | Sign up for a flight | finding an open task, registering your team, booking a start time, the flight order, on the website and in the app | done |
| P2 | `sign-up-declaration` | Sign up and declare your flight | the same for a task that needs a declaration (contract navigation: the points, the order and the time), and what the flight order and the live map make of it | done |

## For organisers

| # | Script | Title | What it shows | Status |
|---|---|---|---|---|
| O1 | `contest-admin` | Running a contest | the contest page: settings, visibility, who may help (permissions), the set-up checklist, several tasks in one contest, duplicating a task | done |
| O2 | `teams` | Teams and pilots | adding a team, importing a list, pilots registering themselves, aircraft and clubs | done |
| O3 | `scheduling` | Scheduling the start list | the scheduling tool: its parameters, running it, adjusting the result, Quick Add for one pilot | done |
| O4 | `batch-editing` | Changing many contestants at once | batch update (times, wind, speed), moving the whole field, clearing contestants | draft (awaiting review) (re-made 2026-12-27 after #890; airspeed is changed in the flight's own form before the batch update, see site-recipes) |
| O5 | `flight-orders` | Flight orders | the configuration, maps and photos, generating for everyone, what the pilot receives | draft (awaiting review) (2026-12-27; precision task, 1:150,000 and turning point photo pages; Broadcast shown but not pressed; the app part reuses the sign-up clip; two website findings, see site-recipes) |
| O6 | `scorecards` | Scorecards | what a scorecard is, changing values for one task, what a change does to scores already given | draft (awaiting review) (2026-12-27; precision task, the turning points' penalty per second 3 to 1: a flown pilot keeps 36 until recalculated with "Recalculate with new start time" at his own time, then 12; documentation findings, see site-recipes) |
| O7 | `contest-day` | On the day and after | test flights, the live map, recalculation, calculation delay, e-mail when pilots start and finish, results | draft (awaiting review) (2026-12-27; precision task with a 15-minute delay, test flights 0 and 54, manager e-mails switched on (none sent), three pilots 0/36/500, the 500 a whole flight two minutes late made with the new `--paths "late:120s"` and recalculated to 0 with "Recalculate with new start time"; Visibility only highlighted; two website findings, see site-recipes) |

## Order

R1, R2, R3 first (the route editor is what every other video leans on), then P1, P2, then O1 to O7, then R4 to R6 and
the remaining CIMA task types. A video is only marked done when its final render has been looked at frame by frame
and its listening review is clean.
