# Tutorial videos

A tutorial video is made from a script: a short TypeScript file (`scripts/<name>.ts`) with the clicks on the site and
the narration beside them. The tool plays the script in a headless browser and records the screen, makes the voice,
cuts the dead time, and renders an MP4 with title card, automatic zoom, cursor, highlights, captions and music. Because
the video comes from the script, a fixed sentence or click only means making the video again.

## Setup (once)

In WSL or Linux:

```
cd tutorials
npm ci
npx playwright install chromium
cp .env.example .env     # site address, page size, start location, voice (comments in the file)
npm run fetch-assets     # background music and the PDFs scripts show, from the team's private bucket (needs gcloud auth login)
```

There is no login step: the tool logs itself in as its own local account (see "The tutorial account" below) the first
time `make` or `check` finds no valid login. The development containers must be running.

Use the local site (default `http://localhost:8002`) and demo data, so no real contests or people appear and the video
looks the same every time. The page size (`TUTORIAL_WIDTH`/`TUTORIAL_HEIGHT`, 16:9) and where a new route's map opens
(`TUTORIAL_GEOLOCATION`) come from `.env`, for recording the clicks and the video alike.

## The tutorial account

`make` and `check` need a logged-in user. The tool uses its own account, `tutorials@demo.invalid` ("Ace Demo"), made
and kept in order by the site's development-only command `python manage.py tutorial_account` (it refuses to run unless
`MODE=dev`). The account is an ordinary user, not staff or superuser, so the videos show an almost empty account: it is in
the `ContestCreator` group (create routes and contests, as after "upgrade to organizer"), has a validated profile with a generated
profile picture (a pilot with goggles in the brand colours, drawn in code and saved through the site's media storage, so the top bar
shows it instead of the first letter of the e-mail address), and has personal grants for the legacy and CIMA task types. The command also prints a fresh login session; the tool turns it into
`.auth/state.json` (cookies only) when that file is missing or the site no longer accepts it, and prints one line saying
so. Who it logged in as is kept beside it (`.auth/account.json`), so that scripts can say `account.email` (see "The site's own commands"). A login that still works is never replaced. If Traccar is misconfigured on your machine the profile (Person) cannot be
created: the account and its login still work, and the command says so.

**The account as an ordinary pilot.** The account owns the seeded contests, so its contest pages show organiser tools. For a video about
what a pilot sees, `tutorial_app_flights --owner <account> --open-club-flight --as-pilot` (development only) makes "Starmoen Flying Club" public and
takes the account's rights as organiser of that contest away; the account then books the club's task like any pilot (`scripts/sign-up.ts`; the
phone recorder, `app/record-app.mjs clip fly-today`, does the same unless given `--organiser`). A run without the flag restores the organiser view.
`--task-type contract_navigation` makes the club's task a 2.A3 contract navigation task ("Saturday morning contract navigation": SP, MP, FP and five free
catalogue points TP 1 to TP 5, self-management on) instead of the precision task, so that booking it continues to the pilot's declaration page
(`scripts/sign-up-declaration.ts`; the recorder's scenario `declare-today` films it in the app as `app-declare.mp4`). A run with the other type (or without the
option) replaces the task, `--remove` and `seed_tutorial_data --reset` remove it with its route.

The command that gets the session is `TUTORIAL_LOGIN_COMMAND` in `.env` (default
`docker exec tracker_daphne python manage.py tutorial_account --json`). `npm run login -- --auto` does the login on its
own, without a browser. `TUTORIAL_AUTO_LOGIN=0` switches automatic login off.

To record as someone else, run `npm run login` (no `--auto`): a browser opens, log in as that person and close the window.
That login is kept for as long as the site accepts it; when it expires, the tool goes back to the tutorial account unless
`TUTORIAL_AUTO_LOGIN=0`.

## The short way

1. **Get a script.** Write `scripts/<name>.ts` (an AI assistant can, from a one-line brief; copy `scripts/example.ts` as
   the pattern) or record the clicks by hand ("Recording clicks by hand" below).
2. **`npm run check -- <name>`** (optional, quick): does the script still work against the site? See below.
3. **`npm run make -- <name>`**: cleans up what earlier runs left, records, makes the voice, and renders a *draft*
   (fast, half resolution) to `out/<name>.mp4`. It prints how long each stage took and what to do next.
4. **`npm run timing -- <name>`**: the timing editor at http://localhost:3100. Play the video, select a step, and
   change its hold, speed, line start, text, or add chapters, lines and overlays. Save, then `npm run make -- <name> --no-record`
   to see the change (no new recording).
5. **`npm run make -- <name> --final`**: full quality, with the stems and the DaVinci Resolve timeline.

```
npm run make -- <name> [--final] [--from "<chapter>"] [--no-record]
```

- `--final`: full-quality render with `<name>-picture.mp4`, `-voice.wav`, `-music.wav` and `-resolve.fcpxml` beside it.
- `--from "<chapter>"`: record only from that chapter on and keep the last recording up to it (see "Re-recording").
- `--no-record`: skip recording, for when only the narration or timing changed.

`make` runs the same commands as the table at the end (`record`, `narrate`, `render`) one after the other and stops at
the first one that fails. It says which stage failed, where the failure screenshot is (`public/recordings/<name>/stopped.png`,
what the page showed when the recording stopped), and the exact command to carry on. Before recording it also checks that
the site answers and that the saved login is still valid. Output is in `out/`:

| File | What |
|---|---|
| `<name>.mp4` | the video with voice, music, captions and overlays (draft: half resolution, no stems) |
| `<name>-picture.mp4`, `-voice.wav`, `-music.wav` | picture, voice and music separately, all from 0:00 (`--final`) |
| `<name>-resolve.fcpxml` | DaVinci Resolve timeline: picture, every sentence as its own clip, music, markers (`--final`) |
| `<name>.srt` | the narration as subtitles, at most two lines at a time |
| `<name>-title.txt` | the video's title for the upload (`videoTitle` in the script, otherwise the title with the series and the product's name) |
| `<name>-description.txt` | the description to paste: the script's `description` (two or three short paragraphs), its `learn` points under "What you will learn", the chapter list, the script's `links` (pages of the application and the documentation the video is about), and where to go from here |
| `<name>-chapters.txt` | the chapter list alone, in the form YouTube reads (first at 0:00, each at least ten seconds: a shorter chapter of the video joins the one before it, and the render says so) |

## Checking that the tutorials still work

```
npm run check                      # every script in scripts/
npm run check -- task2.a5 example  # only these
```

A dry replay against the current website, with no frames, no voice and no video. Each script's steps run headlessly,
narration and pauses are skipped, map steps go straight to their result (the same replay as the steps before a chapter
when a chapter is re-recorded), and a `highlight()` has to find its element. A `backend()` step really runs (later steps depend on what it makes). Per script it prints `OK`, or the first
failing step: the script line, the step's code, Playwright's error and a screenshot (`out/check/<name>-failed.png`).
The exit code is 1 if any script fails. A step that waits for something that never comes fails after 15 s
(`TUTORIAL_CHECK_TIMEOUT_MS`).

It changes the site's data like a recording does: it creates the route or task the tutorial makes, after removing what
the tutorial's `cleanUp` names. It says so when it starts. Run it against the local site only.

## Listening to a draft

```
npm run review -- <name> [--final] [--from <seconds>] [--to <seconds>] [--model <id>] [--parallel <n>] [--keep]
```

An AI assistant that makes a draft can look at frames but cannot hear it. `review` has a reviewer that can: it sends the
rendered video (`out/<name>.mp4`, or an advertisement `out/ads/<name>-<shape>.mp4`, or any path to an mp4) to Google's
`agy` command line agent, which watches and listens to it. It checks:

- what the voice really says against what the script says, line by line: heard as written, heard differently (with the
  words that differ), or not heard. The comparison is made by the tool, not by the reviewer: it asks for a blind
  transcript and compares it with the narration the render used (the recording's `say()` lines placed by the same edit as
  the render, with the timing file's text changes and `pronunciations.json`'s spoken forms, checked against `<name>.srt`).
  Case, punctuation, British/American spelling pairs (recognise/recognize) and numbers as digits or words do not count as
  differences (`SPELLING_PAIRS` in `src/shared/review.ts`);
- words, codes and names the reviewer finds pronounced wrongly ("2.A5", "SP", "NM"), and the accent of the voice
  (against what the configured Kokoro voice should sound like);
- whether the music makes the voice hard to follow;
- where words and picture do not match (said before it happens, after it is gone, or never shown);
- in an advertisement (no narration): that nothing is spoken.

**It sends the video to an outside service.** The videos contain only fictional pilots and contests; the prompt holds
nothing but the question, and the narration text is not sent at all (the reviewer transcribes blind). The reviewer
runs with its sandbox option, without permission skipping, in a temporary folder that holds nothing but the piece of
video. What it answers is treated as data and quoted in the report, never run. `npm run make` does not call it (it takes
a few minutes and uses the service), but prints the command as its last line. `TUTORIAL_REVIEW=0` in `.env` switches the
command off; `TUTORIAL_REVIEW_COMMAND` and `TUTORIAL_REVIEW_MODEL` choose another reviewer or model (see `.env.example`).
If `agy` is not installed or not logged in it says so in one line (run `agy` once to log in).

The video is cut into pieces of about 50 seconds, **each cut made in the middle of a silence between two narration lines** (the tool
knows where every line starts and ends), never inside a sentence, so no sentence is heard in two halves; an advertisement or a
video the tool has no lines for is still cut into pieces that overlap by 6 seconds. The pieces are re-encoded small (640 px, 10
frames a second; `--final`: 960 px), and reviewed one after another
(`--parallel 2` runs two at a time; it is not faster by much). Each answer is cached in `.cache/review/` by the hash of
the piece, the question and the model, so a second run after a small change pays only for the pieces that changed.
`--from`/`--to` review only that part. The exit code is 0 whenever the review ran; it is 2 when a piece could not be read
(the report says which and keeps the others' results) and 1 when it could not start.

The report is `out/<name>-review.md` (a summary with counts, then the findings in time order: the video time, what was
expected, what was heard, and the script line to change, `scripts/<name>.ts:<line>` or the timing file; then every line's
result and the whole transcript) and `out/<name>-review.json` (the same, structured). The summary is also printed.

The default model is `gemini-4-carbon-low`: it transcribed as accurately as the medium one and answers a 50-second piece in about 20 seconds (the medium model took 2 to 7 minutes a piece and timed out). The service sometimes stalls on a piece and never answers; the tool gives up after 150 seconds and tries again (up to three times), so a review of a 5-minute video takes 2 to 17 minutes depending on the stalls. In a check of 11 reported words/picture mismatches against the frames, 10 were right and 1 was wrong (it called something "never shown" that was on the screen).

**What the review is for now.** The edit places every tied line itself, so it knows how far each action is from the words that name it;
the report's "Tied lines, measured by the edit" table gives those numbers, and the reviewer is listened to only for what code cannot
know: pronunciation, accent, music over the voice, and a picture that contradicts the words. Three things changed:

- **Cuts in silences** (above), so findings near a cut ("words missing", a word heard differently) are no longer artefacts of the cut.
- **Re-check.** Every "not heard" and "heard differently" line is sent once more as a short clip centred on the line (2.5 s of the
  lines around it on each side) and reported only if it repeats, marked "confirmed on re-check"; the summary says how many were
  dropped. The first answer can still be the reviewer mishearing twice, so listen to a confirmed one before changing it.
- **Judged against the edit.** Each words-and-picture mismatch the reviewer reports is marked "agrees with the edit's own numbers"
  (the edit measured that action as that far early or late), "not supported by the edit" (the edit has the action within 0.5 s of its
  words, or the timeline has what the reviewer says is never shown at that time), or "not checkable from the edit" (an untied line,
  or a picture that is not an action).

Read it as a lead, not a verdict. Known weaknesses of the reviewer: it **cannot read small on-screen text** and invents
labels (the prompt tells it not to; reports about small text are to be ignored); its times are rough, about 1 to 2 seconds, and times written inside its notes are seconds in the piece it was sent, not in the video (the finding's own time is the video's);
"heard differently" is occasionally the reviewer mishearing, so listen to the moment before changing a line; a
word-for-word transcript of a long piece can skip or merge a short sentence; and the words/picture mismatches and
pronunciation reports are its opinion only, which is why they are marked as the reviewer's.

## Script reference

A script is `export default defineTutorial({ ... run() { ... } })`. Inside `run()` everything below is available as a
global, and also on the context argument (`async run({ page, say })`), so lines pasted from the recorder work as they are.
Every line that does something is a *step*, named `<chapter> #<n>` (`Start #<n>` before the first chapter): the timing file
refers to steps by these names.

**The tutorial** (`defineTutorial({ ... })`)

| Field | What |
|---|---|
| `title`, `subtitle`, `series`, `next` | title card, header during the video (series and title), end screen ("Next tutorial: ..."; without `next` it says "Thanks for watching"). Saved with the recording but re-read when rendering |
| `startUrl` | path the recording starts from (`/` by default) |
| `viewport: { width, height }` | the page size of this script, over `TUTORIAL_WIDTH`/`TUTORIAL_HEIGHT` (540x960: the phone layout, see "Advertisements") |
| `cleanUp: { contests, routes, navigationTasks, contest }` | what the tutorial creates, deleted by exact name through the site's API before every recording and check (and by `npm run cleanup -- <name>`), so the replay does not find two of everything. `contests` are contests the tutorial creates itself (with the form): one is deleted, with its tasks and teams, only when its name is exactly the listed one AND the logged-in tutorial account created it (`created_by` is the account's id, `tutorial_account` prints it as `userId`, and the account must be allowed to change it); a contest of that name made by anybody else stops the clean-up with an error and is never touched (contest names are unique on the site: pick a name only the tutorial uses; the rule is `src/shared/cleanup.ts`, tested in `cleanup.test.ts`). `contest` limits the search for tasks to that contest. Use names only the tutorial uses. Local site only, unless `TUTORIAL_ALLOW_CLEANUP=1`. Fictional pilots made by `tutorial_flights` need no entry: it removes its own pilots of a deleted task the next time it runs. What a recording creates stays afterwards, for you to look at |
| `captions: false` | no captions |
| `music: false` or `"brand/music/<file>.mp3"` | no background music, or another track |
| `edit: { minGapMs, keepGapMs }` | how much stillness is cut for this tutorial (stretches longer than `minGapMs`, 700, are shortened to `keepGapMs`, 250) |

**Narration and structure**

| Helper | What |
|---|---|
| `narrate(text, async () => { ...steps... }, { anchor, wait, spoken })` | a line **about an action**: the steps it is about go in the block, and the edit places voice and picture so that each action is seen as its words are spoken. `{Braces}` mark the phrase a step belongs to. See "Tying a line to its action" below. Use this for every line that announces or explains a click, a typed value, a highlight or a page |
| `say(text, { wait, spoken, aside })` | speaks a line that is **not about an action** (an introduction, what a running replay shows, a closing remark): `aside: true` says so. The next step waits for it, unless `wait: false` (then the steps happen while it is spoken; the next `say` waits). The recording only marks it, the video holds the picture where a line needs time (a moving page is slowed instead of frozen, for an aside). `spoken` changes how it sounds, not the caption. Captions show at most two lines at a time |
| `chapter(title)` | starts a phase: its name slides in at the bottom and shows in the header, and it becomes a YouTube chapter and a Resolve marker |
| `overlay(text, { title, position, durationMs, wait })` | a callout card over the page without dimming it. `position`: `"top-right"` (default), `"top-left"`, `"bottom-right"`, `"bottom-left"`, `"center"`. `\n` makes lines. `wait: true` holds the picture while it shows; `durationMs` 3500 by default |
| `highlight(target, { label, durationMs, wait })` | dims the page around an element (a locator or a CSS selector) and outlines it; `durationMs` 2500, `wait: false` carries on meanwhile |
| `pause(ms)` | keeps a still moment that would otherwise be cut, or lets a running replay play for that long. It is not for lining a line up with an action: tie the line (`narrate`) |
| `camera("wide")` / `camera("auto")` | shows the whole page (drawing on the map) until `camera("auto")` |
| `startHidden()` / `endHidden()` | the steps between are performed but cut from the video, which crossfades over the cut (setup the tutorial is not about). A `say` inside is cut with it, and warned about. As the very first statement the part starts at 0: the page the recording begins on is never seen (no crossfade), for a start page that is not fit to be seen as it loads |

**Tying a line to its action**

```ts
await narrate("Press {Connect segments}, then click {on the segment} where the pilot leaves it.", async () => {
  await page.getByRole("button", { name: "Connect segments" }).click();
  await map.click(...U1);
});
await say("An unknown leg is always one straight leg.", { aside: true });   // about no action
```

- The block's steps are the actions of the sentence. The edit finds when each is first *seen* in the recording (the click, the
  highlight or overlay, the first change of the screen) and places the line so that it is seen where the sentence says it.
- **Where in the sentence.** A `{marked phrase}` ties the block's steps, in order, to the phrases: the action is seen as the
  phrase begins (0.15 s in). Fewer marks than steps: the steps after the last mark follow it at the pace they were recorded.
  More marks than steps is an error when recording. Without marks the first step is anchored: shortly after the sentence starts
  (about a second in, at most 40 percent of it), or `anchor: "end"` (as the sentence ends), or `anchor: <ms>`. A step that is
  not a click can be tied as well (`highlight`, `overlay`, `zoomPdf`, `showPdf`, a fill); `pause()` does not count.
- **The action is seen at its click, not at its result.** A page that needs a moment after the click (a page load, a dialog opening)
  shows its result about a second later: mark the words just *before* the ones that name the result, `"{A route becomes a task} in the
  route list."` (the click as the sentence begins, the list as "the route list" is said).
- **One sentence per action** unless the phrases are far enough apart: two steps cannot be seen closer than about 2.3 s on a
  page that stands still (about 3 s on a running replay), and typing takes longer. The lint says which action is how far off;
  split the sentence where it names the second action.
- `{` `}` are not said, shown or sent to the voice; a `text` in the timing file can have its own marks.
- `wait: false` lets the steps after the block carry on while the line is said; by default they wait for it (the picture
  never moves on to the next thing while this line is still talking about this one).
- `say(text, { aside: true })`: this line is not about an action, so the lint does not warn that it overlaps none. Over a
  running replay write `say(text, { wait: false, aside: true })` and `pause(ms)` for as long as the replay should run.
- Unaffected: a script and recording without `narrate()` are edited exactly as before.
- Lint: `npm run steps -- <name> --lint` (and `render`/`make`, which print it) lists, with the script line and the video time, a
  line that overlaps no action and is not an aside; a tied action seen more than 0.5 s from its words; a line still being said
  when the next line's action is seen; a blocking line over a moving page (a frozen replay); two actions in one untied sentence;
  a line starting before the page after a hidden part has faded in. They are warnings, not failures.

**On the page**

| Helper | What |
|---|---|
| `page` | the Playwright page: paste what `npm run codegen` records. `fill()` is typed visibly, key by key |
| `nextDialog("dismiss")` | declines the next dialog (`confirm`, "leave this page?"); dialogs are accepted otherwise |
| `day(offset)` | `YYYY-MM-DD` that many days from the day it runs, so a date field is never in the past |

**The route editor's map** (`map.*`; needs `window.__routeEditorMap`; the recorder writes these)

| Helper | What |
|---|---|
| `map.view(lat, lng, zoom)` | moves the map to exactly this view |
| `map.click(lat, lng)` | clicks the map at this point, wherever it is on screen (you can edit the coordinates by hand) |
| `map.drag(path, { at, zoom })` | a pan or a dragged point: `[x, y, ms]` for each point; `at` is where on the map it started, so it starts there however the map lies |
| `map.wheel(ticks, { to })` | wheel zoom: `[x, y, deltaY, ms]` per tick; `to` is the zoom it came to, played as a zoom to there |

**The site's own commands** (`backend()`, `account`)

| Helper | What |
|---|---|
| `backend(command, args, { timeoutMs })` | runs `python manage.py <command> <args>` on the site, waits, and returns what it printed: the parsed JSON for a command run with `--json`, else the text. The prefix is `TUTORIAL_BACKEND_COMMAND` in `.env` (default `docker exec tracker_daphne python manage.py`). Arguments are passed as they are, spaces included. It really runs in `check` too, since later steps depend on what it made. A failing command stops the script with what it said. A command that takes a while (some ten seconds per pilot for `tutorial_flights`) belongs between `startHidden()` and `endHidden()`. |
| `flightOrder(taskId, contestantId, { saveTo, regenerate, timeoutMs })` | asks the site to generate the flight order of one contestant of a task the script has made (unless it is complete already; `regenerate: true` makes it again), waits for the worker (10 to 20 s: put it between `startHidden()` and `endHidden()`) and returns the path `showPdf` takes. It stops the script with the site's message when the generation fails, and after three minutes (`timeoutMs`) when it never finishes, usually because no Celery worker is running. `saveTo: "out/findings/fo.pdf"` also saves the PDF there (relative to `tutorials/`), to run `npm run pdf-grid` on it. It really runs in `check` too |
| `account.email`, `account.displayName` | the account the tool is logged in as, so no script types an e-mail address: `["--owner", account.email]`. The automatic login saves it beside the session (`.auth/account.json`); after a login by hand set `TUTORIAL_ACCOUNT_EMAIL` in `.env` |

**Aircraft, clubs and people made through the team form.** Deleting a contest (`cleanUp.contests`) removes its teams, but not the
people, aeroplanes and clubs the team form created or reused, so they would pile up in the development database. A script that
uses the form removes its own at the start (in the hidden part, before it makes them again):
`await backend("tutorial_remove_people", ["--aeroplane", "LN-ZQ1", "--club", "Lakeside Loop Flyers"])`, and `["--email", "<name>@demo.invalid"]`
for a person it made with "New" (the address must end in `@demo.invalid`, or nothing is removed). Development only (it refuses unless `DEBUG`).
It removes exactly what is named, and only when nothing uses it any more: a person without an account whose team is in no contest and on no
task (the team and crew go with them), a team on a named aeroplane that is in no contest and on no task (and its crew when no other team has
it), then the aeroplane and the club when no team has them. Anything still in use is kept and listed (`Kept:`, or `kept` with `--json`). See
`display/management/commands/tutorial_remove_people.py`, tested in `display/tests/test_tutorial_remove_people.py`. Note that on a development
machine where Traccar rejects the application's login, "New" in the team form answers "Internal Server Error" (a new person registers a
Traccar device): such a video finds people that already exist instead.

For a task the tutorial has just made, `tutorial_flights` adds fictional pilots with generated, scored flights, so the live map
has something to show:

```ts
await startHidden();
const flown = await backend("tutorial_flights", ["--owner", account.email, "--task", "My task", "--contest", "Starmoen Training Day", "--flights", "2", "--json"]);
await endHidden();
await page.goto(flown.replay_path + "&speed=8");        // the live map in replay, from the first take-off
// flown.contestants[0].flight_order_path: where its flight order is downloaded once generated: `await flightOrder(flown.task.id, flown.contestants[0].id)` generates it and returns that path
```

It works for any task type the synthetic flight generator supports, replaces the pilots it made for that task when run again
(and removes those of deleted tasks), and touches nothing it did not make: see `python manage.py tutorial_flights --help`
and `display/services/tutorial_flights.py`. Its flights are in the past, from 15 minutes after the task's start: make the task
start early enough for them to be over (`day(0)` at 06:00, as `task2.a5.ts` does).

- **Names and pictures.** The pilots are playful, obviously made-up characters ("Ace Demo" first in `tutorial_flights`, who is the account's own name,
  then "Chuck the Pilot", "Wanda Windsock", "Captain Crosswind", ...: `PILOT_NAMES` in `display/services/tutorial_seed.py`; the demonstration contest's field of `seed_tutorial_data` has "Skipper Slipstream" first instead, `DEMONSTRATION_PILOT_NAMES`, so that no ranking there shows the logged-in account's name; at most
  18 characters so that the map label and the side panel do not cut them) and each has a generated profile picture (a pilot with
  goggles, a colour of their own), which the live map's follow bar shows for the followed contestant. The commands recognise their
  own objects by e-mail address (`@demo.invalid`) and aeroplane registration, never by name.
- **A busy field.** `--spacing-seconds MIN[-MAX]` (both commands) sets the seconds between take-offs (default 3, 4 or 5 minutes; at
  least 5, below which the aircraft lie on top of each other on the map). Close take-offs (`"30-60"`) put most of the field in the
  air from early in the replay. The `--json` result has `busy_window` (`start`, `end` as UTC times, `seconds`, `airborne`: from the
  take-off of the next-to-last pilot to the landing of the first) and `replay_path_busy`, the replay address with `&time=<start>`:
  the live map reads `?time=<ISO time>` as where the replay clock starts (and `&speed=<whole number>`), so
  `await page.goto(flown.replay_path_busy + "&speed=8")` begins with the field in the air. `busy_window` is `null` when the
  take-offs are so far apart that the first pilot has landed before most have started.
- **Imperfect flights.** `--recipe` gives errors by task family, the same ones the website's test flights offer
  (`display/services/test_flights.py`): late or early at the gates with a time, a missed gate or a declared point not flown
  (gate-timed, contract 2.A3, the hunts 2.A6 and 2.B2), a radius that varies or a circle beside the centre (2.A7), a short airborne
  time or a landing outside the area (2.B3), gates left out (poker run). The `deviations` of each contestant in the JSON say what
  was done. The landing task has no errors to choose. Where scores are relative (everything but the precision tasks) the
  best pilot has 1000 and the others follow.
- **A flight that leaves the corridor.** `--recipe wide` makes the first pilot perfect and every other pilot fly to the side of one gate
  (`--wide-gate "WP 3"`, the name the route's gate has; `--wide-metres 600`, 700 by default): outside the corridor of an ANR task, or of
  an Air Sports Race or Challenge task where that gate is narrow, inside it where the gate is wide enough. Without `--wide-gate` the seed
  chooses one of the gates between the first and the last. `--wide-gate` and `--wide-metres` only apply to the gate-timed task types; the other
  families give the later pilots their worst error instead.
- **A flight through, beside or round a zone.** `--recipe paths --paths "WP 2:700;WP 3:-700;WP 4:-900"` makes the first pilot perfect and
  gives every later pilot one path (the paths in turn when there are more pilots): lateral offsets at gates, `<gate>:<metres>`, joined by `,`
  inside a path and by `;` between pilots, positive to the right of the gate. No other error is added. The generator moves the gate, and the
  point flown on past a sharp turn, perpendicular to the incoming leg and flies straight lines between the moved points, so check where a path
  really goes (pull the track from `ContestantReceivedPosition`) before drawing a zone for it; `scripts/zones.ts` and the zones section of
  `.claude/skills/make-video/references/site-recipes.md` have the paths and the zones that fit. Only gate-timed task types. A gate may be any
  named point of the route, timed or not (since 2026-12-27): an ANR corridor's turning points have no time, and `scripts/route-anr.ts` flies
  `"WP 2:-420;WP 3:-700"` to leave its corridor for 20 s and for two minutes.
  Two more kinds of item (since 2026-12-27): `<gate>:<seconds>s` makes the pilot that many seconds late at the gate (negative: early),
  and `<gate>:cut` flies the curved leg that ends at the gate as a straight line from the waypoint where it begins, leaving out the
  curve and the hidden gates on it. `scripts/task2.a1.ts` flies `"WP 2:14s;WP 3:cut"`: one pilot 14 s late, one who cuts the curve.
  A third (since 2026-12-27, gate-timed tasks): `late:<seconds>s` flies the pilot's whole flight that many seconds later than planned,
  every gate alike, as a pilot held before take-off (a late finish alone does not fit: the lead-out after FP is only 60 s). Scored
  against the planned start, every gate is late; "Recalculate with new start time" with the start moved by as much puts the flight on
  time. `scripts/contest-day.ts` flies `"WP 2:14s;late:120s"`: 0, 36 and 500 points, the last 0 after the recalculation.
- **A declared time** (since 2026-12-27): `--declare-times "3:WP 3:40s"` makes the third pilot made declare, before flying, a time at WP 3
  40 s after the calculated one (`<place>:<gate>:<seconds>s[,<gate>:<seconds>s]`, pilots separated by `;`), saved as the pilot's
  declaration page saves it (minutes and seconds after the start point), and the pilot then flies to it. For 2.A4 (where the
  declaration is optional and a declared time replaces the calculated one at that point only) and 2.A1/2.A2 (the other points get
  their calculated times). `scripts/task2.a4.ts` flies `--recipe paths --paths "WP 3:40s;WP 3:0s" --declare-times "3:WP 3:40s"`: two
  pilots with the same late turn point, one with a declaration and one without.
- **Hunts and contracts** (2.A6, 2.A3; since 2026-12-27): `--recipe paths` also works for them. Each later pilot's path holds
  `<point>:<seconds>s` (late at a compulsory point) or `<point>:skip` (a declared target left out); for example
  `--paths "CP2:25s;TP 3:skip"`. `--targets "TP 1,TP 2,TP 3"` makes every pilot declare and fly those catalogue points (by default the
  generator picks some at random). `scripts/task2.a6.ts` uses both: 1000, 880 (CP2 25 s late) and 640 (TP 3 and the sequence bonus lost).
  For the hunts (since 2026-12-28) `--reverse-gates <places>` makes those pilots declare and fly the round of compulsory points the other
  way, `--fuel-endurance "3:12"` (2.B2) makes the third pilot declare a fuel endurance of 12 minutes (every gate crossed after it, counted
  from take-off, costs the fuel deadline penalty), and `--declare-sequence` (2.B2) makes every pilot declare the sequence it flies. Use the
  last in 2.B2: without a declared sequence the site lays each target's gate line along its own list of points, and a target whose line
  lies along the track is never scored (finding 2026-12-28). `scripts/task2.b2.ts` flies `--recipe clean --targets "TP 1,TP 2,TP 3"
  --declare-sequence --reverse-gates 2 --fuel-endurance 3:12`: 1000, 1000 (the other way round) and 800 (TP 3 and CP3 after the endurance).
  For contract navigation (since 2026-12-28) every pilot's declaration is saved again with SP first in its sequence, as the pilot's
  declaration page saves it (`declare_start_point_first`): the generator saves it without SP, and the pilot's page then shows the points
  before MP as left out and those after MP before it (finding 2026-12-28); the scores do not change. `scripts/task2.a3.ts` flies
  `--recipe paths --paths "MP:8s;TP 2:skip" --targets "TP 1,TP 2,TP 4"`: 1000, 995 (MP 8 s late) and 567 (TP 2 declared and not flown).
- **The circle** (2.A7; since 2026-12-27): `--recipe paths` takes `radius:<Rmin>-<Rmax>` (the radius varies between them over every
  turn) and `beside:<metres>` (the circle flown round a point that far beyond CM along the run in; CM is outside it when that is more
  than the radius). `scripts/task2.a7.ts` flies `--paths "radius:450-550;beside:1200"`: 249 (a perfect 500 m circle, Rmin 499 on the
  one-second samples), 159 and 0 (CM outside the circle, 100%).
- **The duration task** (2.B3; since 2026-12-28): `--recipe paths` takes `airborne:<minutes>` (the pilot stays in the air that
  many minutes; the perfect first pilot flies the generator's ten) and `landing:outside` (the aircraft comes to rest beyond the landing
  area, which costs the landing outside the area penalty). `scripts/task2.b3.ts` flies `--paths "airborne:6;landing:outside"`: 1000
  (ten minutes), 600 (six) and 500 (ten, landed outside: 50%).
- **A route without a route path** (2.A6, 2.B2, 2.A7, 2.B3): saving it queues a thumbnail that fetches map tiles for the whole world and
  blocks the only local Celery worker (flight orders included) for good (finding 2026-12-27). Right after Save Route, run
  `backend("tutorial_skip_thumbnail", ["--owner", account.email, "--route", ROUTE])` in a hidden part: it kills that thumbnail task
  (development only).
- **A Celery worker older than the code** (development): the worker's main process imports the site once and forks every task process
  from it, so it keeps making flight orders (and route thumbnails) with the code it was started with until its container is restarted.
  `backend("tutorial_flight_order", ["--owner", account.email, "--contestant", String(id), "--json"])`, run hidden before `flightOrder()`,
  makes the flight order in the command's own process with the code on disk and stores it where the site keeps it, so `flightOrder()`
  finds it complete (development only; `scripts/task2.b2.ts` uses it, since the worker of 2026-12-28 predated the hunt flight orders of #908).
- **Procedure turns.** Every pilot of a gate-timed task flies the procedure turns its route asks for (a turn of 90 degrees or more at a
  turning point, in a task whose scorecard uses procedure turns, such as FAI Precision 2020): on past the gate, the long way round, and
  back across it onto the next leg. Until 2026-12-27 they flew straight on and every pilot got the missed procedure turn's 200 points.
  `--skip-procedure-turns 3` (places among the pilots made, 1 = the first, several with `,`) makes those pilots fly straight on, which
  the task scores as a missed procedure turn; it combines with any recipe. `scripts/route-precision.ts` uses it.

- **A poker run** (since 2026-12-27): `--skip-gates "2:WP 3"` makes the second pilot made leave WP 3 out (`<place>:<gate>[,<gate>]`, pilots
  separated by `;`; the flight passes outside the gate's circle, straight on when the line to the next gate already does, else with a
  detour 100 m beyond the circle), `--reverse-gates 3` makes the third pilot fly the gates from the last to the first (the perfect path
  flown backwards). Use them with `--recipe clean`, so that no other gate is left out. The cards are dealt from `--seed`, so the same
  command deals the same hands. Each card's log entry gets the time of its crossing: the site stamps a card with the time it was scored,
  which for a flight scored afterwards (these, an uploaded GPX track, a recalculation) leaves the replay without a single card dealt
  during the flight (a fault of the site, reported 2026-12-27). `scripts/route-poker-run.ts` uses all of it.

**Video clips** (`showClip`, a file of `public/media/`: a phone recording cut with `app/cut-clip.mjs`, which can cut several recordings into one file)

| Helper | What |
|---|---|
| `showClip(file, { from, seconds, frame, taps, says })` | plays the clip in the video for a fixed stretch, over the page (which stands still behind it): `frame: "phone"` draws a portrait recording as a phone in the middle of the frame on the brand background (the bezel and the tap rings are those of the advertisements' video scene), otherwise the picture is shown whole. `from`: where in the file it starts (seconds, 0); `seconds`: how long (to the end of the file); more than the file has is an error. Rings are drawn at the touches of `<name>.taps.json` beside the file (`{ taps: [{ t, x, y }] }`, seconds of the FILE, x and y fractions), or `taps`; keep 0.8 s before and 0.4 s after each (a warning otherwise). `says: [{ at, text }]` are narration lines said at moments of the clip (`at` seconds into it): asides that are not waited for, so each must end before the next and before the clip does. A line said before the clip is finished first (as for `showPdf`). The stretch is kept whole by the edit (the still-gap cutting leaves it); lint reports `clip-length` (a line that was waited for made it longer than asked) and `clip-overrun` (a line still said when the clip ends). In `check` it only validates the file, the stretch and the taps. Put the page behind it in a state fit to be seen for a moment (a PDF page, a task page) |

**PDFs** (the headless browser has no PDF viewer; `showPdf` draws the pages with pdf.js)

| Helper | What |
|---|---|
| `showPdf(source, { width, pages })` | shows a file (relative to `tutorials/`, such as `pdfs/flight-order-2a3.pdf`) or a path on the site, fetched logged in. `width`: share of the window a page takes (0.7), or `"page"` for each page whole; `pages: [2]` only those. Go back with `page.goto(...)` |
| `zoomPdf(n, { y, height, x, width }, { durationMs })` | zooms shown page `n` to the window's full width with the band `y .. y + height` in the middle; `x`/`width` pick the part that fills the width (the map without the page margins). 1.8 s by default |
| `pdfPage(n)` | page `n` as a locator, to scroll to or `highlight` |
| `pdfRegion(n, { x, y, width, height })` | an area of page `n` as a locator (fractions of the page from its top left) |

Fractions are read from `npm run pdf-grid -- <file.pdf>`, which writes each page with a labelled 10% grid to `out/`. A
flight order from the site is `/display/navigationtask/<task>/downloadflightorders/?contestant_pks=<one contestant>`
(exactly one: several give a zip) and only works for a task that already exists, not one the tutorial creates.

**Writing a script that stays working**

- Pick elements by a name or text only they have. The recorder warns about steps that pick by position (`.nth()`,
  `.first()`, `.last()`): another match before it, on a later day, changes which one is used. A button that is one of many
  alike (the "Create task" of each route) is better found as the button in the card with that route's name.
- Name what the tutorial creates in `cleanUp`; a "strict mode violation" means something was left behind.
- Say why as well as what, in short sentences. Tie every line about an action with `narrate()` (one sentence per action unless
  the phrases are far enough apart), and mark the others `aside: true`. Never hand-tune `delayMs` or add a `pause()` to line a
  line up with its click: run `npm run steps -- <name> --lint` and split or tie what it reports.
- A word the voice gets wrong goes in `pronunciations.json` (below), not in the line.

## Less common roads

### Recording clicks by hand

`npm run codegen -- <name> [startPath]` opens the site in a browser (on Windows: see the Windows section) and writes your
clicks live to `recorded/<name>.js`. When you close the browser, `scripts/<name>.ts` is created from them if it does
not exist yet; otherwise paste the steps into `run()`. Fill in title and subtitle. Zooming and panning on the route
editor's map are recorded exactly, as `map.*` lines; typed text, dialogs, and dates (as `day(n)`) are handled.
`--paused` starts without recording (set the page up by hand, F10 starts).
`npm run login` (or the first `codegen`) saves the login; without one, `make`/`check` log in as the tutorial account.

A small bar at the bottom left of the browser shows the hotkeys. Each works as `Ctrl+Shift+F<n>`, `Ctrl+Shift+<n>`
(`F10`: `Ctrl+Shift+0`), or plain `F<n>`:

| Key | Does | Writes |
|---|---|---|
| F7 | overlay card: heading, position, text, optional narration | `overlay("...", { title, position })` |
| F8 | new phase: name and the narration spoken during it | `chapter("...")` and `say("...", { wait: false })` (a commented `say` if left empty) |
| F9 | start/end hiding: what you do between is performed but cut from the video (a red badge shows) | `startHidden()` ... `endHidden()` |
| F10 | pause/resume recording (F7 and F8 work while paused: they apply from where you resume) | nothing |

### Single-pass live recording

For tasks that download a lot or must not run twice (the background map generator): `npm run live -- <name>` records the
frames and `public/recordings/<name>/timeline.json` while you click once (frame capture pauses while the F7/F8 dialogs are
open). Skip `record`: go to `npm run timing -- <name>` and `npm run make -- <name> --no-record`. To get past a long download,
hide it with F9 (the video crossfades over it) or set the step's speed to 4 in the timing editor; still stretches are cut anyway.
It does not replay: a live recording cannot be checked or re-recorded except by doing it again.

### Re-recording one chapter

- **Script is fine, recording failed or the script changed from a chapter on:** `npm run make -- <name> --from "<chapter>"`
  (or `npm run record -- <name> --from "<chapter>"`). The steps before it are played as when recording but not kept,
  to bring the site to where the chapter starts; the recording keeps its earlier part. It requires the steps before the
  chapter to be those of the last recording (it checks, and says so if not: record the whole tutorial). A stopped
  recording's `make` message gives this command with the chapter it stopped in.
- **The clicks of a chapter changed:** `npm run codegen -- <name> --chapter "<title>"` replays the steps before the
  chapter quickly (no narration; map steps go straight to their result), then records the chapter's clicks into
  `recorded/<name>.chapter.js`. `npm run replace-chapter -- <name> "<title>"` puts them into the script, keeping the
  `chapter(...)` line and the narration after it (the old script goes to `.bak`). Then `--from "<title>"`. The timing editor
  has both as buttons on each chapter ("redo clicks", "record from here"). Run `npm run cleanup -- <name>` first if the
  steps before the chapter create things.

### The timing editor and the timing file

`npm run timing -- <name>` (`--port` for another): the video beside the steps. Hold, speed (up to a later step), line
start, whether the next step waits, text, overlay settings; "New chapter here", "New line here", "New overlay here" add
them without recording again; "Write into the script" turns added ones into `chapter()`, `say()`, `overlay()` lines
(old script to `.bak`); "Make voice" makes changed lines; "Record all", "record from here" and "redo clicks" record again.
Save writes `scripts/<name>.timing.ts` (comments are not kept, the old one goes to `.bak`). You can edit it by hand;
`npm run steps -- <name>` lists the step names with their times, and `npm run studio` (Remotion Studio, http://localhost:3000,
step names at the top left of the picture) scrubs through the recordings.

```ts
export default defineTiming({
  edit: { minGapMs: 700, keepGapMs: 250 },                  // how still stretches are cut
  steps: {
    "Backbone creation #3": { speed: 2, until: "Backbone creation #12" },  // twice as fast up to that step (below 1: slower)
    "Backbone creation #12": { holdMs: 1500 },              // 1.5 s more still picture before the step (negative: less)
    "Select waypoint #1": { delayMs: -500, wait: true, text: "A better line." },  // a say() step: start, wait, other text
    "Flight order #1": { afterLine: true },                 // wait for the line before (showPdf does by default)
    "Select waypoint #2": { position: "bottom-right", title: "Tip", durationMs: 4000 },  // an overlay() step
  },
  chapters: [{ at: "Start #14", title: "Placing the points" }],
  lines: [{ at: "Start #14", text: "Now click on the map." }],
  overlays: [{ at: "Start #14", title: "Tip", text: "Click to place each waypoint", position: "top-right" }],
});
```

A line tied to its action (`narrate()`) needs no `delayMs`: the edit places it from the recording. A `delayMs` on one is
applied as an offset on top of the tie (the line starts that much later than the tie puts it, so the action falls that much
earlier in the sentence), is shown in the timing editor as "Nudge the tie", and is reported by the lint (`nudged-tie`) so that it
never fights the tie unseen.

The timing file is in git and kept when recording again, as the steps keep their names as long as the chapter's own lines
stay the same. If a line in a chapter is added or removed, the names after it move, and `steps`, the render and Studio warn
about names that no longer exist. A changed `text` is only a caption until the voice is made (`npm run narrate -- <name>`,
"Make voice", or `make`).

### Narration for camera footage and the DaVinci Resolve export

For a video made elsewhere (phone, camera footage): write the sentences one per line in a text file (`# Chapter: <title>` or
`## <title>` marks a chapter, `[pause 1.5s]` or `[pause 800ms]` adds silence, other `#` lines are skipped) and run
`npm run voice -- briefing.txt [folder]`. It writes `01.wav`, `02.wav`, ..., `combined.wav` (0.6 s between lines),
`subtitles.srt`, `resolve.fcpxml` (a timeline with every clip and chapter marker) and `index.txt` into `out/<name>-voice/`
or the folder.

For a tutorial video: `npm run make -- <name> --final`, then in DaVinci Resolve *File → Import → Timeline...* and choose
`out/<name>-resolve.fcpxml`. Video 1 has the picture, Audio 1 every sentence as its own labelled clip, Audio 2 the music,
and chapters and overlays are markers, so you can split at a chapter and insert camera footage. To style or cut the
subtitles yourself, `npm run render -- <name> --clean-picture` renders `<name>-picture.mp4` without burned-in captions
to use with `<name>.srt`. `npm run render -- <name> --no-captions` leaves the captions out of `<name>.mp4`.

### Voice, pronunciation and music

`TTS_PROVIDER` in `.env`: `kokoro` (default; local, free, ~90 MB model downloaded on first use; `TTS_VOICE` such as
`af_heart`, `af_bella`, `am_michael`, `bf_emma`, `bm_george`), `openai` (`gpt-4o-mini-tts`, tone from `TTS_INSTRUCTIONS`,
needs `OPENAI_API_KEY`) or `elevenlabs` (needs `ELEVENLABS_API_KEY`, `TTS_VOICE` is a voice id). `TTS_SPEED` is the rate.
Lines are cached in `.cache/` by provider, voice and text: only new or changed lines are made.

Words said wrong go in `pronunciations.json`, spelled the way they should sound: `"2.A3": "two point eh three"` (a lone "A"
is read as the word "a": write "eh"). Captions keep the written form. Changing the voice or a pronunciation needs no new
recording: `make --no-record`, or `npm run narrate -- <name>` to hear it in Studio.

The same background track is on every video, set in `brand.music` (`src/remotion/brand.ts`): full level on the title and
end screens, low between lines, about 17 dB below the voice under the narration (`brand.music.levels`). It is not in git
(the licence covers using it in the videos, not passing it on): `npm run fetch-assets` downloads it from the team's bucket.
A new track is levelled once with `npm run music -- "public/brand/music/<track>.mp3"`, which writes `<track>.levelled.mp3`
and prints the command that uploads both files to the bucket. A script can use another levelled file with `music: "brand/music/<file>.mp3"`.

### Where to change what

| Change | Where | Then |
|---|---|---|
| clicks, lines, overlays, highlights, pauses, chapters, hidden parts, `cleanUp`, title/series/next, captions, music | `scripts/<name>.ts` | `make` (title, series, subtitle and next are re-read when rendering) |
| speed, holds, line start and text, added chapters/lines/overlays | timing editor or `scripts/<name>.timing.ts` | `make --no-record` |
| how much stillness is cut, for all tutorials | `DEFAULT_EDIT` in `src/shared/timeline.ts` | `make --no-record` |
| pause before/after each step | `STEP_LEAD_MS`, `STEP_PAUSE_AFTER_MS` in `src/shared/edit.ts` | `make` |
| where in a sentence a tied action is seen, the tolerance, how far a stretch is sped up or slowed to meet it | `TIE_*`, `AFTER_HIDDEN_LINE_MS` in `src/shared/edit.ts` | `make --no-record` |
| camera zoom behaviour | `CAMERA` in `src/shared/camera.ts` | `make --no-record` |
| logo, colours, end screen links, music file and levels | `src/remotion/brand.ts` | `make --no-record` |
| font and background, title/end layout, cursor, highlights, captions | `src/remotion/theme.ts`, `TutorialVideo.tsx`, `Screen.tsx` | `make --no-record` |
| caption line length | `CAPTION_LINE_CHARS` in `src/shared/captions.ts` | `make --no-record` |
| site address, page size, start location | `.env` (also record the clicks again) | `make` |

### How narration and picture are kept in step

The voice says the script's words and the captions follow the voice; which action a sentence is about is only known where a
line sits among the steps, so a line about an action is written with its steps, `narrate(text, block)`, and the **edit**
(`src/shared/edit.ts`, a pure function of the recording, the voice and the timing file) does the alignment from the recorded times,
never by guessing delays while recording:

1. **What is recorded.** Each step has `begin` (entered), `t` (after the page stood still and the camera's lead, the action about
   to run) and `end`; the `narrate()` line records the steps of its block and the marked phrases. Old recordings without these
   still render exactly as before.
2. **The voice's own timing.** Voice lengths are known; word times are not given by any provider here (kokoro's model returns
   only the waveform, OpenAI's speech endpoint only audio), so they are estimated at `npm run narrate` (`src/shared/word-times.ts`):
   each word weighs its phonemes (espeak, the phonemizer kokoro itself uses), a comma or full stop after a word is a pause of a
   few phonemes, the speech is shared out between where it starts and ends in the file, and pauses found in the audio are
   matched to the punctuation they belong to and fix the words after them exactly. See "Accuracy" below.
3. **The alignment.** A tied line starts where the first action's place in the sentence puts it (never before the line before
   it has ended, and not before its own step). The picture is made to show each action there: if it would come early, a stretch
   before it is played faster (up to 6 times: the wait for a page that never stands still is the usual cause); if it would come
   late, a moving page (a running replay) is played slower, down to half speed over up to 4 s, and only a still page is held (just before the action, where the screen has settled, so a dialog that opens late is on it). The
   voice is never changed in speed. The dead-time cutter has already run, and the alignment is measured on its result, so it cannot
   break it. Two actions in one line are each placed at their phrase, and when two steps cannot be seen as far apart as their
   phrases, the sentence is placed between them. The steps after the block wait for the line to be said; a tied line, and an
   aside, right after a hidden part start 0.6 s after the page has faded in; and a line right before a hidden part is finished
   before the picture jumps over it.
4. **What is reported.** The edit keeps for every tied action where it is seen and where the words say it, and
   `npm run steps -- <name> --lint` and the review report those numbers. Tolerance: an action within 0.5 s of its phrase counts as in step
   (frames are 33 ms; the rest is the estimate of the word's time).

**Accuracy of word times** (kokoro `af_heart`; the 66 distinct narration lines of the 2.A5 and 2.A3 tutorials; the measuring script
is not part of the tool). No provider gives word times and there is no speech recogniser here, so there is no true reference, only
two checks:

- *At pauses* (a hold-out): the voice stops at commas and full stops, and the end of that silence is when the next word starts,
  known exactly. Estimating without the audio's pauses (phonemes and punctuation only) the start of the word after a pause was off by
  154 ms on average (median 115, 90th percentile 321, worst 544; 63 pauses in 35 lines); by characters instead of phonemes 223 ms
  (median 185, 90th percentile 512, worst 747). The estimate used for a line does use the pauses, so the words after one are exact.
- *Inside a clause*: the end of word k estimated in the whole line, against the same first k words said on their own (62 words in
  20 lines; the prefix has its own phrase-final lengthening, so this is rough): 183 ms on average (median 162, 90th percentile 399,
  worst 571), the estimate 149 ms late on average; by characters 194 ms. Phonemes do not beat characters inside a clause.

So a phrase that starts after a comma or a full stop is placed to the frame, and one in the middle of a clause to within about
0.2 s typically and 0.4 s at worst but one in ten, which is why the tolerance is 0.5 s. Word times from the provider (ElevenLabs
has them, with character alignment, from another endpoint that is not used here) would replace the estimate; the edit only reads
`marks` from `voice.json`.

### How it works

`record` (`src/runner/record.ts`) plays the script in headless Chromium at twice the resolution and stores a sharp JPEG of
every screen change plus where each click and keystroke lands. Before each step it waits for the page to be still and holds
it while the camera moves; after each step it pauses 0.9 s. `render` (`src/runner/render.ts`, Remotion components in
`src/remotion/`) cuts stretches where nothing happens, applies the timing file, fits the narration in (a line starts at its
`say()` once the previous has been said; the picture is held where a line needs time), and draws the camera, cursor, highlights,
chapters, captions, voice and music. Rendering never touches the site again. `cleanup` (`src/runner/cleanup.ts`) deletes a
tutorial's `cleanUp` routes and tasks through the API, logged in with `.auth/state.json`.

## Advertisements

A short video for social media (15 to 30 s, music, no narration) made from the same recordings (and, with `video` scenes, other footage), in three shapes from one
definition: `ads/<name>.ts`. Record the footage first with `npm run record` (a script that opens the page and lets
something happen; `scripts/ad-sample-live-map.ts` is the pattern: it finds the demonstration contest by name through the
site's API, hides the loading, and `pause()`s while the live map replays, which keeps those seconds). Then:

```ts
import { defineAd } from "../src/shared/ad";

export default defineAd({
  scenes: [
    { kind: "text", lines: ["Every gate.", "Every second."], accent: true },            // hook, 2.4 s
    {
      kind: "clip",
      recording: "ad-sample-live-map-phone",                       // phone page: native for vertical
      recordingFor: { wide: "ad-sample-live-map" },                // another recording in some shapes
      at: { chapter: "Replay" },                                   // or { steps: ["Replay #1", "Replay #4"] } or { seconds: [9, 21] }
      seconds: 5,                                                  // default: the stretch's length / speed
      speed: 1,
      text: "Follow the whole field live",                         // or { text, position: "top" | "bottom" }
      focus: {                                                     // framing per shape, see below
        square: [{ x: 0, y: 0.1, width: 1, height: 0.85 }, { x: 0.1, y: 0.25, width: 0.8, height: 0.5 }],  // push-in
        wide: { x: 0.18, y: 0.05, width: 0.8, height: 0.9 },
      },
    },
    { kind: "text", lines: ["Scored as", "they land."], sub: "Live results for air sports", seconds: 2.2 },
    { kind: "end", line: "Watch your next contest live." },  // wordmark, line, and airsports.no (brand.site) under it
  ],
  // music: false | "brand/music/<file>.mp3" (the brand's track at full level, faded in and out by default)
  // transitionMs: 280 (a scene's transition: "cut" instead of the default "fade" makes a hard cut into it)
});
```

**A video from elsewhere** (`kind: "video"`): generated footage, a phone recording, any MP4. The file lives in
`public/media/` (committed to git, unlike `out/` and `public/recordings/`: an ad cannot be rendered by someone else without its
source clips, so keep them small, a few MB; strip the sound with `ffmpeg -an -c:v copy`). Rendered with Remotion's
`OffthreadVideo` (frame-exact in a render), muted unless `audio` is given.

```ts
{ kind: "video", file: "app-live-timer.mp4", from: 6.2, speed: 1.2, seconds: 4.5,   // a stretch of the file
  text: "Your phone is the stopwatch.",
  frame: "phone",                       // a portrait phone recording shown as a phone, on the brand background
  focus: { wide: { x: 0, y: 0.1, width: 1, height: 0.5 } },   // like a clip: fractions of the VIDEO's picture, or two for a move
  audio: true,                          // keep the clip's sound under the music (true: half level, or a volume 0 to 1)
  override: { vertical: { file: "teaser-lake-vertical.mp4", from: 3.4 } } }   // another file, start, speed, frame or focus in a shape
```

`seconds` defaults to what is left of the file after `from`, and more than the file has is an error (a clip would freeze; a fade
into the scene plays under the fade and needs footage too). The phone frame sits nearly the height of the vertical shape
with the text above it, and to the right of the text in square and wide; the screen has a thin bezel, rounded
corners and a soft shadow, no brand and no notch. Without `frame` or `focus` a picture whose proportions differ from the shape's
shows its middle (`--check` warns). A clip or video can also give `textFor: { wide: { text, position, side: "right" } }` to place
its text differently in a shape (`side` keeps the text to one half of the frame, for a subject on the other half).
`ads/pilot-teaser.ts` uses all of it.

**Showing taps on a phone recording** (`taps: [{ t, x, y }, ...]` on a `video` scene, also in `override`): a ring closes in on the spot for 0.55 s and a
filled touch with a ripple fades for 0.55 s from the moment of the tap, in a brand-red ring with a white edge, in every shape and following a `focus`
(`t` is seconds of the FILE, so it stays right whatever `from` and `speed` are; `x`, `y` are fractions of the picture). Without it nobody can see what the
pilot touched. `record-app.mjs` logs every tap it makes (`out/app/<clip>.taps.json`, on the script's clock); `node app/cut-clip.mjs app/cuts/<spec>.json`
cuts a recording down to the stretches that tell the story (hard cuts, optionally with a part of the picture covered, for a list that must not be
seen), moves the taps into the cut's time (`+0.2 s`: the touch lands a little after the log) and writes `public/media/<clip>.taps.json` to paste into
the ad. Keep each tapped stretch about 0.8 s before the tap and 0.4 s after (`--check` warns). In wide and square the FIRST `focus` rectangle of a
phone scene crops the screen and gives the phone's box that shape (a magnified part of the screen: the app's text is readable); in square a cropped
screen goes below the text. `textFor` also works on `video` scenes. A real document lying on a table (a flight order page) with a push-in:
`node app/paper-clip.mjs out/<file>-page-4.png fly-flightorder` (pages from `npm run pdf-pages -- <file.pdf> 3`).

**Every video points to airsports.** The closing (`end`) scene shows the web address `brand.site` from
`src/remotion/brand.ts` (`airsports.no`, the public site with the documentation and tutorials, rather than
`app.airsports.no`, the application) under its line, and the end screen of a tutorial builds its links from the same
constant. Give the scene a `sub` only to point somewhere else (`sub: "airsports.no/tutorials"`). `npm run ad -- <name>
--check` warns when an ad has no `end` scene, or when it is not the last.

A clip uses the recording's dead-time cutting, so a stretch given by chapter or steps is as long as it is in the
tutorial video (without the narration); the click holds, cursor, ripples and highlights are kept, the header, chapter
banners and captions are not. The scenes' lengths add up to the ad's length (a fade overlaps, it does not add).

**Shapes** (all 30 fps, font Inter, brand colours and the same music): `vertical` 1080x1920, `square` 1080x1080, `wide`
1920x1080. Text sizes are set per shape (`adLayout` in `src/shared/ad.ts`: hook line 124/112/140 px, clip text and closing
line 92/84/92 px, small line 46/42/46 px) and everything sits inside a safe area:

| Shape | Top | Bottom | Sides |
|---|---|---|---|
| vertical | 14% (269 px) | 20% (384 px) | 72 px |
| square | 72 px | 72 px | 72 px |
| wide | 72 px | 72 px | 96 px |

The footage itself runs to the edge, behind the apps' interface; only text and the logo keep to the safe area, and clip
text has a dark band at its edge to read on any map.

**Framing a 16:9 recording in other shapes.** Two ways, and one can be mixed with the other per shape:

- *A focus rectangle* (`focus: { vertical, square, wide }`): fractions of the page (or CSS pixels with `px: true`) that the
  frame crops to; two rectangles in an array make a slow eased push-in or pan over the scene, which makes a still map feel
  alive. The frame is the smallest area of the shape's proportions that contains the rectangle (a wide rectangle gets
  more height, it is not cut). Without a focus the whole page is used, which in vertical and square means its middle
  (`--check` warns). A focus is fixed: it does not follow an aircraft. Good for a map or a panel that stays put; text is
  magnified with the crop, and a crop under about 700 px of page width is blurry.
- *A recording at another page size*: `viewport: { width: 540, height: 960 }` in `defineTutorial` records the site's
  phone layout, which is what pilots see, and is the natural source for `vertical` (no cropping, nothing small). Use
  `recordingFor` to cut `wide` from a normal recording. A phone page in `wide` is a blurry strip. Use a focus when the
  wide page has the better content and a phone recording when what matters is how the site looks on the phone.

A script with its own `viewport` also renders as a tutorial: the page is a narrow window in the middle of the frame. It is
recorded and checked at that size (`record`, `check`); `codegen` opens at `.env`'s page size, so set `TUTORIAL_WIDTH` and
`TUTORIAL_HEIGHT` there for the time of recording clicks by hand.

```
npm run ad -- <name> [--shape vertical|square|wide|all] [--draft] [--check]
```

Renders `out/ads/<name>-<shape>.mp4` (all three by default; `--draft` is half resolution). `--check` renders nothing and
reports: the recordings and video files exist (and cover what is asked), a closing scene is there, every chapter, step or time resolves, the length of each scene and of the ad (a warning above
30 s), text that needs more than two lines at its size, music missing, a clip without a focus where the page's proportions
differ from the shape's. Preview in `npm run studio`: the compositions are named `Ad-<name>-<shape>`.

## Windows and WSL

Everything runs in WSL (or Linux) except, optionally, the interactive click recorder, which is clumsy inside WSL. On Windows,
once: install Node.js LTS (`winget install OpenJS.NodeJS.LTS`); the first run installs Playwright into
`%LOCALAPPDATA%\aslt-tutorial-recorder`. Check that http://localhost:8002 opens on Windows (WSL passes `localhost`
through), or set the address that works as `TUTORIAL_BASE_URL` in `.env`. The folder is
`\\wsl.localhost\Ubuntu-24.04\home\kolaf\dev\airsportslivetracking\tutorials` (`wslpath -w .` prints it). In PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File \\wsl.localhost\Ubuntu-24.04\home\kolaf\dev\airsportslivetracking\tutorials\windows\codegen.ps1 <name> [-Path /page] [-Chapter "<title>"] [-Paused] [-Live]
```

`-Path`, `-Chapter`, `-Paused`, `-Live` match `codegen` and `live`; `-Viewport "1920,1080"`, `-Geolocation "60.8,11.1"` and
`-BaseUrl` override `.env` for one run (quote them: PowerShell turns `60.8,11.1` into a list). The login saved on Windows
is the one WSL uses. The timing editor's "redo clicks" uses Windows PowerShell from WSL; set `TUTORIAL_CAPTURE_OS=linux` in
`.env` to use Linux/WSLg Chromium instead. View `out/` and Studio from a Windows browser.

## Troubleshooting

| What you see | What to do |
|---|---|
| `make`/`check` says logging in automatically failed | the development containers must run (`docker compose up tracker_daphne`); or fix `TUTORIAL_LOGIN_COMMAND` in `.env`; or `npm run login` to log in by hand |
| `make`/`check` says the login is not valid or missing (automatic login off) | `npm run login`, log in, close the browser, or remove `TUTORIAL_AUTO_LOGIN=0` |
| a step fails because something is not found | the page changed: look at the failure screenshot (`public/recordings/<name>/stopped.png`, or `out/check/` for `check`), fix the script (or re-record the chapter's clicks), then `make -- <name> --from "<chapter>"` |
| "strict mode violation: resolved to 2 elements" | an earlier run left something behind: add its name to `cleanUp`, or `npm run cleanup -- <name>` |
| a recording stopped half way | fix the step, then `make -- <name> --from "<chapter it stopped in>"` (what was recorded is kept) |
| "was recorded before narration was added afterwards" | record it again: old recordings cannot be used |
| a sentence shows as a caption but is not heard | its text was changed in the timing file: `npm run narrate -- <name>` or `make --no-record` |
| the timing file "names a step the recording does not have" | a line of that chapter was added or removed: find the new name with `npm run steps -- <name>` |
| a sentence is missing from the video | it was spoken inside a hidden part, which is cut with it: move the `say` after `endHidden()` |
| the render says the music is missing | `npm run fetch-assets`, or `music: false` in the script |
| a PDF does not show | PDFs opened by clicking cannot be shown: save it in `pdfs/` and use `showPdf("pdfs/<file>.pdf")` |
| "... is not defined" in a step | check the spelling against the script reference |
| the map starts in the wrong place, or a map click lands wrong | `TUTORIAL_GEOLOCATION` in `.env` (used for both recordings); record the clicks with the current recorder so they are `map.click(...)` lines. `page.mouse...` steps elsewhere are page positions: they replay right only at the same page size |
| Studio shows an old version | record again and reload; restart Studio if a new tutorial does not appear |
| the voice says a word wrong | `pronunciations.json`, or rephrase (or `text` in the timing file) |
| `render` says the recording is 9900 or more files | Remotion lists at most 10000 files and every recorded frame is one. A render only counts its own tutorial's recording (it gets a public folder of its own under `.cache/render-public/`, with links), so this means one recording is too long: record it again when the machine is idle (a loaded machine records more frames), or split the tutorial |

## Commands

Run in `tutorials/` as `npm run <command> -- <arguments>`.

| Command | What |
|---|---|
| `make -- <name> [--final] [--from "<chapter>"] [--no-record]` | script to video: record, voice, render (draft unless `--final`) |
| `check [-- <name> ...]` | dry replay of the scripts against the site, no video; exit 1 if any fails |
| `login` | log in by hand as a real person (`-- --auto`: as the tutorial account, no browser); saved in `.auth/state.json` |
| `codegen -- <name> [startPath] [--chapter "<title>"] [--paused]` | record clicks by hand into `recorded/<name>.js` and create the script |
| `live -- <name> [startPath] [--paused]` | single-pass recording of frames and timeline while you click |
| `record -- <name> [--headed] [--from "<chapter>"]` | replay the script headlessly and record the screen; clean-up first, then the voice |
| `narrate -- <name>` | make the voice for new or changed lines |
| `youtube -- <name>` | write the upload files (`out/<name>-title.txt`, `-description.txt`, `-chapters.txt`) from the recording and the script, without rendering |
| `render -- <name> [--draft] [--clean-picture] [--no-captions]` | the video (and stems, subtitles, chapters, Resolve timeline) from the last recording |
| `timing -- <name> [--port n]` | the timing editor, http://localhost:3100 |
| `steps -- <name> [--lint]` | list the steps with their names and video times (a tied line with where each of its actions is seen); `--lint` prints only the warnings about narration and picture |
| `test` | the edit's unit tests (`node --test` through tsx: `src/shared/*.test.ts`) |
| `review -- <name> [--final] [--from <s>] [--to <s>] [--model <id>] [--parallel <n>] [--keep]` | an outside AI reviewer watches and listens to the draft and compares the voice with the script: `out/<name>-review.md` (see "Listening to a draft") |
| `ad -- <name> [--shape vertical\|square\|wide\|all] [--draft] [--check]` | an advertisement from `ads/<name>.ts`, into `out/ads/` |
| `studio` | Remotion Studio, http://localhost:3000 (tutorials and advertisements) |
| `replace-chapter -- <name> "<title>"` | put a re-recorded chapter's clicks into the script |
| `cleanup -- <name>` | delete what the script's `cleanUp` names |
| `voice -- <file.txt> [folder]` | narration and Resolve timeline for camera footage |
| `pdf-grid -- <file.pdf>` | each PDF page with a 10% grid, into `out/` |
| `pdf-pages -- <file.pdf> [scale]` | each PDF page as a clean image (2x by default), `out/<file>-page-<n>.png`, for a still or push-in in an advertisement |
| `music -- <track.mp3>` | level a new background track |
| `fetch-assets` | download music and PDFs from the team's bucket |
| `typecheck` | `tsc --noEmit` |

Remotion's licence is free for individuals and companies of up to three people; check it if that changes.
