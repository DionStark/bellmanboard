"""QA2 next-block part 2: 25% inspection with photos, photo remark matrix,
remarks to places/departments, phone-queue photos, photo clean-up,
/m/state load.  LOCAL fixtures only; never contacts production.

Run:  ~/workspace/qa-venv/bin/python tools/qa_nb_remarks.py
One PASS/FAIL line per sub-check, printed and written to the log file
named in BB_QA_LOG (default /tmp/qa_nb_remarks.log).
"""
import os
import re
import statistics
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")
os.environ.setdefault("BB_COOKIE_SECURE", "0")

from helpers import JPEG, Client, acct, load_board, make_fixture, start_server  # noqa: E402
from bellmanboard import auth, backup, clock, diskcare, hk, remarks, services  # noqa: E402

LOG_PATH = os.environ.get(
    "BB_QA_LOG", "/tmp/qa_nb_remarks.log")
_lines = []
_counter = [0]


def log(line):
    _lines.append(line)
    print(line, flush=True)


def check(name, ok, evidence):
    _counter[0] += 1
    log("%s  %s — %s" % ("PASS" if ok else "FAIL", name, evidence))
    return ok


def photo(storage, tag):
    _counter[0] += 1
    name = "qa-%s-%d.jpg" % (tag, _counter[0])
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(JPEG)
    return (name, "image/jpeg")


def a(conn, ids, key):
    return acct(conn, ids[key])


def clean_current_room(conn, hk_acct, storage, tag):
    """App flow: current room -> start -> photos until it finishes."""
    room, _mode = hk.current(conn, hk_acct)
    if room is None:
        return None
    hk.start_room(conn, hk_acct, room["id"])
    need_b, need_a = hk.photos_needed(room["kind"])
    for _i in range(need_b + need_a):
        hk.add_photos(conn, hk_acct, room["id"],
                      [photo(storage, tag)])
    if need_b + need_a == 0:
        hk.stop_room(conn, hk_acct, room["id"])
    return room["id"]


def clean_all(conn, hk_accts, storage, tag):
    done = []
    guard = 0
    while True:
        guard += 1
        if guard > 500:
            break
        progressed = False
        for h in hk_accts:
            rid = clean_current_room(conn, h, storage, tag)
            if rid is not None:
                done.append(rid)
                progressed = True
        if not progressed:
            break
    return done


Q = {"X-BB-Queue": "1"}

# ------------------------------------------------------------ section 1
def section1():
    log("== 1. 25% INSPECTION WITH PHOTOS ==")
    conn, ids = make_fixture()
    storage = os.path.join(ids["_tmp"], "uploads")
    try:
        owner = a(conn, ids, "owner")
        services.set_hotel_role_enabled(conn, owner, ids["hotel"],
                                        "CHECKER", False)
        pct = services.inspect_percent(conn, ids["hotel"])
        check("1.0 no Room Checker -> inspect share is 25%",
              pct == 25, "inspect_percent=%s" % pct)
        gm = a(conn, ids, "gm")
        services.add_room_range(conn, a(conn, ids, "owner"), "", 107, 126, "Main", "1",
                                hotel_id=ids["hotel"])
        text = "\n".join("%d checkout" % n for n in range(101, 127))
        board = load_board(conn, ids, text)
        maria, anna = a(conn, ids, "maria"), a(conn, ids, "anna")
        hk.start_shift(conn, maria, "rooms")
        hk.start_shift(conn, anna, "rooms")
        cleaned = clean_all(conn, [maria, anna], storage, "s1")
        rows = conn.execute(
            "SELECT status, inspect_required FROM day_rooms WHERE "
            "hotel_id=? AND status IN ('done','awaiting_check')",
            (ids["hotel"],)).fetchall()
        total = len(rows)
        picked = sum(r["inspect_required"] for r in rows)
        share = (100.0 * picked / total) if total else 0.0
        check("1.1 cleaned rooms all finished a cleaning flow",
              total == len(board) and len(cleaned) >= total,
              "cleaned=%d finished=%d of %d board rooms"
              % (len(cleaned), total, len(board)))
        check("1.2 ~25% of cleaned rooms selected for inspection",
              total > 0 and 15.0 <= share <= 45.0,
              "picked=%d/%d = %.1f%%" % (picked, total, share))
        waiting = conn.execute(
            "SELECT dr.id, r.number FROM day_rooms dr JOIN rooms r ON "
            "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.status="
            "'awaiting_check' LIMIT 1", (ids["hotel"],)).fetchone()
        check("1.3 a selected room is NOT ready for sale before check",
              waiting is not None,
              "room %s board/PMS-facing status=awaiting_check (not "
              "'done'); PMS writeback rows are only queued when a PMS "
              "connection with writeback is configured — the fixture "
              "has none, so the board status is the sale state"
              % (waiting["number"] if waiting else "?"))
        # manager confirms with photos via /inspect; the photo goes
        # through the phone queue (client_id) and is sent twice
        server, port = start_server(ids["_db"])
        try:
            c = Client(port)
            c.login("ehk@test.example")
            c.request("GET", "/inspect/%d" % waiting["id"])
            for _ in range(2):
                st, body, _h, _d = c.upload(
                    "/inspect/photo",
                    {"id": waiting["id"], "client_id": "insp-queue-1"},
                    {"photos": ("chk.jpg", JPEG)}, Q)
            n_insp = conn.execute(
                "SELECT COUNT(*) FROM clean_photos WHERE day_room_id=? "
                "AND phase='inspection'", (waiting["id"],)).fetchone()[0]
            check("1.4 inspection photo via phone queue arrives once "
                  "when sent twice (offline-then-send simulated by "
                  "holding the request, then queue send x2)",
                  st == 200 and n_insp == 1,
                  "last queue answer status=%s, inspection photos=%d"
                  % (st, n_insp))
            st, _b, _h, _d = c.post("/inspect/decide",
                                    {"id": waiting["id"], "result": "pass"})
            status = conn.execute(
                "SELECT status FROM day_rooms WHERE id=?",
                (waiting["id"],)).fetchone()[0]
            check("1.5 after manager check with photo the room is ready "
                  "for sale", st == 303 and status == "done",
                  "decide status=%s room status=%s (awaiting_check -> "
                  "done is the ready-for-sale transition; a PMS "
                  "'inspected' writeback would be queued only with a "
                  "configured PMS connection)" % (st, status))
        finally:
            server.shutdown()
            server.server_close()
    finally:
        conn.close()
    # ---- share over a simulated month (stayovers: no photos needed,
    # the finish_clean inspection pick is the same code path)
    conn, ids = make_fixture()
    storage = os.path.join(ids["_tmp"], "uploads")
    try:
        owner = a(conn, ids, "owner")
        services.set_hotel_role_enabled(conn, owner, ids["hotel"],
                                        "CHECKER", False)
        gm = a(conn, ids, "gm")
        services.add_room_range(conn, a(conn, ids, "owner"), "", 107, 110, "Main", "1",
                                hotel_id=ids["hotel"])
        maria, anna = a(conn, ids, "maria"), a(conn, ids, "anna")
        t0 = time.time()
        days_done, tot, pick = 0, 0, 0
        for d in range(30):
            if time.time() - t0 > 240:
                break
            clock.set_now(datetime(2026, 12, 8, 18, 0,
                                   tzinfo=timezone.utc)
                          + timedelta(days=d))
            day = clock.hotel_today(conn, ids["hotel"])
            text = "\n".join("%d stayover" % n for n in range(101, 111))
            services.load_day(conn, gm, day,
                              services.parse_manual_day(text))
            for h in (maria, anna):
                if not hk.open_shift(conn, h):
                    hk.start_shift(conn, h, "rooms")
            clean_all(conn, [maria, anna], storage, "s1m")
            r = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(inspect_required),0) "
                "AS k FROM day_rooms WHERE hotel_id=? AND date=? AND "
                "status IN ('done','awaiting_check')",
                (ids["hotel"], day)).fetchone()
            tot += r["n"]
            pick += r["k"]
            days_done += 1
            for h in (maria, anna):
                try:
                    hk.end_shift(conn, h)
                except ValueError:
                    conn.execute("UPDATE shifts SET ended_at=? WHERE "
                                 "account_id=? AND ended_at IS NULL",
                                 (clock.iso(), h["id"]))
                    conn.commit()
        clock.set_now(None)
        share = (100.0 * pick / tot) if tot else 0.0
        if days_done == 30:
            check("1.6 inspection share over 30 simulated days",
                  18.0 <= share <= 35.0,
                  "days=30 finished=%d picked=%d share=%.1f%% elapsed=%.0fs"
                  % (tot, pick, share, time.time() - t0))
        else:
            check("1.6 inspection share over a simulated month",
                  False,
                  "NOT COVERED: only %d/30 days ran in the time budget "
                  "(finished=%d picked=%d share=%.1f%%); multi-day "
                  "sample reported instead" % (days_done, tot, pick, share))
    finally:
        clock.set_now(None)
        conn.close()


# ------------------------------------------------------------ section 2
def section2():
    log("== 2. PHOTO REMARK MATRIX ==")
    conn, ids = make_fixture()
    storage = os.path.join(ids["_tmp"], "uploads")
    board = load_board(conn, ids)
    server, port = start_server(ids["_db"])
    try:
        # (a) to Maintenance person -> ticket with photo; close rules
        ehk = a(conn, ids, "ehk")
        room101 = board["101"]["room_id"]
        rid = remarks.create(conn, ehk, storage, "Leaking tap",
                             photo(storage, "s2a"), "person:%d"
                             % ids["ivanov"], room101)
        r = remarks.get_row(conn, rid)
        t = conn.execute("SELECT * FROM tickets WHERE id=?",
                         (r["ticket_id"],)).fetchone()
        n_tp = conn.execute("SELECT COUNT(*) FROM ticket_photos WHERE "
                            "ticket_id=?", (t["id"],)).fetchone()[0]
        check("2a.1 remark to Maintenance creates ticket carrying the "
              "photo, assigned to the chosen person",
              t is not None and t["assignee_id"] == ids["ivanov"]
              and t["room_id"] == room101 and n_tp == 1,
              "ticket=%s assignee=%s ticket_photos=%d"
              % (t["id"] if t else None, t["assignee_id"] if t else None,
                 n_tp))
        iv = Client(port)
        iv.login("ivanov@test.example")
        iv.request("GET", "/fix/%d" % t["id"])
        iv.post("/fix/done", {"id": t["id"]})
        tstat = conn.execute("SELECT status FROM tickets WHERE id=?",
                             (t["id"],)).fetchone()[0]
        check("2a.2 closing the ticket WITHOUT a photo is refused",
              tstat != "closed"
              and remarks.get_row(conn, rid)["status"] == "open",
              "ticket status after photo-less close=%s remark=open"
              % tstat)
        st, _b, _h, _d = iv.upload("/fix/done", {"id": t["id"]},
                                   {"photo": ("fix.jpg", JPEG)})
        tstat = conn.execute("SELECT status FROM tickets WHERE id=?",
                             (t["id"],)).fetchone()[0]
        check("2a.3 closing WITH a photo closes ticket and fixes remark",
              st == 303 and tstat == "closed"
              and remarks.get_row(conn, rid)["status"] == "fixed",
              "close status=%s ticket=%s remark=%s"
              % (st, tstat, remarks.get_row(conn, rid)["status"]))
        # (e) notifications + outbox on a fresh remark (fom -> ivanov)
        fom = a(conn, ids, "fom")
        base_out = conn.execute("SELECT COUNT(*) FROM mail_outbox"
                                ).fetchone()[0]
        rid_e = remarks.create(conn, fom, storage, "Broken lamp",
                               photo(storage, "s2e"), "person:%d"
                               % ids["ivanov"], board["103"]["room_id"])
        n_iv = conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                            "account_id=?", (ids["ivanov"],)).fetchone()[0]
        n_ehk = conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                             "account_id=?", (ids["ehk"],)).fetchone()[0]
        out1 = conn.execute("SELECT COUNT(*) FROM mail_outbox"
                            ).fetchone()[0] - base_out
        remarks.fix(conn, a(conn, ids, "ivanov"), rid_e,
                    photo(storage, "s2e-fix"))
        n_fom = conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                             "account_id=? AND text LIKE 'Fixed by%'",
                             (ids["fom"],)).fetchone()[0]
        out2 = conn.execute("SELECT COUNT(*) FROM mail_outbox"
                            ).fetchone()[0] - base_out
        check("2e notifications: assignee + his manager on create, "
              "sender on fix; e-mails queued in outbox",
              n_iv >= 1 and n_ehk >= 1 and n_fom == 1 and out1 == 2
              and out2 == 3,
              "assignee notif=%d manager(EHK) notif=%d sender fixed-by "
              "notif=%d outbox rows +%d on create, +%d after fix"
              % (n_iv, n_ehk, n_fom, out1, out2))
        # (b) to a housekeeper with a room -> redo first in her list
        dr = board["102"]
        conn.execute("UPDATE day_rooms SET status='done' WHERE id=?",
                     (dr["id"],))
        conn.commit()
        rid_b = remarks.create(conn, a(conn, ids, "hks"), storage,
                               "Hair in the bathroom",
                               photo(storage, "s2b"), "person:%d"
                               % ids["maria"], dr["room_id"])
        maria = a(conn, ids, "maria")
        hk.start_shift(conn, maria, "rooms")
        q = hk.my_queue(conn, maria)
        first_ok = bool(q) and q[0]["id"] == dr["id"] and q[0]["priority"] == 1
        clean_current_room(conn, maria, storage, "s2b")
        check("2b remark to housekeeper: room jumps first in her list "
              "with the redo; finishing it fixes the remark",
              first_ok
              and remarks.get_row(conn, rid_b)["status"] == "fixed",
              "queue first=%s priority=%s remark=%s"
              % (q[0]["number"] if q else None,
                 q[0]["priority"] if q else None,
                 remarks.get_row(conn, rid_b)["status"]))
        hk.end_shift(conn, maria)
        # (c) room another housekeeper is cleaning now is refused
        dr104 = board["104"]
        conn.execute("UPDATE day_rooms SET status='in_progress', "
                     "assignee_id=? WHERE id=?",
                     (ids["anna"], dr104["id"]))
        conn.commit()
        refused = False
        try:
            remarks.create(conn, a(conn, ids, "hks"), storage, "Redo",
                           photo(storage, "s2c"), "person:%d"
                           % ids["maria"], dr104["room_id"])
        except ValueError:
            refused = True
        check("2c remark for a room another housekeeper is cleaning "
              "is refused", refused, "create raised ValueError=%s" % refused)
        conn.execute("UPDATE day_rooms SET status='pending', "
                     "assignee_id=NULL WHERE id=?", (dr104["id"],))
        conn.commit()
        # (d) plain remark fixed with photo from /m and from hk app
        rid_m = remarks.create(conn, fom, storage, "Lobby lamp off",
                               photo(storage, "s2d"), "person:%d"
                               % ids["gss"])
        g = Client(port)
        g.login("gss@test.example")
        g.request("GET", "/m/remarks/%d" % rid_m)
        st, _b, _h, _d = g.upload("/m/remarks/fix", {"id": rid_m},
                                  {"photo": ("f.jpg", JPEG)})
        ok_m = remarks.get_row(conn, rid_m)["status"] == "fixed"
        rid_h = remarks.create(conn, fom, storage, "Corridor scuff",
                               photo(storage, "s2d2"), "person:%d"
                               % ids["maria"])
        mc = Client(port)
        mc.login("maria")
        mc.request("GET", "/hk")
        st2, _b, _h, _d = mc.upload("/m/remarks/fix", {"id": rid_h},
                                    {"photo": ("f.jpg", JPEG)})
        ok_h = remarks.get_row(conn, rid_h)["status"] == "fixed"
        check("2d plain remark fixed with a photo from manager phone "
              "(/m) and from the housekeeper app",
              ok_m and ok_h and st == 303 and st2 == 303,
              "/m fix status=%s remark=%s; hk fix status=%s remark=%s"
              % (st, "fixed" if ok_m else "open", st2,
                 "fixed" if ok_h else "open"))
        # (f) other hotel never offered, forged value refused
        _teams, people = remarks.recipients(conn, fom)
        offered_b = "person:%d" % ids["fom_b"] in [p[0] for p in people]
        forged = False
        try:
            remarks.create(conn, fom, storage, "x", photo(storage, "s2f"),
                           "person:%d" % ids["fom_b"])
        except LookupError:
            forged = True
        check("2f another hotel's people never offered; forged form "
              "value refused", not offered_b and forged,
              "fom_b offered=%s forged create LookupError=%s"
              % (offered_b, forged))
        # (g) other hotel's remark photo URL -> 404 for hotel A user
        rid_a = remarks.create(conn, fom, storage, "A-hotel remark",
                               photo(storage, "s2g"), "person:%d"
                               % ids["gss"])
        pid = conn.execute("SELECT id FROM remark_photos WHERE "
                           "remark_id=?", (rid_a,)).fetchone()[0]
        gb = Client(port)
        gb.login("gm_b@test.example")
        st_b, _b, _h, _d = gb.request(
            "GET", "/m/remarks/%d/photo/remark/%d" % (rid_a, pid))
        st_a, _b, _h, _d = g.request(
            "GET", "/m/remarks/%d/photo/remark/%d" % (rid_a, pid))
        check("2g photo URL of hotel A's remark answers 404 for a "
              "signed-in user of hotel B (200 for hotel A)",
              st_b == 404 and st_a == 200,
              "hotel B GET=%s hotel A GET=%s" % (st_b, st_a))
    finally:
        server.shutdown()
        server.server_close()
        conn.close()


# ------------------------------------------------------------ section 3
def section3():
    log("== 3. REMARKS TO PLACES / DEPARTMENTS ==")
    conn, ids = make_fixture()
    storage = os.path.join(ids["_tmp"], "uploads")
    load_board(conn, ids)
    try:
        fom = a(conn, ids, "fom")
        gm = a(conn, ids, "gm")
        teams0, _p = remarks.recipients(conn, fom)
        keys0 = [t[0] for t in teams0]
        hidden0 = [k for k in ("team:public_areas", "team:laundry")
                   if k not in keys0]
        present0 = [k for k in keys0]
        check("3.1 departments with people offered, empty ones hidden",
              hidden0 == ["team:public_areas", "team:laundry"]
              and "team:maintenance" in keys0
              and "team:housekeeping" in keys0,
              "offered=%s hidden=%s" % (present0, hidden0))
        hk.add_task(conn, gm, "area", "Lobby")
        zone_id = conn.execute("SELECT id FROM hk_tasks WHERE hotel_id=? "
                               "AND name='Lobby'",
                               (ids["hotel"],)).fetchone()["id"]
        maria = a(conn, ids, "maria")
        hk.start_shift(conn, maria, "areas")
        room_id, place = remarks.resolve_where(
            conn, ids["hotel"], "zone:%d" % zone_id, "by the lift")
        rid = remarks.create(conn, fom, storage, "Sofa stained",
                             photo(storage, "s3"), "team:public_areas",
                             room_id, place=place)
        mine_before = [r["id"] for r in
                       remarks.open_for_housekeeper(conn, maria)]
        hk.switch_activity(conn, maria, "laundry")
        mine_after = [r["id"] for r in
                      remarks.open_for_housekeeper(conn, maria)]
        anna = a(conn, ids, "anna")
        hk.start_shift(conn, anna, "areas")
        mine_anna = [r["id"] for r in
                     remarks.open_for_housekeeper(conn, anna)]
        teams1, _p = remarks.recipients(conn, fom)
        keys1 = [t[0] for t in teams1]
        check("3.2 Public areas remark follows who is on that activity "
              "NOW (rule: team remarks are not pinned to a person; they "
              "are visible to whoever currently holds the activity)",
              rid in mine_before and rid not in mine_after
              and rid in mine_anna and "team:laundry" in keys1,
              "creator-side: maria(areas) sees=%s; after switch to "
              "laundry maria sees=%s; anna(areas) sees=%s; laundry team "
              "now offered=%s"
              % (rid in mine_before, rid in mine_after,
                 rid in mine_anna, "team:laundry" in keys1))
        # forged zone of another hotel
        gm_b = a(conn, ids, "gm_b")
        hk.add_task(conn, gm_b, "area", "Pool")
        pool = conn.execute("SELECT id FROM hk_tasks WHERE name='Pool'"
                            ).fetchone()["id"]
        forged = False
        try:
            remarks.resolve_where(conn, ids["hotel"], "zone:%d" % pool)
        except LookupError:
            forged = True
        check("3.3 zone of another hotel via forged form value refused",
              forged, "resolve_where LookupError=%s" % forged)
        # 'where exactly' free text of 120+ chars in full
        detail = "D" * 130
        _r, place2 = remarks.resolve_where(
            conn, ids["hotel"], "zone:%d" % zone_id, detail)
        rid2 = remarks.create(conn, fom, storage, "Long detail test",
                              photo(storage, "s3b"), "team:public_areas",
                              None, place=place2)
        stored_place = remarks.get_row(conn, rid2)["place"]
        check("3.4 'Where exactly' free text of 120+ chars accepted and "
              "shown in full", detail in stored_place,
              "sent %d chars, stored place=%r (len %d)"
              % (len(detail), stored_place[:40] + "...",
                 len(stored_place or "")))
        # French UI labels
        conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                     (ids["fom"],))
        conn.commit()
        server, port = start_server(ids["_db"])
        try:
            c = Client(port)
            c.login("fom@test.example")
            st, body, _h, _d = c.request("GET", "/m/remark")
            fr_ok = ("Remarque photo" in body and "Buanderie" in body
                     and "Réception" in body and "Où" in body)
            check("3.5 French UI: places/departments labels render in "
                  "French on /m/remark", st == 200 and fr_ok,
                  "status=%s 'Remarque photo'=%s 'Buanderie'=%s "
                  "'Réception'=%s" % (st, "Remarque photo" in body,
                                      "Buanderie" in body,
                                      "Réception" in body))
        finally:
            server.shutdown()
            server.server_close()
    finally:
        conn.close()


# ------------------------------------------------------------ section 4
def section4():
    log("== 4. PHONE QUEUE (remarks) ==")
    conn, ids = make_fixture()
    load_board(conn, ids)
    server, port = start_server(ids["_db"])
    storage = server.app.storage_dir
    try:
        c = Client(port)
        c.login("ehk@test.example")
        c.request("GET", "/m/remark")
        # offline: the photo sits in the phone queue (not sent). Then it
        # is sent twice with the same client_id.
        files0 = len(os.listdir(storage))
        st1, body1, _h, _d = c.upload(
            "/m/remark", {"text": "Queued remark", "target":
                          "team:guestservice", "where": "",
                          "client_id": "rem-q1"},
            {"photo": ("q.jpg", JPEG)}, Q)
        st2, body2, _h, _d = c.upload(
            "/m/remark", {"text": "Queued remark", "target":
                          "team:guestservice", "where": "",
                          "client_id": "rem-q1"},
            {"photo": ("q.jpg", JPEG)}, Q)
        n_rem = conn.execute("SELECT COUNT(*) FROM remarks WHERE "
                             "client_id='rem-q1'").fetchone()[0]
        rid = conn.execute("SELECT id FROM remarks WHERE client_id="
                           "'rem-q1'").fetchone()
        n_ph = conn.execute("SELECT COUNT(*) FROM remark_photos WHERE "
                            "remark_id=?", (rid[0],)).fetchone()[0] \
            if rid else -1
        files1 = len(os.listdir(storage))
        check("4.1 queued remark photo sent twice -> exactly one "
              "remark/photo, no orphan file",
              n_rem == 1 and n_ph == 1 and files1 == files0 + 1
              and '"duplicate"' in body2,
              "answers %s/%s remarks=%d remark_photos=%d storage files "
              "%d->%d" % (st1, st2, n_rem, n_ph, files0, files1))
        # logout while a photo is queued, then send
        c.post("/logout", {})
        files_before = len(os.listdir(storage))
        gone = Client(port)
        gone.csrf = c.csrf
        st3, body3, _h, _d = gone.upload(
            "/m/remark", {"text": "After logout", "target":
                          "team:maintenance", "where": "",
                          "client_id": "rem-q2"},
            {"photo": ("q2.jpg", JPEG)}, Q)
        n2 = conn.execute("SELECT COUNT(*) FROM remarks WHERE "
                          "client_id='rem-q2'").fetchone()[0]
        files_mid = len(os.listdir(storage))
        c2 = Client(port)
        c2.login("ehk@test.example")
        c2.request("GET", "/m/remark")
        st4, body4, _h, _d = c2.upload(
            "/m/remark", {"text": "After logout", "target":
                          "team:maintenance", "where": "",
                          "client_id": "rem-q2"},
            {"photo": ("q2.jpg", JPEG)}, Q)
        n2b = conn.execute("SELECT COUNT(*) FROM remarks WHERE "
                           "client_id='rem-q2'").fetchone()[0]
        check("4.2 logout while queued, then send: graceful 401 "
              "'login' answer, nothing stored; after re-login the same "
              "photo goes through exactly once, no crash/duplicate/"
              "orphan",
              st3 == 401 and '"login"' in body3 and n2 == 0
              and files_mid == files_before and st4 == 200
              and n2b == 1,
              "logged-out send=%s body=%s remarks=%d files unchanged=%s; "
              "after re-login send=%s remarks=%d"
              % (st3, body3.strip()[:60], n2,
                 files_mid == files_before, st4, n2b))
    finally:
        server.shutdown()
        server.server_close()
        conn.close()


# ------------------------------------------------------------ section 5
def section5():
    log("== 5. PHOTO CLEAN-UP / BACKUP / HOTEL DELETE ==")
    conn, ids = make_fixture()
    storage = os.path.join(ids["_tmp"], "uploads")
    load_board(conn, ids)
    fom = a(conn, ids, "fom")
    try:
        rid_open = remarks.create(conn, fom, storage, "Open remark",
                                  photo(storage, "s5open"), "person:%d"
                                  % ids["gss"])
        rid_fix = remarks.create(conn, fom, storage, "Soon fixed",
                                 photo(storage, "s5fix"), "person:%d"
                                 % ids["gss"])
        open_files = [r["stored_name"] for r in conn.execute(
            "SELECT stored_name FROM remark_photos WHERE remark_id=?",
            (rid_open,))]
        # jump 8 days and run the scheduler cleanup path
        clock.set_now(datetime(2026, 12, 16, 18, 0,
                               tzinfo=timezone.utc))
        diskcare.cleanup(conn, ids["_db"], storage,
                         os.path.join(ids["_tmp"], "backups"))
        survive = all(os.path.isfile(os.path.join(storage, f))
                      for f in open_files)
        check("5.1 an open remark's photos survive cleanup after 7+ "
              "days", survive, "open remark files present=%s" % survive)
        remarks.fix(conn, a(conn, ids, "gss"), rid_fix,
                    photo(storage, "s5fix2"))
        fix_files = [r["stored_name"] for r in conn.execute(
            "SELECT stored_name FROM remark_photos WHERE remark_id=?",
            (rid_fix,))]
        clock.set_now(datetime(2026, 12, 24, 18, 0,
                               tzinfo=timezone.utc))
        diskcare.cleanup(conn, ids["_db"], storage,
                         os.path.join(ids["_tmp"], "backups"))
        gone = all(not os.path.isfile(os.path.join(storage, f))
                   for f in fix_files)
        rows_left = conn.execute("SELECT COUNT(*) FROM remark_photos "
                                 "WHERE remark_id=?",
                                 (rid_fix,)).fetchone()[0]
        check("5.2 after the remark is fixed, +7 days and cleanup "
              "deletes its photos", gone and rows_left == 0,
              "files gone=%s remark_photos rows left=%d" % (gone,
                                                             rows_left))
        clock.set_now(None)
        # backup bundle contains the open remark's photo
        conn.commit()
        bdir = os.path.join(ids["_tmp"], "backups2")
        bundle = backup.make_backup(ids["_db"], bdir, keep=0,
                                    storage_dir=storage)
        info = backup.verify(bundle)
        names = set()
        import tarfile
        with tarfile.open(bundle) as tar:
            names = {m.name for m in tar.getmembers()}
        has = all(("files/" + f) in names for f in open_files)
        check("5.3 backup bundle contains an open remark's photo",
              has and info["files"] >= len(open_files),
              "bundle files=%d open-remark photo in bundle=%s"
              % (info["files"], has))
        # one-hotel restore into a fresh DB brings remark + photo back
        conn2, ids2 = make_fixture()
        storage2 = os.path.join(ids2["_tmp"], "uploads")
        os.makedirs(storage2, exist_ok=True)
        try:
            res = backup.restore_hotel(bundle, ids2["_db"], storage2,
                                        ids["hotel"],
                                        backup_dir=os.path.join(
                                            ids2["_tmp"], "backups"))
            got = conn2.execute("SELECT text FROM remarks WHERE id=?",
                                (rid_open,)).fetchone()
            back_files = all(os.path.isfile(os.path.join(storage2, f))
                             for f in open_files)
            check("5.4 one-hotel restore into a fresh DB brings the "
                  "remark + photo back",
                  got is not None and "Open remark" in got[0]
                  and back_files,
                  "restored remark=%s photo files present=%s "
                  "restore files copied=%d"
                  % (got[0] if got else None, back_files, res["files"]))
        finally:
            conn2.close()
    finally:
        clock.set_now(None)
        conn.close()
    # deleting a hotel removes its remark photo files from live storage
    conn, ids = make_fixture()
    load_board(conn, ids)
    server, port = start_server(ids["_db"])
    storage = server.app.storage_dir
    try:
        gm_b = a(conn, ids, "gm_b")
        rid_b = remarks.create(conn, gm_b, storage, "Hotel B remark",
                               photo(storage, "s5b"), "person:%d"
                               % ids["fom_b"])
        b_files = [r["stored_name"] for r in conn.execute(
            "SELECT stored_name FROM remark_photos WHERE remark_id=?",
            (rid_b,))]
        oc = Client(port)
        oc.login("owner@test.example")
        oc.request("GET", "/admin/hotels/delete?hotel=%d" % ids["hotel_b"])
        st, _b, _h, _d = oc.post("/admin/hotels/delete",
                                 {"hotel": ids["hotel_b"],
                                  "confirm": "Hotel B"})
        in_live = [f for f in b_files
                   if os.path.isfile(os.path.join(storage, f))]
        aside = [f for f in b_files if os.path.isfile(os.path.join(
            storage, "_deleted", os.listdir(os.path.join(
                storage, "_deleted"))[0], f))] \
            if os.path.isdir(os.path.join(storage, "_deleted")) \
            and os.listdir(os.path.join(storage, "_deleted")) else []
        check("5.5 deleting a hotel removes its remark photo files "
              "from live storage (moved to the _deleted aside folder "
              "next to the safety backup, not silently destroyed)",
              st == 303 and not in_live and len(aside) == len(b_files),
              "delete status=%s files left in live storage=%d files in "
              "_deleted aside=%d" % (st, len(in_live), len(aside)))
    finally:
        server.shutdown()
        server.server_close()
        conn.close()


# ------------------------------------------------------------ section 6
def section6():
    log("== 6. LOAD: /m/state polling + housekeepers working ==")
    conn, ids = make_fixture()
    try:
        gm = a(conn, ids, "gm")
        services.add_room_range(conn, a(conn, ids, "owner"), "", 107, 111, "Main", "1",
                                hotel_id=ids["hotel"])
        text = "\n".join("%d checkout" % n for n in range(101, 112))
        load_board(conn, ids, text)
        extra = []
        for uname in ("sofia", "olga", "petra"):
            from helpers import PASSWORD
            auth.create_account(
                conn, email="", full_name=uname.title(),
                role="HOUSEKEEPER", password=PASSWORD,
                hotel_id=ids["hotel"], created_by=ids["owner"],
                username=uname)
            extra.append(uname)
        conn.commit()
    finally:
        conn.close()
    server, port = start_server(ids["_db"])
    lat, errs, reqs = [], [0], [0]
    lock = threading.Lock()

    def manager(idx):
        c = Client(port)
        c.login("gm@test.example")
        for _ in range(10):
            t = time.time()
            try:
                st, _b, _h, _d = c.request("GET", "/m/state")
                with lock:
                    reqs[0] += 1
                    lat.append(time.time() - t)
                    if st != 200:
                        errs[0] += 1
            except Exception:
                with lock:
                    reqs[0] += 1
                    errs[0] += 1
            time.sleep(3.0)

    def housekeeper(uname):
        c = Client(port)
        c.login(uname)
        c.request("GET", "/hk")
        try:
            c.post("/hk/shift/start", {"activity": "rooms"})
        except Exception:
            pass
        for _round in range(4):
            st, body, _h, _d = c.request("GET", "/hk")
            m = re.search(r'name="id" value="(\d+)"', body)
            if not m:
                break
            dr = m.group(1)
            c.post("/hk/room/start", {"id": dr})
            for i in range(6):
                c.upload("/hk/room/photos",
                         {"id": dr, "client_id": "%s-%s-%d"
                          % (uname, dr, i)},
                         {"photos": ("p.jpg", JPEG)}, Q)
    try:
        threads = [threading.Thread(target=manager, args=(i,))
                   for i in range(30)]
        hk_threads = [threading.Thread(target=housekeeper, args=(u,))
                      for u in ("maria", "anna", "sofia", "olga",
                                "petra")]
        t0 = time.time()
        for t in hk_threads:
            t.start()
        for t in threads:
            t.start()
        for t in threads + hk_threads:
            t.join()
        lat_sorted = sorted(lat)
        p50 = statistics.median(lat_sorted) if lat_sorted else 0
        p95 = lat_sorted[int(0.95 * (len(lat_sorted) - 1))] \
            if lat_sorted else 0
        check("6.1 30 manager clients polling /m/state (real endpoint, "
              "cadence compressed to 3 s spacing x 10 rounds) while 5 "
              "housekeepers work rooms via hk endpoints",
              reqs[0] == 300 and errs[0] == 0,
              "requests=%d errors=%d p50=%.3fs p95=%.3fs wall=%.0fs"
              % (reqs[0], errs[0], p50, p95, time.time() - t0))
    finally:
        server.shutdown()
        server.server_close()


def main():
    for fn in (section1, section2, section3, section4, section5,
               section6):
        try:
            fn()
        except Exception as exc:  # keep going: report the section
            import traceback
            traceback.print_exc()
            log("FAIL  %s aborted — %s: %s"
                % (fn.__name__, type(exc).__name__, exc))
    with open(LOG_PATH, "w") as fh:
        fh.write("\n".join(_lines) + "\n")
    log("log written to %s" % LOG_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
