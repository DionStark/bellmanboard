# Review of Miko's work — 12.12.2026

Scope: everything Miko built after the 09.12 handoff (push, daily reports,
hierarchy constructor, demo hotel month, statistics redesign, personal
tabs, maintenance statistics, room stock builder), plus a pass over the
whole codebase for duplication and dead code, and a design pass on desktop
and phone.

## Verdict

Solid work. Rights and hotel isolation are respected everywhere: every new
route checks a capability, and the service layer checks it a second time.
A crawl as hotel B's GM and front-office manager through 25 parametric
routes (ids 1–24) and all plain pages found **no leaks**. Daily reports
reuse the existing report-visibility rules instead of inventing new ones.
That is the right call.

The weak spots are typical for a fast refactor: one crash, metrics that
disagreed with each other, leftover code and copy-paste.

## Bugs found and fixed

| # | What | Effect | Fix |
|---|------|--------|-----|
| 1 | `_MONTHS` removed in the statistics refactor but still used by the Photos page | **Photos page crashed** as soon as a photo existed | import from charts; regression test |
| 2 | Useful time: the KPI and the day bars were computed differently | Maria: 58 % on top, about 11 % in the bars | one source (the day bars); laundry and public-area minutes placed in the bars |
| 3 | "Rooms per hour" meant two different things | 3.2 on Overview, 0.4 on Housekeepers | "per cleaning hour" and "per hour worked" |
| 4 | test_diskcare aged files from the wall clock | suite failed after 08.12 | test clock |

## Cleanup

- Dead code removed: about 20 functions and constants. These include 2FA
  leftovers (challenges, cookie), unused helpers in services, auth,
  remarks, reports, stats, modules, nightaudit, charts and opsconsole, the
  `webpanel.py` shim, and a stray `if True:`.
- The phone header existed in four copies (hkpages, mobilepages, fixpages,
  inspectpages). It is now one `phone_top`.
- Kind labels, status colours and month names each have one home now.
- pyflakes is clean and vulture shows no real leftovers.

## Design changes

- The **period picker** no longer takes half a phone screen: the date
  fields sit inside the Calendar chip, and the quick choices stay in
  sight.
- The **personal tab** was about 13,000 px tall on a phone and is now
  about 6,700. Only the newest week of day bars is shown, and older days
  sit under "Earlier days (N)". "Day by day" is newest first, with 7
  rows shown and the rest under "Show more". Longest pauses show the top 5.
- **Durations** are shown as "78 h 26 min" instead of "4706 min".
- The **desktop bell** is an icon with a counter, the same as on the
  phone, instead of a word-button among other buttons.
- The empty room board note spans the whole board.

Kept on purpose: Back on every screen and the colour system (both owner
decisions).

## For Miko

1. After any refactor that moves a constant, run `python3 -m pyflakes
   bellmanboard`. It would have caught bug 1 in a second.
2. A number shown in two places must come from one function. Otherwise
   the client will see two different answers.
3. Two metrics must never share one label.
4. Before copying a helper into a new file, import it from where it
   already lives.
5. Tests must use `clock.now_utc()`, never `time.time()`.
6. Long lists on a phone: show the top few and fold the rest under
   `<details>`.
