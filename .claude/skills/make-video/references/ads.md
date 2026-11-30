# Shooting an advertisement

The format (scenes, shapes, safe areas, framing, commands) is in `tutorials/README.md` under "Advertisements", and
`tutorials/ads/sample.ts` is a complete definition. This file is about what goes into the frames.

## What an ad is for

One idea, 15 to 30 seconds, watched on a phone with the sound off as often as on. Decide the one idea and who it is
for before anything else, and ask the owner if the request does not say: an ad for pilots that should make them
curious is a different film from one that asks organisers to sign up. The closing card follows from that purpose (a
question, a pointer to the next video, a web address), so do not default to "sign up".

The text lines carry the message; the footage is the proof. Write the lines first (a hook of two short lines, one line
per clip, a closing line), each readable in under two seconds.

## Shoot for the ad, do not reuse tutorial footage

The first sample was cut from a plain replay recording and showed what does not work:

- **An empty map.** A replay from the contest's start shows one small aircraft. Shoot the middle of a contest with most
  of the field airborne: seed with tight take-off spacing, and start the clip minutes in.
- **Aircraft as dots.** A whole-route view makes aircraft a few pixels. Shoot close: a gate being crossed with its time
  popping up, two aircraft on one leg. Use `map.view` to a tight zoom in the recording script rather than cropping a
  wide shot afterwards, so labels and aircraft are sharp.
- **A fixed frame loses a moving aircraft.** Frame each clip where the action will be for its few seconds, and give a
  clip a start and end focus rectangle so the frame travels with the flight.
- **No leaderboard in the phone layout's map view.** A changing leaderboard is half the appeal: give it its own shot,
  from the desktop layout's side panel or the results page.
- **A phone-size recording blown up to wide is blurry, and a wide recording cropped to vertical is small.** Record each
  subject at the page size of the shape it is for (the `viewport` option of `defineTutorial`), and use `recordingFor`
  in the clip to pick the right one per shape.

So an ad gets its own recording scripts (`tutorials/scripts/ad-<name>-<shot>.ts`), each a single shot: load hidden,
set the view, let it run under a `pause`. Hover labels and open menus spoil a shot: move the mouse off the map and
blur the focused element before the pause.

## Checking

Render drafts of all three shapes, extract a frame from the middle of every scene of every shape, and look at each:
text inside the safe area and readable at phone size, nothing important under the vertical shape's top 14% and bottom
20%, the subject of the clip visible and sharp, the logo intact. Nobody can hear the music from a frame: say so in the
report, and ask the owner to listen.

Names on screen are the seeded fictional pilots. If the owner wants ordinary-sounding names in an ad, change them in
the seeding command, not by recording real data.

## What shooting the first real ad (the pilot teaser) taught

- **Time in a replay shot.** The page's replay clock runs from the moment the page loads, and loading is a variable time. Load
  without `autoplay`, press Play as the last step of the hidden part, and the chapter starts with the clock. A followed pilot
  (`&contestant=<id>`) starts playing by itself, so only press Play if the button says Play.
- **Gate times in the contestants API are planned times.** A pilot who is early or late crosses the gate at another moment:
  look at the log for the actual time before choosing where a shot starts (`teaserReplayPath` in `src/runner/demo.ts`).
- **Following a pilot** (`&contestant=`) gives a close, moving map with the score log, a popup "TP4 <name> -8 s" at the gate and a
  score bar that changes: the best "gate crossing" shot, and it works at the phone page (540x960). The map zoom cannot be changed in
  follow mode (wheel and + keys are ignored). The popup is small: record at the phone page for vertical, and give wide and square a
  push-in (`focus` with two rectangles) onto the aircraft.
- **Text and a full-height route fight.** At the wide page the route fills the height, so a bottom text covers it; use `textFor`
  with `side: "left"`/`"right"` to keep the text to the half without the subject. The ranking in the side panel is a subject too.
- **A focus window keeps the proportions of the frame**: a tall rectangle gives a big window. To magnify a narrow panel in wide,
  give a short rectangle (the list's height), not the panel's full height.
- **The phone layout with its side panel opened** (click the top-left toggle) shows the ranking over the map: one vertical shot
  serves the "field" and the "leaderboard" scenes.
- **Generated footage**: look at every frame of the five seconds (0.5 s steps). The aircraft may change its look half way
  through (the vertical lake clip does at about 3.2 s) and lettering is garbled: cut where it is right, slow it down
  (`speed: 0.5`) if the clean part is short, and use the other file for the other shape.
- **Beats.** The brand's music has onsets every 0.186 s; a bar of four beats is 2.98 s (81 bpm). Scene lengths in multiples
  of 0.744 s put the cuts on beats (2.98, 3.72, 4.46).
- **`npm run review` on an ad** found nothing to say (no speech, music fine): it does not judge pictures or text. Look at frames.
- Times: eight short recordings take 3 to 4 minutes; a 23 s ad renders in about 30 s per shape as a draft and 35 s at full
  quality (about 1 min 45 s for all three).

## Kept clean, and the weak spots of the first cut (2026-11-29)

- **The footage source must be a clean field.** The ranking in a shot shows every contestant of the task: a duplicate name or
  "Not started yet" rows ruin the "ten pilots" picture. `seed_tutorial_data` makes the ten pilots (the first is "Skipper
  Slipstream", not the account's name, which `tutorial_flights` keeps for its first pilot); `tutorial_app_flights` puts the
  account's own flights in "Starmoen Club Day", never in "Starmoen Open". After any seeding, count the rows in the ranking.
  The phone layout lists only seven of the ten rows over the map; the desktop panel shows all ten.
- **A phone frame in the square shape** sits beside the text (as in wide), 900 px high, not below it at 716 px: the stacked layout
  made the phone small. The text then wraps in three short lines, which fits.
- **A ranking text in the square shape** goes the full width at the bottom (two lines); `side: "right"` made it three lines.
- **The gate popup in wide**: end the push-in on a rectangle of about 0.26 x 0.29 of the page placed below the hook text
  (`{ x: 0.4, y: 0.38, width: 0.26, height: 0.29 }`): the popup then reads at phone size, and a higher rectangle puts the previous
  gate's label under the hook text. The recording is made at twice the page size, so this crop is still sharp enough.

## What shooting the second ad (fly-today, 2026-11-30) taught

- **A story ad needs a cast of footage kinds, each from its own source**: generated mood footage (place, engine, take-off), the
  phone app (native list, then the site's own page in the app's web view, then Home), and the REAL document the product makes
  (the flight order of the flight that was just booked). Cut from a generated blank sheet to the real flight order on a wood-toned
  table; the real page is rendered by `npm run pdf-pages -- file.pdf` and pushed in with ffmpeg `zoompan` (a 2x supersampled composite;
  encode at crf 36 or so: a map is heavy, 20 MB otherwise).
- **A `video` scene needs footage beyond its `seconds`**: the fade into the next scene plays the clip's tail too (`--check` says "needs
  X s of a Y s file"). Keep about 0.3 s of extra source after each stretch (more at a slow `speed`).
- **`focus` and `override` take shapes**: `focus: { square: ..., wide: ... }` at scene level (an override may carry its own `focus`, also
  keyed by shape). A square from a 16:9 file wants a rectangle with w x 1920 = h x 1080 (w = 0.5625 h); from a 9:16 file h = 0.5625 w.
- **Generated take-off**: a side view drifts (wheels, tail and wing doubling within two seconds). The same aircraft filmed from BEHIND
  (a still of the parked aircraft from a low camera 30 m behind it as the first frame, "accelerates away from the camera, lifts off after
  three seconds, camera tilts up") held for 2.5 s around lift-off at 1080p in both shapes; it turns to a cone and the tailplane lifts
  above the wing line after about 5.2 s. Cut there, and slow it (0.6 to 0.8x) so that roll, lift-off and climb fill the scene. Look at
  every 0.25 s; a 0.5 s sheet misses the moment the shape changes.
- **Phone scenes**: record the whole booking once (about a minute), then cut the stretches that tell it (list, form, Home with the flight,
  flight order ready) with ffmpeg `trim` + `concat`, a hard cut each, 5 to 6 s in all. A native list that shows every public task of the
  development database must be narrowed by typing the club's name in its search box (a real user action), and the other contests are
  never on screen; type it and press back to put the keyboard away; do not cut the clip where the unfiltered list shows other contests.
- **Square phone scenes** are small (the phone is about 700 px high beside a four-line text); keep their text short.
- **Sound effects** (2026-11-30): a generated clip comes with its own generated sound, which the trimmed files in `public/media/` no
  longer have; the originals are in `out/teaser2/`. An effect is put into a scene by muxing it into the scene's file and setting `audio`
  on the scene (0.6 sits over the music; 0.9 was too loud). Let it die away under the next scene (the tail muxed into that scene's file
  with a fade), or it stops dead at the cut. The sound of a take is often wrong for its picture (four engine starts: one sounded like an
  aircraft, three like a tractor; the "flying overhead" sound was a jet-like roar): have every candidate listened to (`agy`, as the
  review does) and described before using one, and have the rendered excerpt listened to again for level and for an abrupt end.
