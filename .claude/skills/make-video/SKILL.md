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
   long waits (backend commands, flight order generation, heavy page loads) inside hidden parts.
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
6. **Look at the result.** Extract several frames per chapter with ffmpeg, tile them into contact sheets (about 640
   px per frame) and read the images. A script that replays is not a
   video that works: check that the right thing is on screen, readable, not covered by a caption or dialog, and that a
   "before/after" pair really differs. Fix and re-render until the frames are right.
7. **Have the draft listened to**: `npm run review -- <name>` (a few minutes; it sends the draft to an outside AI
   reviewer that can hear it, which you cannot) and read `out/<name>-review.md`. It compares what the voice says with
   the script lines and lists mispronounced codes, the voice's accent, music over the voice, and places where words
   and picture do not match, each with a video time and the script line. Treat the mismatch reports as leads, not
   verdicts: about one in ten is wrong, and its reading of small on-screen text is not to be trusted. Fix what is
   real before reporting. Two cautions: a finding near a boundary between the reviewer's 50-second pieces (0:50, 1:34,
   2:18, ...) that says words are missing or changed is usually the cut, not the video, so re-check it with
   `review --from/--to` around that time before changing anything; and do not iterate until the reviewer is silent,
   because repeated runs on the same picture give different findings.
8. **Report** to the owner: the draft's path and length, the chapter list, the listening review's summary and what you could
   not check, and every place where the website misbehaved for you. Do not render `--final` until they have seen the
   draft.

## Things that decide whether the video is good

**The website's faults are findings, not obstacles.** If a guide step does not advance, a click is swallowed, or the
flight order shows something it should not, a real user hits it too. Save a screenshot under `tutorials/out/findings/`,
work around it only as far as needed to finish, say so in the narration honestly if the workaround is visible, and
report it. Recreating the 2.A5 tutorial found three such faults; that is part of the value of making these videos.

**Narration.** Plain, calm instructor language in British spelling, sentences of 8 to 22 words, in the terms of the
user documentation. Say what the viewer cannot see on screen (why, what to watch for), not the text of the button the
highlight is already showing. A line spoken with `wait: false` runs over the following steps; if those steps are
shorter than the line, the picture freezes until it ends, so shorten the line or put it before more steps. Check
`tutorials/pronunciations.json` for task codes and names the voice would mangle.

**Timing with the tool's automation.** The dead-time cutter removes still stretches and the camera zooms to where the
action is. Use `pause(ms)` where the viewer must be given time to look (a map after it is revealed, a replay running:
make the pause at least as long as the line spoken over it), and `camera("wide")` where the whole page matters. Put a
short `pause(600)` between a `say` and a following `startHidden()`, or the line is cut with the hidden part. A caption
covers the bottom of the frame: follow a line about a map or a PDF with a pause so it is seen clean.

**Hidden parts.** Page loads of heavy pages give a blank stretch; wrap the `goto` and the wait for the page in a hidden
part, and start one straight after clicking a button that loads a new page (creating a task shows a white page for a
second). Everything a viewer does not need to watch (logging in, generating flights, waiting for a PDF) goes there
too. Hidden parts do not nest: a second `startHidden()` inside one is accepted silently and cuts more than you meant.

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
screens show the seeded data and real live scoring. Screens that open web pages still go to production: do not film
them.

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

Generated video (the `gemini-omni-flash-api` skill, key in `tutorials/.env.local`) is for mood footage of flying only,
never for anything presented as the product. It costs money per clip: reuse what is in `public/media/`, and ask the
owner before generating more than a couple of shots.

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
