---
name: make-video
description: Make or update a tutorial video or a social-media advertisement for Air Sports Live Tracking with the repository's own video tool (tutorials/). Use this whenever the user asks for a tutorial, walkthrough, explainer, demo, teaser, advertisement, promo or "a video" about any part of the platform (a task type such as 2.A3 or precision, the route editor, the live map, flight orders, results, the pilot or organiser flow), asks to re-make or fix a tutorial after the website changed, or asks why `npm run check` fails for a tutorial. Also use it for the footage those videos need: a seeded demo contest, fictional pilots with flown and scored flights on a task, a flight order to show.
---

# Making a video of the platform

Videos are made from a script, not by filming a person. A script in `tutorials/scripts/<name>.ts` drives a headless
browser through the local site; the tool records it, generates the voice, cuts dead time, adds camera moves, cursor,
captions and music, and renders an MP4. Advertisements are short cuts of such recordings with large text.

You write the script. The owner reviews a draft. The point of this skill is that "make a tutorial for 2.A3" needs
nothing more from them than that sentence and a look at the result.

Read `tutorials/README.md` once before you start: it is the reference for every script helper (`say`, `chapter`,
`overlay`, `highlight`, `map.*`, `showPdf`, `backend`, `startHidden`, ...), the commands and the ad format. This skill
is the method and the things the README cannot tell you.

## What is already there for you

- **The tool logs itself in** as its own local account ("Ace Demo", `tutorials@demo.invalid`), an ordinary user with
  the organiser role and all task types. `account.email` in a script is that address.
- **Seeded contests** for that account, made by `docker exec tracker_daphne python manage.py seed_tutorial_data
  --owner tutorials@demo.invalid` (idempotent; `--json` prints ids and paths):
  - "Starmoen Training Day": nearly empty, with four registered teams. Tutorials create their tasks here.
  - "Starmoen Open": exactly ten fictional pilots (the first is "Skipper Slipstream"), flown and scored on a
    precision task. Live-map footage comes from here. It never holds the tutorial account's own flights; those are
    in "Starmoen Club Day" (`tutorial_app_flights`).
- **A flown task on demand.** `await backend("tutorial_flights", ["--owner", account.email, "--task", "<task name>",
  "--flights", "2", "--json"])` adds fictional pilots with generated, scored flights to a task the script has just
  created, for any task type, and returns the live map path, the replay path and each contestant's flight order path.
  It takes about ten seconds per pilot, so call it between `startHidden()` and `endHidden()`.
- **A club flight open for registration today.** `tutorial_app_flights --owner tutorials@demo.invalid
  --open-club-flight` makes "Starmoen Flying Club" with a task named for the day, the account's team ready in it and
  three fictional pilots ahead; the account books the flight itself, in the app. Every run renews it to the clock, so
  run it in daytime: the task's name and the times on screen follow the clock.
  For a video about what a PILOT sees, add `--as-pilot`: the contest is public and the account is not its organiser,
  so the pages have no organiser buttons (`record-app.mjs clip fly-today` does this by default). Narrow the Open for
  Registration list with the full "Starmoen Flying" (real contests also start with "Starmoen"), and hide the dashboard
  map's markers in the hidden part.
  `--task-type contract_navigation` makes the open task one that needs a DECLARATION: a booking then lands on the
  declaration page, which is also what the app shows (`record-app.mjs clip declare-today`). A pilot's own booking
  cannot be flown in the same session (the declaration locks at take-off): close on the flight order and the live map.
- **A contest of the video's own.** A script can create a contest with the contest form; list its fictional, unique
  name in `cleanUp.contests`. It is deleted before each recording only when the name is exact and the tutorial account
  created it. A new contest has no leftovers from other videos on its pages.
- **A flight for the account's own entry.** When a video signs the tutorial account up for a task through the site
  (Register my team on the contest, then Quick Add on the task with a start time earlier today), `tutorial_flights
  --owner ... --task ... --contestant <id> --json`, run hidden, gives that entry a generated, scored flight at its own
  times. It refuses a flight that is not over yet.
- **A flight that leaves the line.** `tutorial_flights --recipe wide --wide-gate "<gate>" --wide-metres N` makes the
  first pilot perfect and the others fly that far to the side of the gate: it shows a corridor being left, or not left
  where the gate is wide.
  `--recipe paths --paths "WP 2:700;WP 3:-700"` gives each later pilot its own list of sideways offsets at gates, for
  flights through zones: pull a pilot's track and test it against the zone before you draw the zone in the video.
- **Replay** of flown flights on the live map: the `replay_path` (`?mode=playback&autoplay=true`), with `&speed=12`.

If a contest or an account is missing, run the two commands above (and `tutorial_account`) rather than making data by
hand: every recording then starts from the same state.

## The method

1. **Storyboard first, in words.** List the chapters, and for each one what is on screen and the one thing the viewer
   should take away. A tutorial for a task type usually runs: build the route with the guide, create the task, what the
   contestant gets (flight order), a pilot flying it (live map, with and without the secret elements when the task has
   any), the result. Show the owner the storyboard only if the request left real choices open; otherwise go on.
2. **Learn the current page from the code, not from an old script.** The website changes; a script that worked last
   month proves nothing. Read the React components for the pages you will drive
   (`react_vite/src/features/<feature>/`) and the user documentation for the right words
   (`airsports_static/src/pages/docs/`). `references/site-recipes.md` has locators and waits that worked, with the date
   they were checked: treat them as leads to verify.
3. **Write the script**, starting from `tutorials/scripts/task2.a5.ts` as the worked example of a full task-type
   tutorial. Define the route as named coordinates at the top, give `cleanUp` everything the script creates, and keep
   long waits (backend commands, flight order generation, heavy page loads) inside hidden parts. Plan chapters of at least ten
   seconds each: they become the video's YouTube chapters, and a shorter one is joined to its neighbour.
4. **Develop with the fast replay**: `cd tutorials && npm run check -- <name>`. It runs the script without video and
   stops at the first failing step with a screenshot. Look at the screenshot before changing anything: most failures
   are a window or banner covering the target, or two elements with the same name. `check` is also the quickest way
   to SEE a page you do not know yet: put temporary `await page.screenshot({ path: "out/check/<what>.png" })` lines
   in the script, run it, read the images, and remove the lines. That is faster than reading components for a page
   you only need to look at (a declaration page, a task page, a flight order), and it shows the page as the tutorial
   account really gets it. When there is a lot to explore, write a throwaway explorer script for it and delete it
   afterwards, so the tutorial's own script stays clean (a screenshot line counts as a step in a recording).
5. **Make a draft**: `npm run make -- <name>` (record, voice, half-resolution render). A full cycle of a task-type
   tutorial with a flown task takes 10 to 15 minutes of machine time, so do not spend cycles one fault at a time:
   review the whole draft (step 6), fix everything you found in one batch, then re-record. After a change to a late
   chapter, `npm run make -- <name> --from "<chapter>"` re-records only the tail. The wording of a `say()` is frozen
   in the recording: after changing it, re-record, or override the line's `text` in `scripts/<name>.timing.ts`;
   `--no-record` alone keeps the old words.
6. **Look at the result.** Read the lint first, then look at frames, among them the moments the lint's numbers
   cover (a click and its result, a page after a hidden part, a replay that was slowed or sped up). Extract several frames per chapter with ffmpeg, tile them into contact sheets (about 640
   px per frame) and read the images. A script that replays is not a
   video that works: check that the right thing is on screen, readable, not covered by a caption or dialog, and that a
   "before/after" pair really differs. Fix and re-render until the frames are right.
7. **Have the draft listened to**: `npm run review -- <name>` (a few minutes; it sends the draft to an outside AI
   reviewer that can hear it, which you cannot) and read `out/<name>-review.md`. How far each action is from its words
   is already measured by the edit (the report's "Tied lines" table): the reviewer is for what code cannot know:
   pronunciation, accent, music over the voice, a picture that contradicts the words. A "not heard" or "heard
   differently" line is reported only when it repeats on a re-check, so one that is reported is worth acting on. A
   words/picture mismatch is marked "agrees with the edit's own numbers" (act on it), "not supported by the edit"
   (look at the frames: usually the reviewer, but it can be a result the edit does not model, such as a dialog that
   opens after an untied click: tie that click) or "not checkable" (an untied line: check against the frames). Do not
   iterate until the reviewer is silent: repeated runs on the same picture give different mismatch findings.
8. **Hand over the upload files with the video.** They are part of every tutorial you deliver; name them in the
   report next to the video. Every render writes them, and `npm run youtube -- <name>` writes them without rendering:
   - `out/<name>-title.txt`: the video's title.
   - `out/<name>-description.txt`: the description to paste, made of the script's `description`, the chapter list, the
     script's `links`, and the links every video shares.
   - `out/<name>-chapters.txt`: the chapter list alone.
   So every script states, beside `title`, `subtitle` and `series`:
   - `description`: two or three short paragraphs, not one line. The first says what the task or feature IS and what is
     particular about it, for someone who has only heard its name; the second who the video is for and what it shows,
     from start to end; an optional third, one thing that makes it easy or worth doing. Write it for a person deciding
     whether to watch, in the narration's plain voice: no sales talk, no "in this video we will", nothing the video
     does not show. Take the facts from the user documentation, not from memory.
   - `learn`: three to six points under "What you will learn", each something the viewer can DO or understands
     afterwards, starting with a verb ("Draw the segments the contestants see"). They follow the video's order and
     together cover its chapters.
   - `links`: the pages the video is about: the pages of the application it shows (a `url` starting with "/" is a page
     of the application, for example `/routeeditor/`; never a page that needs an id of the seeded data) and the
     documentation pages that cover the same ground (`airsports.no/docs/...`).
   - `videoTitle` only when the default title is over 100 characters or reads badly.
   The tool refuses nothing but warns: about a missing or thin description, missing learn points or links, a title
   that is too long, and any address that is not https on the product's own sites (a local address must never reach a
   public description). Read the finished description file as a viewer would, and fetch every link once before you
   report: a description with a dead link is worse than none.
   YouTube shows chapters only when the first is at 0:00, there are at least three and each lasts at least ten
   seconds, and it ignores a list that breaks a rule without saying so. The tool keeps the list valid by joining a
   shorter chapter to the one before it and says what it joined: when that hides a chapter a viewer would want to jump
   to, make the chapter longer or fold it into its neighbour in the script, so the video's banners and the list agree.
9. **Report** to the owner: the draft's path and length, the chapter list, the listening review's summary and what you could
   not check, and every place where the website misbehaved for you. Do not render `--final` until they have seen the
   draft.

## Things that decide whether the video is good

**The website's faults are findings, not obstacles.** If a guide step does not advance, a click is swallowed, or the
flight order shows something it should not, a real user hits it too. Save a screenshot under `tutorials/out/findings/`,
work around it only as far as needed to finish, say so in the narration honestly if the workaround is visible, and
report it. Recreating the 2.A5 tutorial found three such faults; that is part of the value of making these videos.

**Narration.** Plain, calm instructor language in British spelling, sentences of 8 to 22 words, in the terms of the
user documentation. Say what the viewer cannot see on screen (why, what to watch for), not the text of the button the
highlight is already showing. Check `tutorials/pronunciations.json` for task codes and names the voice would mangle.

**Lines and actions: you state the link, the tool keeps them in step.** You cannot watch the video play, so do not
try to time narration by hand; the edit does it from the recording.
- Tie every line that announces or explains an action to it:
  `await narrate("Press {Connect segments}, then click {on the segment}.", async () => { ...the steps it is about... })`.
  A `{marked phrase}` is the moment the matching step is seen (marks and steps pair up in order; extra steps follow the
  last mark; more marks than steps is an error). Without marks the first step lands about a second into the sentence
  (`anchor: "end"` or a number of milliseconds changes that). Do not write `wait`, `pause()` or `delayMs` to line a
  click up with its sentence.
- One sentence per action. Two steps cannot be seen closer than about 2.3 s (about 3 s on a running replay, longer for
  typing), so a sentence naming two actions in a row ("open the menu and untick the box") is split at the action.
- The tie is on the click, not on its result. A page that needs a moment after the click shows its result about a
  second later: mark the words BEFORE the ones that name the result; for a dialog, tie a `highlight()` of it as the
  block's first step and put the click before the block.
- A line about nothing on the screen (an introduction, an explanation of a result, a closing remark) is
  `say(text, { aside: true })`. Over a running replay: `say(text, { wait: false, aside: true })` followed by
  `pause(ms)` for as long as the replay should run. That pause is footage, not alignment: the edit never freezes a
  replay for a tied line, but it cannot invent footage.
- Never hand-tune `delayMs` in the timing file for a line's position. If a line and its action are out of step, change
  the script (tie it, split it, add the aside's pause).
- After recording, run `npm run steps -- <name> --lint` (`make` and `render` print it too). It must be clean, or each
  warning explained in your report: `no-action` (a line over no action that is not an aside), `tie-offset` (an action
  more than 0.5 s from its words), `talks-over` (a line still being said when another line's step is seen or the video
  jumps), `frozen-replay` (a line held over a moving page), `two-actions`, `before-page` (a line starting before the
  page after a hidden part has faded in), `nudged-tie`.

**Timing with the tool's automation.** The dead-time cutter removes still stretches and the camera zooms to where the
action is. Use `pause(ms)` where the viewer must be given time to look at a result or where a replay should run, and
`camera("wide")` where the whole page matters. A caption covers the bottom of the frame: follow a line about a map or a
PDF with an aside or a pause so it is seen clean.

**Hidden parts.** Page loads of heavy pages give a blank stretch; wrap the `goto` and the wait for the page in a hidden
part, and start one straight after clicking a button that loads a new page (creating a task shows a white page for a
second). Everything a viewer does not need to watch (logging in, generating flights, waiting for a PDF) goes there
too. Hidden parts do not nest: a second `startHidden()` inside one is accepted silently and cuts more than you meant. A tied line or an
aside right after `endHidden()` starts only once the new page has faded in, and a line right before `startHidden()`
is finished before the picture jumps: do not delay or pad them by hand.

**Replay speed.** Pick the speed from the flight's length so that the part you narrate fits the lines: a 14-minute
flight is 70 seconds at 12x and 42 at 20x. Say what is visible at that moment of the replay; a line about the finish
spoken while the aircraft is still on the second leg reads as a mistake.

**Showing what a pilot sees.** The fictional pilots that `tutorial_flights` adds to a task are separate people; the
first of them only shares the account's name (pilots added to a task by `tutorial_flights` keep "Ace Demo"
first, which scripts rely on; the demonstration contest's field does not). Their pages (the declaration at `/declaration/<contestant id>`) open for
the tutorial account because it is the task's organiser. To give the ACCOUNT ITSELF flights, so that "My flights" and
the mobile app have content, use `tutorial_app_flights` (flown flights, and optionally one ahead or on now). What the
generator declares for a pilot is random per run: narrate it in general terms ("the points this pilot chose"), and
check after the final recording that words and picture agree.

**The mobile app can be filmed.** `tutorials/app/record-app.mjs` boots an Android emulator, installs a debug build of
the app from `~/dev/airsports_mobile` (branch `debug-local-server`), points it at the local site as the tutorial
account, plays a GPS track into it and records named clips; `tutorials/app/README.md` has the commands. The app's own
screens show the seeded data and real live scoring. The web views (booking page, declaration, live map) open on the
local site as the tutorial account through the debug switch. The native "Register today" list shows every public task
of the development database, real contests among them: narrow it by typing the seeded club's name, and use only the
filtered stretch. `clip fly-today` films finding and booking a flight. In a tutorial, a phone clip is played with `showClip(file, { frame: "phone",
says: [{ at, text }] })`: cut it into `public/media/` with `app/cut-clip.mjs`, and put the lines at moments of the clip. The
phone fills the frame's height with the spoken line large beside it, so keep those lines short. An aside just before the clip
must be finished when the clip starts (give it a `pause()` as long as its speech), or every phone line comes late. Film one recording per
clip (`clip own-flight` is the flight from pre-flight check to stop), so the phone's clock is steady across cuts.

**The catalogue** of videos to make, with their order and status, is `tutorials/CATALOG.md`: update a video's status
when it is delivered. The route list shows every route of the tutorial account, other videos' leftovers too: fill its
search box in a hidden start. To change one sentence after recording, give the step a `text` in the timing file and
render with `--no-record`.

Start `npm run review` only after `make` has finished: it reads the render's subtitles, and a review started during
a render compares against the old text. Do not start a recording close to midnight when the script uses `day(0)`.

A task keeps the route it was made with, and Reload route is refused once it has contestants: plan one task per set
of route changes. On the live map, click a pilot's log line to jump to that moment, zoom once, then press Play. Do not
say a line about a PDF page over the whole page: zoom to the part first, or the caption covers it.

The tool's PDF view does not draw some images (the Hangar Flyer's QR code, a fax-compressed bitmap): the PDF itself
is fine. Check a PDF that looks wrong with `gs -sDEVICE=png16m` before reporting a product bug, and frame the gap out.
A long organiser video's first cut ran well over length: budget about 30 percent less narration than the storyboard
suggests.

People, aircraft and clubs that a video makes through the team form outlive the contest: remove them at the start
of the script with `backend("tutorial_remove_people", ...)` (see the README). A list of aircraft, clubs, contests or
people shows real entries when opened: `focus()` the field and `keyboard.insertText()` the whole value instead. A
`narrate()` block needs a real step (a click, a fill, a highlight). Creating a NEW person in the team form fails only on a
machine whose Traccar rejects the login.

The scheduling tool: plan in tomorrow's times (`day(1)`), type the Takeoff Time again after every reload of its page,
click a bar before dragging it, lock with a forced double-click, and never say which team the solver puts first, since
the order changes between runs. Creating a new person in the team form works again on a machine whose Traccar accepts
the server's login.

**Hide a page load** by highlighting the button in the tied line, then `startHidden()`, the click, a wait for the next
page, `endHidden()`. A `startHidden()` after the click still shows the white page. Before 08:00, use yesterday for an
entry whose generated flight must already be over. A phone clip must show where the pilot taps: the recorder logs every tap
(`out/app/<clip>.taps.json`), `app/cut-clip.mjs` cuts the clip and carries the taps along, and the `taps` option of a
`video` scene draws a ring at each one; leave 0.8 s before a tap and 0.4 s after it. Record in daytime, so that names
and times on screen look natural.

**A flight order exists only after it is generated.** For a task the script has just created, generate it in a hidden
part with `await flightOrder(taskId, contestantId)` (it returns the path `showPdf` takes) before `showPdf`. To find the
regions to zoom to, save one PDF from a `check` run (`flightOrder(..., { saveTo: "out/findings/fo.pdf" })`) and run
`npm run pdf-grid` on it; layouts differ per task type.

**Flights must be in the past.** A generated flight ahead of the clock cannot be scored. Give a task the script
creates a start time early on the recording day (`day(0)` with an early hour); the flights command says in its notes
when it had to use the day before.

**Fictional people only.** Pilots, teams and contests in videos are the seeded fictional ones. Never record with real
contests or real pilots' names from the development database on screen; the tutorial account sees only its own data,
which is why recordings use it.

**The local site follows the working tree.** A frontend watcher in the web container rebuilds on every file change,
so the site you record is whatever is in `react_vite/` at that moment. Do not record while someone is editing the
frontend (a half-written change breaks pages mid-recording), and never run a build yourself.

**`cleanUp` deletes what earlier runs made.** If an older route or task is worth looking at first (to see how
something used to be built, or to test opening old data), look before the first run.

**Record on a quiet machine.** Under load a recording captures many more frames and steps time out; `render` stops
with a clear message when one recording nears the renderer's 10,000-file limit (other recordings do not count). Do not record while other heavy jobs run,
and never two recordings at once.

**Waiting for a long command.** Run `make` in the foreground and wait for it. If you must poll, look for its last
line in the output; a process search for the command's name matches the waiting shell itself and never ends.

## Advertisements

An ad is a definition in `tutorials/ads/<name>.ts`: text cards, clips cut from recordings, a closing card. One
definition renders vertical, square and wide with `npm run ad -- <name>` (`--check` validates without rendering,
`--draft` is fast). The format and the framing options are in the README's "Advertisements" section; what makes an ad
work is in `references/ads.md`. Read it before shooting one: the first sample taught that footage recorded for a
tutorial is rarely good ad footage.

Footage from elsewhere (generated mood shots, clips of the mobile app) goes in `tutorials/public/media/` and into an
ad as a `video` scene; `ads/pilot-teaser.ts` is a finished ad to start from. For an ad, judge frames of every scene in
every shape: the listening review has nothing to say about a film without narration.
A `video` scene needs about 0.3 s of source beyond its seconds (more at a slow speed), because the fade into the next
scene plays the clip's tail; `focus` and `override` are keyed by shape. A paper the product makes (a flight order) is
shown as the real document: `npm run pdf-pages -- <file.pdf>` writes its pages as images.

Generated video (the `gemini-omni-flash-api` skill, key in `tutorials/.env.local`) is for mood footage of flying only,
never for anything presented as the product. It costs money per clip: reuse what is in `public/media/`, and ask the
owner before generating more than a couple of shots.
An aircraft that is close and moving deforms within seconds; one that is already airborne and small in the frame
stays rigid. So show a take-off as the aircraft climbing into the sky seen from the ground (a still first, then
first-frame-to-video), at real speed, not as the lift-off itself. Look at every 0.25 s of a generated clip and cut before the shape changes (the tailplane
rising above the wing line); slow the clean part down if it is short.

After seeding, count the rows of the ranking in the footage: a duplicate name or a "Not started yet" row ruins a
"ten pilots" scene.

## When the task is a different kind of video

The same method holds for a feature tour, a release note clip or an organiser walkthrough: storyboard, learn the page,
script, check, draft, look, report. If the tool lacks something the video needs (a helper, a seeded state, a format),
add it to the tool or the seeding commands so the next video gets it too, and document it in `tutorials/README.md`;
do not build it into one script.

## After a video is made

Add what you learned that the next video needs to `references/site-recipes.md` (a locator that works, a wait, a page
behaviour) with the date, and remove entries you found to be wrong. That file is how this skill stays true while the
website changes.
