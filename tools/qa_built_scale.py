"""QA2 scale tests for three 'already built' checklist items (09.12).

1. HOTEL CHECKS at scale: run_all over 20 and 50 hotels, plus staff
   page loads while run_all runs on the 50-hotel DB.
2. HOTEL CARD: contract PDF upload validation, contract reminder
   exactly once (scheduler's contract_reminders job ->
   hotelinfo.remind_contracts), Owner list filters at 50 hotels.
3. DAY ROOMS TABLE at 300 rooms: render size/time, save-all, and an
   in-work room keeping its state.

LOCAL fixtures only (tests/helpers.py). Scratch DBs in /tmp.
Prints one PASS/FAIL line per sub-check with evidence numbers.
"""
import os
import re
import sys
import threading
import time
from datetime import timedelta

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.abspath(ROOT))
sys.path.insert(0, os.path.join(os.path.abspath(ROOT), "tests"))

from helpers import PASSWORD, Client, acct, make_fixture, start_server  # noqa: E402

from bellmanboard import auth, clock, db, hk, hotelcheck, hotelinfo  # noqa: E402
from bellmanboard import roles, services  # noqa: E402

FAILURES = []


def check(label, ok, evidence):
    print("%s %s: %s" % ("PASS" if ok else "FAIL", label, evidence),
          flush=True)
    if not ok:
        FAILURES.append(label)


def fresh(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except FileNotFoundError:
            pass
    return path


def build_fixture(tag, extra_hotels):
    path = fresh("/tmp/qa-built-%s/test.db" % tag)
    conn, ids = make_fixture(path)
    owner = acct(conn, ids["owner"])
    for i in range(extra_hotels):
        hid = services.create_hotel(conn, owner, "Scale Hotel %02d" % i,
                                    roles.hotel_roles(), "America/Edmonton")
        services.add_room_range(conn, owner, "", 101, 103, "Main", "1",
                                hotel_id=hid)
    return conn, ids


def run_all_stats(conn, db_path):
    t0 = time.perf_counter()
    ids = hotelcheck.run_all(conn, db_path)
    wall = time.perf_counter() - t0
    row = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(problems),0) AS p, "
        "COALESCE(SUM(warnings),0) AS w FROM hotel_checks").fetchone()
    levels = {r["level"]: r["n"] for r in conn.execute(
        "SELECT level, COUNT(*) AS n FROM hotel_checks GROUP BY level")}
    return wall, ids, row, levels


def raw_multipart_status(port, client, path, fname, data):
    """POST a big multipart body over a raw socket.  The server answers
    413 from the Content-Length alone and closes, so a normal HTTP
    client dies with BrokenPipe while still sending; here we stop
    sending, half-close, and read the status line it sent."""
    import socket
    boundary = "----bbraw"
    head = ("--%s\r\nContent-Disposition: form-data; name=\"csrf\"\r\n"
            "\r\n%s\r\n--%s\r\nContent-Disposition: form-data; "
            "name=\"file\"; filename=\"%s\"\r\nContent-Type: "
            "application/pdf\r\n\r\n" % (boundary, client.csrf or "",
                                         boundary, fname)).encode()
    tail = ("\r\n--%s--\r\n" % boundary).encode()
    body_len = len(head) + len(data) + len(tail)
    cookie = "; ".join("%s=%s" % kv for kv in client.cookies.items())
    req_head = ("POST %s HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "Content-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %d\r\nConnection: close\r\n\r\n"
                % (path, cookie, boundary, body_len)).encode()
    sock = socket.create_connection(("127.0.0.1", port), timeout=30)
    try:
        sock.sendall(req_head)
        for chunk in (head, data, tail):
            for i in range(0, len(chunk), 65536):
                try:
                    sock.sendall(chunk[i:i + 65536])
                except (BrokenPipeError, ConnectionResetError):
                    break
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        resp = b""
        while True:
            try:
                part = sock.recv(65536)
            except (ConnectionResetError, socket.timeout):
                break
            if not part:
                break
            resp += part
            if len(resp) > 65536:
                break
    finally:
        sock.close()
    m = re.search(rb"HTTP/1\.[01] (\d{3})", resp)
    return int(m.group(1)) if m else -1


# ------------------------------------------------------------ item 1

def item1():
    for tag, extra, want in (("20", 18, 20), ("50", 48, 50)):
        conn, ids = build_fixture(tag, extra)
        try:
            wall, made, row, levels = run_all_stats(conn, ids["_db"])
            check("1 run_all %d hotels" % want,
                  len(made) == want and row["n"] == want,
                  "wall=%.2fs checks=%d problems=%d warnings=%d levels=%s"
                  % (wall, row["n"], row["p"], row["w"], levels))
            if tag == "50":
                item1_concurrency(conn, ids)
        finally:
            conn.close()


def item1_concurrency(conn, ids):
    db_path = ids["_db"]
    storage = os.path.join(os.path.dirname(db_path), "uploads")
    server, port = start_server(db_path, storage)
    try:
        gm = Client(port)
        gm.login("gm@test.example")
        result = {}

        def runner():
            c2 = db.connect(db_path)
            try:
                result["ids"] = hotelcheck.run_all(c2, db_path)
            except Exception as exc:  # noqa: BLE001
                result["err"] = "%s: %s" % (type(exc).__name__, exc)
            finally:
                c2.close()

        th = threading.Thread(target=runner)
        th.start()
        lat, statuses = [], []
        while th.is_alive() or len(lat) < 3:
            t0 = time.perf_counter()
            st, _t, _h, _d = gm.request("GET", "/day")
            lat.append(time.perf_counter() - t0)
            statuses.append(st)
            if len(lat) >= 300:
                break
        th.join(120)
        check("1 concurrency run_all completes",
              "err" not in result and len(result.get("ids", [])) == 50,
              "checks=%d err=%s" % (len(result.get("ids", [])),
                                    result.get("err", "none")))
        check("1 concurrency staff /day during run_all",
              bool(lat) and all(s == 200 for s in statuses),
              "requests=%d statuses=%s latency min=%.3fs max=%.3fs"
              % (len(lat), sorted(set(statuses)), min(lat), max(lat)))
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------------------ item 2

def item2():
    conn, ids = make_fixture(fresh("/tmp/qa-built-card/test.db"))
    db_path = ids["_db"]
    storage = os.path.join(os.path.dirname(db_path), "uploads")
    server, port = start_server(db_path, storage)
    try:
        c = Client(port)
        c.login("owner@test.example")
        a = ids["hotel"]
        base = "/admin/hotels/%d" % a
        c.request("GET", base)                      # sets CSRF
        pdf = b"%PDF-1.4\n%small valid contract\n"
        st, _t, _h, _d = c.upload(base + "/contract", {},
                                  {"file": ("c.pdf", pdf)})
        stored = hotelinfo.profile(conn, a)["contract_file"]
        check("2a valid small PDF accepted", st == 303 and bool(stored),
              "status=%d stored=%s" % (st, stored or "none"))
        st, _t, _h, data = c.request("GET", base + "/contract.pdf")
        check("2a uploaded PDF served back", st == 200 and data == pdf,
              "status=%d bytes=%d" % (st, len(data)))
        st, _t, _h, _d = c.upload(base + "/contract", {},
                                  {"file": ("x.pdf", b"hello not a pdf")})
        kept = hotelinfo.profile(conn, a)["contract_file"]
        check("2a not-a-PDF rejected cleanly (no 500)",
              st != 500 and kept == stored,
              "status=%d stored_unchanged=%s" % (st, kept == stored))
        big = b"%PDF-1.4\n" + b"0" * (26 * 1024 * 1024)
        st = raw_multipart_status(port, c, base + "/contract",
                                  "big.pdf", big)
        kept = hotelinfo.profile(conn, a)["contract_file"]
        check("2a oversize PDF (>25MB) rejected cleanly (no 500)",
              st == 413 and kept == stored,
              "status=%d (limit MAX_UPLOAD=25MB) stored_unchanged=%s"
              % (st, kept == stored))
        item2_reminder(conn, ids, a)
    finally:
        server.shutdown()
        server.server_close()
    item2_filters()


def item2_reminder(conn, ids, hid):
    owner = acct(conn, ids["owner"])
    end = (clock.now_utc().date() + timedelta(days=30)).isoformat()
    hotelinfo.save_profile(conn, owner, hid, {"contract_end": end})
    first = hotelinfo.remind_contracts(conn)     # scheduler contract_reminders
    second = hotelinfo.remind_contracts(conn)
    rows = conn.execute(
        "SELECT COUNT(*) FROM mail_outbox WHERE subject LIKE "
        "'%contract with Hotel A%'").fetchone()[0]
    check("2b contract reminder exactly once per end date",
          first == 1 and second == 0 and rows == 1,
          "end=%s first_run=%d second_run=%d outbox_rows=%d"
          % (end, first, second, rows))


def item2_filters():
    conn, ids = build_fixture("filters", 48)     # + Hotel A/B = 50 hotels
    owner = acct(conn, ids["owner"])
    chain1 = services.save_chain(conn, owner, "Chain One")
    chain2 = services.save_chain(conn, owner, "Chain Two")
    statuses = [s for s, _ in hotelinfo.STATUSES]
    cities, exp = {}, {"chain1": 0, "chain2": 0, "none": 2, "live": 0,
                       "calgary": 0, "debt": 0, "contract": 0}
    exp["status_onboarding"] = 2                 # Hotel A and B
    soon = (clock.now_utc().date() + timedelta(days=30)).isoformat()
    seeded = [r["id"] for r in conn.execute(
        "SELECT id FROM hotels WHERE name LIKE 'Scale Hotel%' ORDER BY id")]
    for i, hid in enumerate(seeded):
        city = "Calgary" if i < 15 else ("Edmonton" if i < 30 else "Banff")
        cities[hid] = city
        status = statuses[i % len(statuses)]
        form = {"city": city}
        if i < 7:
            form["payment_status"] = "overdue"
            exp["debt"] += 1
        if 20 <= i < 26:
            form["contract_end"] = soon
            exp["contract"] += 1
        hotelinfo.save_profile(conn, owner, hid, form)
        hotelinfo.set_status(conn, owner, hid, status, note="seed")
        if status == "live":
            exp["live"] += 1
        if status == "onboarding":
            exp["status_onboarding"] += 1
        if city == "Calgary":
            exp["calgary"] += 1
        if i < 10:
            services.set_hotel_chain(conn, owner, hid, chain1)
            exp["chain1"] += 1
        elif i < 15:
            services.set_hotel_chain(conn, owner, hid, chain2)
            exp["chain2"] += 1
        else:
            exp["none"] += 1
    total = conn.execute("SELECT COUNT(*) FROM hotels").fetchone()[0]
    db_path = ids["_db"]
    storage = os.path.join(os.path.dirname(db_path), "uploads")
    server, port = start_server(db_path, storage)
    try:
        c = Client(port)
        c.login("owner@test.example")

        def shown(query):
            st, html, _h, _d = c.request("GET", "/admin/hotels" + query)
            m = re.search(r"(\d+) of (\d+)", html)
            return st, int(m.group(1)) if m else -1, \
                int(m.group(2)) if m else -1

        cases = [
            ("", total, "all"),
            ("?chain=%d" % chain1, exp["chain1"], "chain=Chain One"),
            ("?chain=%d" % chain2, exp["chain2"], "chain=Chain Two"),
            ("?chain=none", exp["none"], "chain=none (independent)"),
            ("?status=live", exp["live"], "status=live"),
            ("?status=onboarding", exp["status_onboarding"],
             "status=onboarding"),
            ("?city=Calgary", exp["calgary"], "city=Calgary"),
            ("?mark=debt", exp["debt"], "mark=debt (payment overdue)"),
            ("?mark=contract", exp["contract"], "mark=contract (ends<=60d)"),
        ]
        for query, want, label in cases:
            st, got, tot = shown(query)
            check("2c filter %s at %d hotels" % (label, total),
                  st == 200 and got == want and tot == total,
                  "status=%d shown=%d expected=%d total=%d"
                  % (st, got, want, tot))
    finally:
        server.shutdown()
        server.server_close()
        conn.close()


# ------------------------------------------------------------ item 3

def item3():
    conn, ids = make_fixture(fresh("/tmp/qa-built-big/test.db"))
    owner = acct(conn, ids["owner"])
    hid = services.create_hotel(conn, owner, "Big Hotel",
                                roles.hotel_roles(), "America/Edmonton")
    gm_id = auth.create_account(conn, email="biggm@test.example",
                                full_name="Big GM", role="GM",
                                password=PASSWORD, hotel_id=hid,
                                created_by=ids["owner"])
    hk_id = auth.create_account(conn, email="", full_name="Big Maria",
                                role="HOUSEKEEPER", password=PASSWORD,
                                hotel_id=hid, created_by=ids["owner"],
                                phone="+14035550199", username="bigmaria")
    gm, hkacc = acct(conn, gm_id), acct(conn, hk_id)
    services.add_room_range(conn, owner, "", 1, 300, "Main", "1",
                            hotel_id=hid)
    day = clock.hotel_today(conn, hid)
    services.load_day(conn, gm, day,
                      [(str(n), "checkout", {}) for n in range(1, 301)])
    hk.start_shift(conn, hkacc, "rooms")
    room, _mode = hk.current(conn, hkacc)
    hk.start_room(conn, hkacc, room["id"])
    before = dict(conn.execute(
        "SELECT kind, status, started_at, assignee_id FROM day_rooms "
        "WHERE id=?", (room["id"],)).fetchone())
    db_path = ids["_db"]
    storage = os.path.join(os.path.dirname(db_path), "uploads")
    server, port = start_server(db_path, storage)
    try:
        c = Client(port)
        c.login("biggm@test.example")
        t0 = time.perf_counter()
        st, _t, _h, data = c.request("GET", "/day?date=" + day)
        render = time.perf_counter() - t0
        check("3 day board page at 300 rooms",
              st == 200 and b"day-rooms" in data,
              "status=%d size=%d bytes render=%.2fs" % (st, len(data),
                                                         render))
        rooms = conn.execute("SELECT id FROM rooms WHERE hotel_id=?",
                             (hid,)).fetchall()
        fields = {"date": day}
        for r in rooms:
            fields["k%d" % r["id"]] = "arrival"
        st, _t, _h, _d = c.post("/day/manual", fields)
        after = dict(conn.execute(
            "SELECT kind, status, started_at, assignee_id FROM day_rooms "
            "WHERE id=?", (room["id"],)).fetchone())
        changed = conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? "
            "AND kind='arrival'", (hid, day)).fetchone()[0]
        total = conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=?",
            (hid, day)).fetchone()[0]
        check("3 save-all changes types for all other rooms",
              st == 303 and changed == 299 and total == 300,
              "status=%d arrival=%d total=%d" % (st, changed, total))
        check("3 in-work room keeps state on save-all",
              after == before and after["status"] == "in_progress",
              "room=%s before=%s after=%s" % (room["number"], before, after))
    finally:
        server.shutdown()
        server.server_close()
        conn.close()


def main():
    item1()
    item2()
    item3()
    print("SUMMARY: %s (%d failure(s))" % (
        "FAIL" if FAILURES else "PASS", len(FAILURES)), flush=True)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
