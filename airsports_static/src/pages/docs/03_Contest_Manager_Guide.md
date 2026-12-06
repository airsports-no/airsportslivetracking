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

## 4. The Flight Scheduler Optimizer (Deep Dive)

Scheduling a 30-team competition with 10 shared aircraft and limited trackers is a complex mathematical problem. ASLT includes an advanced **Linear Programming Optimizer** to solve it.

### Scheduling Parameters
*   **Takeoff Interval (min):** Minimum gap between successive aircraft departures (to ensure safety and separation).
*   **Finish Interval (min):** Minimum gap between successive arrivals (to manage runway occupancy and judge capacity).
*   **Aircraft Switch Time (min):** The time required for a plane to land, taxi, swap crews, and refuel before its next mission.
*   **Crew Switch Time (min):** If a pilot is flying in multiple teams, this is the rest period required between flights.
*   **Tracker Switch Time (min):** The time required to physically move a tracker (like a Flymaster) from one aircraft to another.
*   **Tracker Lead Time (min):** This defines when the system starts recording. For example, a 15-minute lead time means the app starts tracking 15 minutes before the scheduled takeoff.
*   **Planning Time (min):** The time allocated for the crew to prepare their maps and flight plan.

### Using the Optimizer
1.  Go to the **"Contestant Schedule"** tab in your Navigation Task.
2.  Select **"Generate Schedule"**.
3.  **Algorithmic Greedy Solution:** This is the default. It quickly places teams in the first available slot.
4.  **Optimal Solution (Linear Programming):** Checking the **"Optimize"** box activates a mathematically rigorous solver. It doesn't just find *a* solution; it calculates the schedule that minimizes the total duration of the entire contest while respecting every single constraint.
5.  **Frozen Teams:** If a specific team *must* fly at a certain time (e.g., they have a maintenance slot or a VIP departure), you can "Freeze" their time before running the optimizer.

---

## 5. Operational Controls

### Recalculation
Mistakes happen. If a pilot flies a task but later it is discovered that the wind was 10 knots instead of 5, or if a judge wants to re-run the numbers with a different scorecard:
1.  Navigate to the **Contestant Track**.
2.  Adjust the task parameters (e.g., update the Wind Speed).
3.  Click **"Recalculate"**. The system re-processes the entire raw GPS track against the new rules without requiring a re-flight.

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
