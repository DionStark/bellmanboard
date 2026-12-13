# Task for Miko: five demo hotels on one server, plus a full test — 12.12.2026

The owner wants to see how the platform carries a small chain:

- five demo hotels on one server;
- each hotel has a seeded month and a live day;
- then a full test.

First finish docs/TASK-MIKO-DEMO.md (realistic simulator). Every hotel
below uses that simulator. The targets there apply to each hotel.

## What changed in the code (Claude, 12.12)

`bellmanboard/demosim.py` now accepts the hotels named **exactly**:

- `Audit Test Hotel` (the existing one)
- `Demo Harbour Inn`
- `Demo Grand Central`
- `Demo Lakeside Resort`
- `Demo Airport Suites`
- `Demo Old Town Boutique`

The names must match letter for letter. A trailing space or different
capitals is refused, which a test checks. Any other hotel is never
touched. Do not rename a real hotel to one of these names.

## The five hotels

| Hotel | Rooms | Floors / buildings | Housekeepers | Character |
|---|---|---|---|---|
| Demo Harbour Inn | 40 | 4 floors | 4 | quiet business hotel |
| Demo Grand Central | 120 | 8 floors, 2 buildings (A, B) | 10 | big city hotel, many check-outs |
| Demo Lakeside Resort | 80 | 3 floors, 2 buildings | 7 | weekends full, many suites |
| Demo Airport Suites | 60 | 5 floors | 5 | early check-outs, short stays |
| Demo Old Town Boutique | 25 | 3 floors | 3 | small, VIP-heavy |

Each hotel needs these people, created through the normal screens:

- GM, FOM, EHK, HKS, CHECKER, MAINTENANCE ×2, FOS, STOREKEEPER,
  NIGHT_AUDITOR;
- the housekeepers above.

Use the same password pattern you use for the test hotel. Do not commit
it or send it in a chat.

**Time zones.** Use at least two different ones:

- Harbour Inn and Airport Suites: `America/Vancouver`;
- the rest: `America/Edmonton` or `America/Toronto`.

## Steps (per hotel)

1. Owner account → **Chain → Connect a hotel**: name exactly as above;
   floors, buildings and rooms; room types and standards.
2. **People → Staff**: create the roster above.
3. Back up the database.
4. Seed and enable:

```
python3 tools/demo_hotel.py dry-run --db <db> --hotel-id <id>
python3 tools/demo_hotel.py seed    --db <db> --hotel-id <id> \
    --storage <uploads> --yes-rebuild-the-test-hotel
python3 tools/demo_hotel.py enable  --db <db> --hotel-id <id>
python3 tools/demo_hotel.py status  --db <db> --hotel-id <id>
```

5. Do this for all five. Their live days are ticked every minute by the
   scheduler; nothing else is needed.

## Full test (all on the one server, all five live)

Write the results into docs/TESTS-FOR-MIKO.md under a new heading "Five
demo hotels 12.12", with numbers and screenshots.

### A. Isolation, the most important part

- Log in as the GM of each hotel: you see only your hotel. No names,
  rooms, photos, reports or notifications from the others.
- Try another hotel's ids in the address (`/rooms/<id>`,
  `/stats/person/<id>`, `/tickets/<id>`, `/photos/...`). You must get
  404 every time.
- Push and bell notifications: hotel A's events never reach hotel B's
  people.
- Daily automatic reports: each hotel gets only its own.
- Run `tools/qa_full.py` and `tools/qa_extreme.py` on a copy of the
  database. Zero failures.

### B. Load and speed

- Start `tools/qa_load.py` with all five live. Record p95 for:
  - the Rooms board;
  - Statistics → Overview (Last 30 days);
  - a person tab;
  - /m;
  - TV.
- Target: p95 under 1.5 s on the board and /m, under 3 s on Statistics.
  Anything slower: list the page and the time. Claude will optimise.
- Watch the server for one hour with all five ticking: CPU, memory,
  database size, no errors in /operator/errors.

### C. Each hotel works like a hotel (for every one of the five)

- **Today and Rooms**: tiles move through the day (to clean → cleaning
  → ready), people on shift and rooms in progress.
- **Housekeeper's phone**: rooms come one after another. She never sees
  times and never chooses rooms.
- **Checker's phone**: checks appear and send-backs return to the
  housekeeper.
- **Repairs**: tickets open and close, and planned maintenance is due.
- **Stock**: purchase list, a floor request, an order.
- **Shift log**: handover, day log, an incident, the night audit at
  night.
- **Statistics**: the targets from TASK-MIKO-DEMO.md, plus the bigger
  hotels show more rooms per day than the small ones.
- **Reports**: the daily brief arrives in the morning for that hotel
  only.

### D. Owner and chain

- The owner sees all five under Chain → Our hotels.
- Hotel checks (System) are green for all five.
- Turning one hotel's simulation off (`disable`) stops only that one.

### E. Design check on real devices

- Desktop 1440 and 1280 wide, an iPhone and one Android phone.
- Look for:
  - text cut off;
  - lines that wrap badly;
  - bars or charts overflowing;
  - different font sizes for the same kind of thing;
  - buttons too small to tap;
  - anything that scrolls sideways.
- Desktop hover bubbles must appear on menu sections, tabs, figures,
  card titles and action buttons.
- Send a screenshot of every problem, with the page address. **Report,
  do not fix.** Claude is the developer now and fixes them in code.

## Report back to the owner

- Five lines, one per hotel: rooms, people, useful time, within
  standard, rooms per housekeeper per day.
- Isolation: pass or fail, with details of any failure.
- Load numbers.
- The list of design problems with screenshots.
