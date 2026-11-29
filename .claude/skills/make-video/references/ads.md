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
