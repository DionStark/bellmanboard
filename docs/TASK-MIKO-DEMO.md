# Task for Miko: a demo hotel the client can believe — 12.12.2026

> **Update 12.12 night: the simulator is fixed by Claude (SIM_VERSION 2),
> all seven points of Miko's audit.** Miko does not change demosim.py.
> What is left for Miko: enlarge the test hotel through the normal
> screens (room types too), back up, seed, check the numbers below, and
> report. Measured by Claude on a copy:
>
> - 60 rooms / 7 housekeepers: useful 77–82 % per room attendant (85 %
>   team), within standard 85 %, sent back 6 %, 16 rooms a day, longest
>   pause ≤ 33 min.
> - 20 rooms / 8 housekeepers: within 88 %, sent back 5 %, 12–15 rooms a
>   day.
>
> **What changed:**
>
> - The crew is sized from the work (standard minutes ÷ 400). There is no
>   "at least three" rule.
> - In a house of 6+ housekeepers the last two are the laundry and
>   public-area attendants, with one day off a week each. Everybody else
>   cleans rooms, so there are no zero-room days.
> - A rooms shift ends 5–9 minutes after the last room, never after
>   16:30.
> - 30 % of the board is free at dawn.
> - Walks between rooms take 2–6 minutes. Waits of 20+ minutes are
>   recorded as laundry help.
> - Occupancy is 72–78 % on weekdays and 86–91 % on weekends.
> - Sent back is 5.5 %.

**Owner decision (12.12):** Claude writes the code while there are tokens.
Miko reviews Claude's pushes and runs the server checks. The demo hotel is
the exception: it is Miko's task, because it runs on her server with her
data.

## The problem

The month the simulator seeds looks like a badly run hotel. In the
demo database that Claude reviewed on 12.12, Maria (Last 30 days) showed:

- useful time 52 %;
- 78 h "between rooms" a month, with a longest pause of 4 h 24 min;
- day bars that were mostly red "long pauses";
- "Rooms per day" jumping between 0 and 5;
- "Rooms per hour worked" of 0.36.

A hotel chain will read this as "staff idle half the day" or "the system
counts wrong". Either one kills the sale.

**Cause, in `bellmanboard/demosim.py` `_build_plan`:**

- The crew is too big for the board: `take = max(take, min(len(hks), 3))`
  plus up to two "extra hands".
- Every shift runs at least 7 h (`end = max(16:20+…, start + 7*60)`),
  whatever the work.
- So on a small board each housekeeper gets 1–4 rooms and waits the rest
  of the day.

## What to change

1. **Size of the hotel.** The test hotel should have **60 rooms on 4
   floors** (15 per floor, numbers 101–115 … 401–415).
   - Kinds: about 70 % standard, 20 % double/twin, 10 % suite.
   - Add rooms via the owner Connect-hotel screen or the room builder.
     Don't write rows by hand.
   - If more rooms cannot be added on this server, say so. Do not fake
     them.
2. **Crew from the work.** The number of housekeepers on rooms equals the
   board's standard minutes divided by about 400 (one housekeeper does
   about 13–15 rooms a day), rounded up.
   - Keep one on laundry and one on public areas only when 6 or more
     housekeepers exist.
   - Remove the "at least 3" rule.
3. **Shift ends when the work ends.** A rooms housekeeper's shift ends
   about 15–30 minutes after her last room (plus the break), and never
   later than 16:30.
   - If she finishes early, give her recorded help: laundry or a public
     area, through the app's own calls. Don't just leave her idle.
4. **Realistic gaps.**
   - Room to next room: 3–8 minutes, randomly.
   - At most one 15–25 minute pause a day for about a third of the days.
   - No gaps over 45 minutes except the lunch break (30 min).
5. **Release pacing stays** (`_paced_releases`), but rooms must already
   be free when the crew arrives. Seed about 30 % of the board as free
   at 7:30 (vacant dirty and early departures).
6. **Occupancy:** weekday 70–80 %, weekend 85–95 %. That gives roughly
   45–55 rooms to clean a day on 60 rooms.
7. Bump `SIM_VERSION` to 2, so plans already stored are not reused.

**Do not touch:**

- the guard (hotel id plus the exact name "Audit Test Hotel");
- `suppress_external`: no mail, push, webhooks or PMS from the demo;
- accounts, passwords and roles: read them, never change them;
- any other hotel.

## Target numbers (Last 30 days, Statistics)

| Where | Target |
|---|---|
| Overview → Useful time | 80–90 % |
| Overview → Within standard | 80–92 % |
| Overview → Rooms per cleaning hour | 2.0–3.5 |
| Person tab → Rooms per hour worked | 2.0–2.6 |
| Person tab → Between rooms | about 1 h per shift or less |
| Person tab → Longest pause | under 45 min |
| Person tab → day bars | mostly green and blue; red on a few days only |
| Rooms per day per housekeeper | 11–16, never 0 on a working day |
| Sent back by checks | 3–8 % |
| Team efficiency by day | 80–95 %, no day under 70 % |

## How to run

```
python3 tools/demo_hotel.py dry-run --db <db> --hotel-id <id>
# backup first
python3 tools/demo_hotel.py seed --db <db> --hotel-id <id> \
    --storage <uploads> --yes-rebuild-the-test-hotel
python3 tools/demo_hotel.py enable --db <db> --hotel-id <id>
```

## What to look at in the panel (and send screenshots to the owner)

Log in as the GM of the test hotel. Check these on the desktop and on a
phone:

1. **Today (`/` and `/m`).** People on shift and rooms in progress, not
   all zeros. Between 9:00 and 14:00 at least 3 rooms should be
   "Cleaning".
2. **Rooms (`/rooms`).** About 60 tiles in every colour. Floor plan shows
   4 floors.
3. **Statistics → Overview (Last 30 days).** The targets above.
4. **Statistics → Housekeepers → any person.** The day bars and the
   numbers above.
5. **Statistics → Maintenance, Operations, Reports.** No empty sections.
6. **Photos.** Photos of the day by room and by housekeeper.
7. **Housekeeper's phone** (log in as a housekeeper). She sees her
   rooms, never the times.

Report back:

- the numbers from the table, as they came out;
- screenshots of points 1–4;
- anything that still looks odd.

If a number is off target, change the simulator, not the statistics. If
you believe the statistics count wrong, write it down and Claude will
check.
