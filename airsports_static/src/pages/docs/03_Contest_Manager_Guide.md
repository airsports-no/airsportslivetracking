---
layout: ../../layouts/DocsLayout.astro
title: "Contest Manager Guide: Orchestrating an Event"
---


# Contest Manager Guide: Orchestrating an Event

> **New to ASLT?** Read [How ASLT Works](/docs/00_How_ASLT_Works) first. It explains contests, routes, navigation tasks, teams and contestants in five minutes. Want a guided first run? Follow [Your First Contest in 15 Minutes](/docs/12_First_Contest_in_15_Minutes).

> **World Precision Flying Championship Organizers:** This is a general guide. For the detailed, step-by-step guide tailored for fully managed WPFC competitions, please see the [WPFC Contest Manager Guide](./10_WPFC_Contest_Manager_Guide).


As a Contest Manager, you are the architect of the competition. ASLT provides powerful tools to handle complex logistics, real-time scoring, and advanced scheduling. 

---

## 1. Establishing Your Contest

To host a contest, you need **Organizer** status. This is **automatically approved** for all registered users.

### Step 1: Activate Organizer Status
1.  Log in to your account at `https://app.airsports.no/`.
2.  In the navigation bar, click the button labeled **"Become an Organizer"**.
3.  Approval is instantaneous. **My contests** and **Route editor** now appear in your navigation bar, and **My maps** in your user menu (your picture or initial at the right).

### Step 2: Create the Contest
1.  Access the **Contest Management Dashboard** by selecting **"My contests"** in the navigation bar.
2.  Click **"Create New Contest"**.
3.  **Name & Location:** Provide a descriptive name and geolocation.
4.  **Sharing:** a contest is either **Public** or **Private**.
    *   **Public:** Visible to everybody, also people who are not logged in, and listed on the dashboard.
    *   **Private:** Only visible to people you have given access. You can give access to single users in *Contest access*, or to a whole group at once by [sharing the contest with a squadron](/docs/13_Squadrons). Anybody with access can also take part in it (register a team, book a start time), but cannot change it.
5.  **Running a cup over several contests?** Create each event as its own contest and rank them together in a [series](/docs/14_Series).

---

## 2. Creating Navigation Tasks

Once a Contest is established, you can create one or more **Navigation Tasks** (e.g., Task 1: Navigation, Task 2: Poker Run). 

Building a Navigation Task requires:
1.  **A Route:** The physical path and gates.
2.  **A Scorecard:** The specific competition rules and penalties.

### Duplicating a task
Running the same kind of task again, for the next round of a cup or on another day, does not mean setting it all up again. Open the task, **Manage → Duplicate…**, and choose:
*   **Contest:** this one, or another contest you manage. You need to be able to change both.
*   **Name** and **route:** only your routes that fit the task type can be picked.
*   **Start and finish time:** filled in from the original, change them for the new occurrence.

The copy gets the same task type and settings (wind, timing, self-management, simulator policy, notifications and so on), the **scorecard including any changes you made to it**, and the **flight order configuration**. It starts **private** and without contestants, like a new task.

For detailed, step-by-step instructions on designing routes and configuring task parameters, please refer to:
*   [**Guide 04: Route Creation and Task Configuration**](/docs/04_Route_Creation_and_Tasks)

---

## 3. Team Registration and Resource Management

ASLT manages teams based on three key resources: **crew members** (people), **aircraft**, and **tracking**. A team is a pilot, an optional co-pilot, an aircraft and a club, registered for the contest with an airspeed and a way of being tracked.

### Registering Teams
1.  On the contest page, find **Registered teams** and press **Add team**.
2.  **Pilot** and **Co-pilot:** for each, choose **Existing** (find a person ASLT already knows), **New** (add someone who has no account yet) or, for the co-pilot, **Skip** (no co-pilot).
3.  **Aeroplane:** enter the registration (e.g. LN-ABC). An aircraft that already exists is reused as it is; its type and colour are not changed from here.
4.  **Club:** pick an existing club or type a new name. Again, an existing club is not changed.
5.  **Team contest information:**
    *   **Airspeed (knots):** the team's planned speed.
    *   **Tracking service:** **Airsports** (the ASLT app and Traccar trackers) or **Flymaster**.
    *   **Tracking device:** a **hardware GPS tracker** (then enter its **device ID**), the **pilot's app**, the **co-pilot's app**, or **the pilot's or co-pilot's app** (whichever is switched on).
6.  Press **Register team**.

*Note: Multiple teams can share the same aircraft or crew member. The scheduler handles this. A pilot can only be in one team per contest, though.*

**Finding a person.** Type at least three letters of the name, or a complete e-mail address; ASLT never lists e-mail addresses, so a complete address is the way to find someone by e-mail. **New** means the person has no account yet: fill in the name, and the e-mail address if you have it. Their flights become theirs when they sign up with that same e-mail address. If the tracking service is unreachable when you add a new person, the person and the team are still added; tracking is set up automatically when the service is back.

### Copy teams from a contest
**Copy from a contest** (next to **Registered teams**) copies the teams of another contest of yours into this one, with their aircraft, club, airspeed and tracking. Teams that are already registered here are skipped, so importing again is safe; when it is done, ASLT tells you how many teams were imported and how many were already registered. A team whose pilot is already in another team of this contest is not imported, and is listed by name so that you can deal with it by hand.

For a list of entrants that is in no other contest, use **Import from a file**, described below.

### Pilots registering themselves
Pilots do not have to be entered by you. On a contest that is open for it, a pilot presses **Register my team** on the contest page and fills in the same form for their own team; the pilot then sees **Edit team** and **Withdraw** there. You see the team in **Registered teams** like any other.

### Editing, removing and withdrawing
*   **Edit:** press the pencil next to a team to change its crew, aircraft, club, airspeed or tracking. Flights that have already been created keep their own airspeed and tracking; the change applies to flights created afterwards.
*   **Remove:** the red cross removes a team from the contest. It is only shown if you have **manage & delete** on the contest (a helper with only **manage** cannot remove teams).
*   **Withdraw:** a pilot who registered themselves can withdraw their own team from the contest page.

### Importing Teams from a File
If you already have a list of entrants (a sign-up form, a federation list, a spreadsheet), you can register all the teams at once. On the Contest Detail page, under **Registered teams**, choose **Import from a file**. (The other button, **Copy from a contest**, copies the teams of one of your earlier contests.)

1.  **Download the template** (a CSV file with the column names and two fictional example rows) and fill in one row per team. In Excel or Google Sheets, save the result as **CSV UTF-8**; Excel (`.xlsx`) files themselves cannot be uploaded. Comma and semicolon separated files both work.
2.  **Check the file.** Choose the file and press **Check file**. Nothing is saved yet. You get a table with one line per team that says what will happen (new team; pilot found or new; aircraft found or new; club found or new) or why the row cannot be imported, with the row number as it appears in your spreadsheet.
3.  **Import.** If the summary looks right, press **Import**. Every row that is ready becomes a team; rows that cannot be imported are skipped and listed again with their reason, so you can correct just those rows and import the file again. Importing the same file twice does not create anything twice: teams whose pilot is already in the contest are reported as already registered.

| Column | Required | What to write |
|---|---|---|
| `pilot_first_name`, `pilot_last_name` | yes | The pilot's name. |
| `pilot_email` | yes | The pilot's e-mail address. If somebody with this address already exists in ASLT, that person is used and their details are not changed. Otherwise a new person is created. |
| `copilot_first_name`, `copilot_last_name`, `copilot_email` | no | All three or none. |
| `aircraft_registration` | yes | For example `LN-ABC`. An aircraft with exactly this registration is reused as it is; otherwise it is created. |
| `aircraft_type`, `aircraft_colour` | no | Only used when the aircraft is new. |
| `club` | yes | The club name, spelled exactly. An existing club with this name is reused as it is; otherwise it is created. |
| `club_country` | no | Country code (`NO`) or name. Only used when the club is new. |
| `airspeed` | no | Planned airspeed in knots. Empty means 70. |
| `tracking_device` | no | `pilot_app` (default), `copilot_app`, `either_app` or `device` (a hardware GPS tracker). |
| `tracker_device_id` | when the device is `device` | The id of the hardware tracker. |
| `tracking_service` | no | `airsports` (default) or `flymaster`. |

Column names are not case sensitive, and spaces and underscores do not matter. Other columns are ignored. A file can have up to 500 teams and be 1 MB. A pilot can only be in one team of a contest, so a person who is listed twice in the file, or who is already in another team of the contest, is reported on that row. The check never shows details of people who already exist; it only tells you that the e-mail address matched somebody.

---

## 4. The Flight Scheduler

Scheduling a 30-team competition with 10 shared aircraft and a limited number of trackers is a puzzle: nobody may fly an aircraft that is still on the ground with another crew, a tracker cannot be on two aircraft, and no flight may overtake another on the route. The scheduler solves it for you and shows the result on a timeline that you can adjust by hand.

### Opening the scheduler
Open the navigation task and choose **Scheduling** in the bar at the top of the page. The page has the settings on the left, and the timeline and the timetable on the right. On a phone the parts are stacked and the timeline scrolls sideways inside its card.

**Who may schedule.** Scheduling needs the permission to **change the contest**: the contest owner, or somebody who was given the *change* (or *delete*) level in the contest's permissions. Viewing the contest is not enough. A visitor who is not signed in sees a **Sign in** button instead of the form, and a signed-in user without the permission sees a message that says so; in both cases nothing can be changed. The server checks the same permission on every request, so this is a convenience, not the guard. The contest's set-up list on the contest page links to the scheduling of **each** task, and says which tasks have no flights yet.

### The settings
*   **Contest Teams:** Tick the teams that will fly the task. Teams that already have a flight in the task are ticked when the page opens. Your own ticks stay as you set them, also after you lock or move a flight. **A run keeps one flight per ticked team** (see below), with one exception: a flight a pilot booked themselves is kept as a fixed flight (unless the box below is ticked) and does not count as the team's one flight, so a ticked team that only has such a booking also gets a flight of its own, without a confirmation window if nothing else changes.
*   **Reschedule From:** The start of the scheduling window. The scheduler manages every flight that ends after this time; flights that ended before it are left alone. It starts at the time of the last **successful** run (a run that was refused does not save its time, so the field does not remember it), or, if there has been no successful run, at the first take-off of the task (the task start plus the planning time).
*   **Takeoff Time:** The take-off time of the first flight the scheduler places. It cannot be earlier than Reschedule From. It starts at the first take-off of the task (the task start plus the planning time) for as long as that moment is still in the future, even if the task window has already begun. Once that moment has passed, it starts at now plus the planning time, rounded up to the minute, because a flight cannot be placed in the past (but never before Reschedule From). Both times are shown in the time zone of the contest, written beside the fields.
*   **Start Interval (min):** The least time between two take-offs. At least 1.
*   **Finish Interval (min):** The least time between two aircraft reaching the finish. At least 1. Together the start and the finish interval prevent overtaking: the aircraft that takes off first must also finish first, and at least this long before the next one. The scheduler uses each team's own flight time, so a faster aircraft is started later than a slower one if it would otherwise catch up.
*   **Aircraft Switch (min):** The time an aircraft needs between landing and taking off again with another crew.
*   **Tracker Switch (min):** The time between one flight landing and the next flight that uses the same tracker. It counts for a physical tracker and for the tracking app of a pilot or co-pilot alike, because the app's tracking id is a tracker too.
*   **Crew Switch (min):** The time a crew member needs between landing and taking off again in another team (a pilot who flies with two teams, for example).
*   **Tracker Lead Time (min):** How long before take-off the tracking starts, for example 15 minutes. It must be at most the Tracker Switch time (the same is fine). Tracking ends 5 minutes after the planned landing; the tracker is counted as in use until then.
*   **Also reschedule flights pilots booked themselves:** off by default. A flight a pilot booked in the app or on the website is then kept as it is and counts as a fixed flight, like a locked one. Tick the box to move such flights like the others (and delete them when their team is not ticked).

All times are whole minutes. If a setting is not valid, the message is written under that field and nothing is changed.

### Run Scheduler
Press **Run Scheduler**. This section describes the scheduling of navigation tasks. A **landing task** is not checked or confirmed: Run Scheduler applies at once, as before, the option for flights pilots booked themselves is not shown and has no effect there. For a navigation task the scheduler first works out what the run would do, without changing anything. If the run deletes flights or gives flights a new take-off time, a window lists them and you confirm before anything is changed: the flights that would be **deleted** first, in red, with the reason; then the flights that get a new time (old and new time); then the new flights, the flights that are kept, and the warnings. A run that only adds new flights needs no confirmation. What you confirm is what is made: the run is only made when the flights it deletes, the take-off time it gives every flight it moves or adds (old and new time), and the flights it keeps as they are are exactly what the window showed. If they are not (a flight was deleted, locked, booked or started since the check), nothing is changed, and the window shows what the run would do now for you to confirm. A change of a task setting after the check (the task's finish time, for example) does not by itself make the check out of date: what must still match is the list above. Separately, everything the run is planned from is read again under a lock just before it writes (every flight of this task, the teams and the settings), and if any of it changed between the planning and the writing of that one request, including a flight that started or another organiser's run, nothing is changed and the window shows what the run would do now, with its current warnings, for you to confirm. The scheduler plans around the flights of this task only: flights of other tasks are not part of the plan. A clash with another task (the same aircraft, pilot or tracker at an overlapping time) is shown as a warning after the check and after the run, and you must resolve it yourself; a flight of a task you are not allowed to open is only reported as another flight you do not have access to.

**Known limits.** The lock is taken by the writers that can lose an update of an existing flight's times (scheduling runs, a flight edit, the batch update, a GPX import and the start of a calculator). A change of the task's settings, or a flight added with Quick Add, that is saved in the moment between a run's last check and its commit is not part of that run's plan: it is seen by the next run and by the clash warnings. The live map is told of a changed flight at the moment it is saved, inside the transaction, so a batch update that is rolled back can show a change that was not kept until the next update of that flight corrects it.

The scheduler searches for the shortest schedule that obeys every rule, for at most about 20 seconds, and stops sooner when it is within 1 % of the best possible one. Among the shortest schedules it keeps the flights as close to their current times as it can, so a run where nothing has changed changes nothing, and adding one team moves as few other flights as possible. On a first run the slower aircraft take off first when that does not make the schedule longer. The scheduler only ever writes whole minutes: a flight that you moved to a time with seconds is placed on a whole minute by the run and listed in the confirmation as re-timed (for example 10:05:40 to 10:06:00); flights that are not moved (locked, flown, booked by the pilot) keep their time to the second and are planned around with their boundaries rounded outwards. If the schedule you have is already within about 5 minutes (or 2 %) of the shortest one the scheduler finds, it is kept, so a run where nothing changed changes nothing.

**What a run moves, keeps and deletes**
*   **Moved:** one not locked flight of a ticked team that ends after Reschedule From. The flight is kept, with its declaration, its contestant number and its **own** air speed, wind, minutes to the starting point, tracking service and tracker, and gets a new time. The planned duration uses those values. Only a value the scheduler cannot use (an air speed the wind makes impossible, a missing tracker) is replaced by the team's or the task's value, and the run says so. Predefined gate times follow the flight when only its take-off time moves.
*   **New:** a ticked team that has no flight yet gets one with the team's air speed and tracker and the task's wind and minutes to the starting point. New flights get the lowest free contestant numbers, in take-off order; a flight that exists keeps its number.
*   **Kept:** locked flights (they take part as fixed points the others are planned around), flights the pilots booked themselves (unless the box above is ticked), flights with an adaptive start, flights that ended before Reschedule From, and every flight where tracking has started or that has a track, a score or a gate passing. Such flights are never moved or deleted by a run, whatever you tick. Flights that ended before Reschedule From still count for the aircraft, crew and tracker they use: an aircraft that lands at 10:35 is not given a take-off at 10:40 when the aircraft switch time is 30 minutes.
*   **Deleted:** the not locked flights that end after Reschedule From of teams that are **not** ticked (pressing **None** and running deletes all of them, which is why the window asks), and the extra flights of a ticked team: a ticked team keeps one flight in a run (a flight booked by the pilot is kept besides it, see **Kept**). If it has a locked flight, that flight counts and its other not locked flights are deleted; if it has two or more not locked flights, one is moved and the others are deleted. A flight added with Quick Add is locked from the start, so a run keeps it (and counts it as the team's flight); double-click it on the timeline to unlock it when the scheduler may move it. Any other extra flight is listed in the confirmation: to keep it, cancel, lock it on the timeline and run again. The confirmation window lists every one of them.

**Tracking window of a flight.** However it is made (the scheduler, Quick Add or a pilot booking it), tracking closes 5 minutes after the planned landing, which includes the task's minutes to landing, and opens before take-off: the **Tracker Lead Time** of the scheduler decides that for flights the scheduler makes, while Quick Add and a pilot who books a flight without adaptive start always use 15 minutes. With adaptive start, tracking opens an hour before the starting point time, because the pilot chooses when to cross the starting line. A flight the run does not move (locked, flown, booked by the pilot, adaptive start, or ended before Reschedule From) keeps its tracking window as it is. Every flight the run moves or keeps in place as a ticked team's flight has its tracking window written again with the current lead time, even when its take-off time does not change: changing the lead from 15 to 20 minutes opens the tracking of those flights 5 minutes earlier.

### The timeline and the timetable
The timeline has one row per aircraft, and one bar per flight; flights of the same aircraft that overlap in time are stacked inside the row. A bar says the number and the pilot's last name; the whole crew, the aircraft, the times and what is special about the flight are in the tooltip. Bars that overtake another flight are marked. **All times on the page are in the time zone of the contest**, whatever the zone of your computer: the zone and its offset are written above the timeline (for example *Europe/Oslo (CEST, UTC+02:00)*), and the axis follows the change between winter and summer time.

Below the timeline the timetable lists every flight with its number, pilot, navigator, aircraft (registration and type), tracker (a device number, or the pilot's or co-pilot's app), planning, take-off, start point and landing time and airspeed. When the flights are on more than one day there is a date column. A flight with an **adaptive start** has no take-off time: its row says *from* the time tracking opens, *Adaptive* for the start point, and *by* the time tracking ends. A warning triangle next to a name means that the tracker, aircraft, pilot or co-pilot is also used by a flight in another task at an overlapping time; click it to see which kind of conflict it is and in which tasks.

### Printing and the CSV file
*   **Print start list** prints the timetable: a heading with the contest, the task, the date and the time zone, then the flights in 10.5 point type on landscape A4, with the column headings repeated on every page and no row split between two pages. The timeline, the settings and the buttons are not printed.
*   **Download CSV** gives the same list for a spreadsheet: one line per flight with the pilot, navigator, aircraft, aircraft type, tracker, times in the time zone of the contest, and a last column with the take-off (or for an adaptive start the start of tracking) as a full time with its offset (for example `2026-12-20T09:00:00+01:00`). The file is UTF-8 with a byte order mark, so Excel reads the names correctly. A name that begins with `=`, `+`, `-` or `@` gets a quote in front of it so that a spreadsheet does not run it as a formula.

### Adjusting by hand
*   **Move a flight:** click a flight to select it, then drag it along the timeline. It lands on a whole minute. A message appears with **Undo**, which puts the flight back to the times it had (with the same save as the move). The move is never blocked, but a warning appears under the settings if it breaks something: the flight is now before the current time or outside the task's window, or it breaks a rule the scheduler keeps, which the server checks with the intervals and switch times in the form: the start or finish interval, overtaking, or the switch time of the aircraft, tracker or crew (the pair of flights is named).
*   **Lock a flight:** select it and press **Lock** (the button changes to **Unlock**), or double-click it. A padlock appears, and the scheduler will not move or delete the flight.
*   **Without a mouse:** press Tab to reach the timeline, use the arrow keys to pick a flight, Enter to lock or unlock it and Delete to remove it. The Lock / Unlock and Delete buttons above the timeline work on a touch screen.
*   **Flights that lock themselves:** a flight where tracking has started or that has a track or a score (the bar shows a satellite dish) cannot be moved or removed on the timeline any more; and on tasks that need a declaration, a flight with a complete declaration locks itself.
*   **Delete a flight:** select it and press **Delete** (the button, or the key). You are asked to confirm, with the flight named. A locked flight must be unlocked first. A flight that has started, or has a track or a score, is not offered for removal on the timeline; delete it from its own contestant page if you really must.
*   **A changed time removes the old flight order:** when the take-off time (or the tracking window, speed or wind) of a flight changes, whether you move it or a run does, the flight order made earlier is removed, because it shows the old time. Nobody is told automatically: tell your pilots, and send the flight orders again from the task page.
*   **Quick Add:** a team that registers late can be added with **Quick Add** at the top of the navigation task page: choose the team and the time at the starting point. It does not run the scheduler, so the other flights stay as they are, and the new flight is locked so a later run keeps it.

### When the scheduler says no
If no schedule exists, nothing is changed and the reason is written under the form. When the cause is locked flights that cannot all hold, every clashing pair is named, for example: *"Stella Stall (#3) and Nils Navigator (#7) are both locked and take off 2 minutes apart; the start interval is 5 minutes."* Unlock one of them, move it, or loosen the setting. If the scheduler runs out of time before it finds a schedule, it says so; try again with fewer teams or smaller intervals and switch times.

### Warnings after a run
A run that worked can still need your attention. The warnings are collected in one panel under the form (and can be dismissed):
*   a pilot, aircraft or tracker of a new flight is also used in another task at an overlapping time; the other contest and task are named;
*   one or more flights land **after the finish time of the task**. The finish time does not limit the scheduler: it plans as many flights as needed and then tells you which flights end too late and by how much. Change the finish time of the task, use smaller intervals, or fly with fewer teams.

### Changing wind and times for several flights at once
On the navigation task page, **Batch update contestants** in the **Manage** menu opens a window that changes the wind and/or shifts the times of the flights you choose; it starts empty each time it is opened. The finish of a flight whose wind changed is worked out again (the tracking window described above), and the old flight order of a changed flight is removed like for a move. It is one operation under the contest's lock: if one flight cannot take the change (for example a wind that leaves no ground speed), nothing is changed and the message names the flight. Flights that have started, have a track or a score, or whose calculator is running are skipped and listed by name with the reason.

The airspeed of a single flight is changed in **Edit contestant** (click the pilot's name in the contestant list). When the air speed, the wind or the minutes to the starting point change and you have not changed the finish yourself, saving works out the finish again exactly as the batch update does, unless the flight has started or has a track or a score. Times keep their seconds.

### Clearing the contestants of a task
**Clear contestants** in the **Manage** menu removes the flights that have not flown. Flights that have started, have a track or a score, or whose calculator is running are kept with their tracks, scores and results, and are listed by name with the reason afterwards; the question before you confirm says so. The teams stay registered for the contest. To delete flown flights too, choose **Delete all contestants, flown ones too…**: it asks separately and deletes their tracks, scores and the team results of the task permanently.

### Updates during the competition
If a delay or a change of the teams makes a new plan necessary: lock every flight that has flown or whose time must not change, set **Reschedule From** to the time from which the plan may change, set **Takeoff Time** to the first take-off that can still be placed, check the ticks, and press **Run Scheduler** again.

---

## 5. Operational Controls

### Recalculation
Mistakes happen. If a pilot flies a task but later it is discovered that the wind was 10 knots instead of 5, or if a judge changes the task's scorecard, the flight can be scored again without a re-flight. Saving the scorecard does not replay flights: a penalty already logged for a flight keeps the value it was given. (A CIMA task does work its raw points and task scores out again at once from the logged penalties, with the new scorecard's starting points, maximum and scale; a penalty task only applies a changed initial score.) Recalculating replays the flight and logs its penalties again with the current values.
1.  Make the change: edit the contestant (click the team name in the task's list of contestants, for example to update the wind speed), or change the task's **Scorecard** and press **Save changes**.
2.  Open the flight's **Actions** menu in the task's list of contestants and choose one of the two recalculations:
    *   **Recalculate live track** loads the flight's track from the tracker again and scores it from the start. A flight whose track was uploaded as a GPX file is scored again from the uploaded track, which is kept. If the tracker has no positions for the flight (or cannot be reached) and there is no uploaded track, the recalculation is refused and nothing is changed.
    *   **Recalculate with new start time** asks for the starting-point time and scores the flight again from the uploaded track, or without one from the tracker's positions in the flight's tracking window for that time; when there are none, it is refused and nothing is changed. The field opens with the flight's current starting-point time: sent unchanged, the flight keeps its take-off, tracker start and finish times exactly. A changed time moves them: the take-off by the flight's own minutes to the starting point before it, the tracker start 10 minutes before take-off, and the finish from the new time.
3.  The recalculation is queued and the new score appears when it has run, usually after a few seconds. **Recalculate live track** is refused while the flight's calculator is running: stop it first if the flight is still live.

### Test flights
Before the day, you can see how a task will be scored without anybody flying it. Open the task, **Manage → Test flights…**, and ASLT makes up flights along the task's route and scores them like real ones:
*   **A flight without errors:** flies the task perfectly, so you can see what a clean score looks like.
*   **A flight with errors:** makes the errors you choose, for example one gate crossed 30 seconds late, a gate missed or a circle flown too wide. Pick the error type, fill in its values (which gate, how many seconds or metres) and add as many errors as you like. Which errors there are to choose from depends on the type of task; a few types have none, and then only the flight without errors can be made.

Tick what you want, set the start time and air speed if the suggestions do not suit, and press **Create test flights**. The window lists what each flight does, and below it the flights show as *Waiting to be scored*, *Being scored*, *Scored* with their score, or *Could not be scored* with the reason under it. A flight that could not be scored can be removed, or made again, which replaces it. The window refreshes this by itself while it is open. If the task starts in the future, the flights are placed a few hours back in time so that they can be scored, and the window says so.

The test flights are marked **Test flight** in the contestant list of the task and in the live map's lists.

Things to know:
*   A test flight is scored like any other contestant. In tasks where the scores are relative to the best flight, test flights change the other pilots' scores until they are removed.
*   Test flights do not count against the contest's contestant limit.
*   Creating test flights again replaces the ones that are there.
*   Remove them when you are done: **Manage → Test flights… → Remove test flights**, and confirm.

### Calculation Delay
To prevent "Live Cheating" (where a crew on the ground could watch a rival's track), you can set a **Calculation Delay**. 
*   A 30-minute delay means the public map and leaderboard only show data that is 30 minutes old.
*   The system still records in real-time but buffers the *display* of the results.
*   Set it when you add the task, or change it later under **Update task details → Calculation delay (minutes)**. It cannot be changed while flights are being tracked (from the opening of a tracking window until the window and the delay after it have ended), so that a shorter delay never reveals a flight in progress early. The delay never changes a score, only when it is shown.

### E-mail when contestants start or finish
For a task that contestants fly on their own at different times, for example one round of a season-long cup, you do not have to watch the map to know when results come in. Open the task, **Update task details**, and under *E-mail the contest managers* tick:
*   **When a contestant starts the task:** an e-mail with a link to the live map as soon as scoring of their flight starts.
*   **When a contestant has finished, with their score:** an e-mail about a minute after the flight ends, saying whether they crossed the finish line or their tracking window ran out, with the score calculated from the track.

For a screen at the airfield, or the map on air in a broadcast, the live map has two displays, chosen under *Display* in its settings or with `?display=screen` and `?display=broadcast` in the address: see [The Live Map](/docs/15_Live_Map#airfield-screens).

Everybody who can manage the contest gets the e-mails, except a manager who is flying the task themselves. Each contestant triggers each e-mail once: recalculating a track later does not send it again. Both are off by default.

---

## 6. Flight Order Configuration

The Flight Order is the document package (PDF) generated for each contestant. Contest Managers can customize this to fit the specific needs of the task.

### Key Settings
*   **Document Size & Orientation:** Choose between A3 or A4, and Portrait or Landscape.
*   **Map Zoom Level:** The default is **Zoom 12**, which is typically the best balance for navigation maps.
*   **Map Source:** Select from various providers (CyclOSM, satellite imagery, or your own uploaded maps).
*   **Annotations:** You can toggle minute marks and leg headings. When enabled, the generated map provides a "ready-to-fly" experience for the pilot.
*   **Aerial Photos:** You can configure the DPI, the zoom level, and the physical area (meters across) for turning point and observation photos. High-resolution photos help pilots identify targets during the flight.

---

## 7. User Uploaded Maps, Map Builder, and Permissions

Organizers can upload their own maps or compose custom map backgrounds directly in the browser using the **Map Builder**, and use them as backgrounds on the live tracking map, in the route editor, or within Flight Orders.

### Composing a Map with the Built-in Map Builder
Under **My maps → Create a map**, the **Map Builder** composes a custom `.mbtiles` map background in your browser from OpenStreetMap (worldwide) or official national vector data (such as IGN in Spain), combined with Mapterhorn shaded relief and optional contour lines:
1. **Select your full competition area first:** Draw a rectangle covering the entire competition area on the map (or click *Use current view*) and pick your zoom levels (for example, drawing at detail zoom **13** and including zoom **12** shrunk from it for uncluttered printed navigation maps).
2. **Experiment on a small test area (`3×3` tiles):** Click **Shrink to small test area (3×3 tiles)**. The builder remembers your full competition extent (shown as a dashed outline) while shrinking the active selection to a small center patch that generates in just a few seconds.
3. **Preview interactively & tune settings:** Click **Generate test preview**. When finished, pan and zoom the generated tiles directly on the map at 1:1 resolution, use the zoom buttons (`12`, `13`, …) at the top of the map to compare each generated zoom level, and adjust layers, shaded relief, or contours. Because downloaded data for the test patch is cached in memory, re-generating after a style tweak takes only a couple of seconds without re-downloading.
4. **Generate the full extent and save:** Once you are happy with the look, click **Restore & generate full map** to render the entire competition area, choose the default **Zoom for navigation maps**, and click **Save to My maps**.

### Map Uploads
*   **Formats:** Supports georeferenced map formats (`.mbtiles`).
*   **Size Limit:** The maximum allowed size for map uploads is **100 MB**. For larger maps, consider removing zoom levels or splitting the map into multiple parts.
*   **Recommended Zoom:** Experience shows that **zoom level 12** is typically the best for navigation maps.
*   **Source Preference:** You can set an uploaded map as the primary source for a task's Flight Order, overriding the global map defaults.

### Permissions and Security
ASLT utilizes a granular permission system to protect sensitive data.

*   **Contest Permissions:** 
    *   `change_contest`: Allows a user to edit the contest, manage teams, and run the scheduler.
    *   `view_contest`: Allows a user to see a private contest and take part in it, but not make changes.
    *   `delete_contest`: Allows a user to delete the contest, and to give or take away that right from others.
    *   Under *Contest access → Permissions* anybody who can change the contest gives others access: **view & take part**, **manage** or **manage & delete**. Only organizers (people who pressed *Become an Organizer*) can be given manage or manage & delete; anybody can be given view.
*   **Map Permissions:**
    *   **Unprotected Maps:** These are available for any organizer to use in their tasks.
    *   **Protected Maps:** Access is restricted to users who have explicit `view_useruploadedmap` permissions. 
    *   **Automatic Access:** Contest managers can automatically access maps uploaded by other staff members associated with the same contest.
*   **Public vs. Private:** Remember that setting a Navigation Task to `is_public=false` hides the tracks from public view, which is essential for maintaining the "quarantine" of pilots during a major event. Note that people who have access to a private contest (given individually or through a [squadron](/docs/13_Squadrons)) see all its tasks, also the private ones.
*   **Squadrons and series:** *Contest access → Squadrons* shares the contest with a group of people, see [Squadrons](/docs/13_Squadrons). *Contest access → Series* lets the contest count towards a cup or championship, see [Series](/docs/14_Series).
*   **Flight simulators:** Each navigation task has a "Flight simulators" setting. *Not allowed* (the default) ignores positions from flight simulators, so simulator pilots cannot disturb a real competition. *Allowed* accepts simulator flights under the normal rules and marks them with a SIM badge. *Simulator only* ignores real trackers and the app. A pilot booking a flight on the website has to say whether they will fly a real aircraft or a simulator; the MSFS client and the phone apps are recognised automatically. The setting takes effect within about a minute.
