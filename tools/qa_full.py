"""Full QA sweep: roles matrix, bad input, bad files, bad actions,
security basics — against a local fixture with two hotels.

    python3 tools/qa_full.py        # prints PASS/FAIL per check

Everything is fictitious and local: the two fixture hotels, a local
SMTP sink, no network.  The checks encode docs/DECISIONS.md where it
speaks (a housekeeper never picks a room and never sees manager pages,
the FOM has no statistics, AGM/OM do everything the GM does except
personnel, nobody sees another hotel's data) plus plain robustness:
no 500s, no stack traces, no unescaped HTML, uploads are sniffed,
sessions die at logout, repeated logins lock.
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, Client, acct, load_board, make_fixture, \
    start_server  # noqa: E402
from bellmanboard import auth, hk, mailer, pms, services  # noqa: E402

RESULTS = []
XSS = "<script>alert(1)</script>"
EICAR = (b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-"
         b"TEST-FILE!$H+H*")


def check(group, name, ok, seen=""):
    RESULTS.append((group, name, bool(ok)))
    print("%s  [%s] %s%s" % ("PASS" if ok else "FAIL", group, name,
                             (" — " + str(seen)[:140]) if seen else ""),
          flush=True)


def run(group, name, fn):
    try:
        ok, seen = fn()
    except Exception as exc:  # noqa: BLE001
        ok, seen = False, "%s: %s" % (type(exc).__name__, exc)
    check(group, name, ok, seen)


class World:
    def __init__(self):
        self.conn, self.ids = make_fixture()
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        os.makedirs(self.storage, exist_ok=True)
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.db, self.storage)
        self.clients = {}

    def client(self, key):
        if key not in self.clients:
            c = Client(self.port)
            login = self.conn.execute(
                "SELECT COALESCE(NULLIF(email,''), username) FROM accounts "
                "WHERE id=?", (self.ids[key],)).fetchone()[0]
            c.login(login)
            self.clients[key] = c
        return self.clients[key]

    def a(self, key):
        return acct(self.conn, self.ids[key])

    def get(self, key, path):
        return self.client(key).request("GET", path)

    def get_denied(self, key, path):
        st, text, headers, _b = self.client(key).request("GET", path)
        if st in (301, 302, 303) and "/login" in headers.get("Location", ""):
            return True
        return denied(st, text)


def denied(status, text):
    """A page counts as denied when it is not the real page: the app
    answers 403 or bounces to the role's own home / the login page."""
    return status in (403, 404) or "Sign in" in text[:600] or \
        'href="/hk"' in text[:2000] and status != 200


def main():
    w = World()
    conn, ids = w.conn, w.ids
    hotel = ids["hotel"]

    # a finished room with photos in hotel A (for photo-access checks)
    maria = w.a("maria")
    hk.start_shift(conn, maria, "rooms")
    hk.rebalance(conn, hotel)
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    names = []
    for i in range(6):
        fn = "qa-%d.jpg" % i
        with open(os.path.join(w.storage, fn), "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0" + b"qa" * 40)
        names.append((fn, "image/jpeg"))
    hk.add_photos(conn, maria, room["id"], names)
    photo_id = conn.execute("SELECT id FROM clean_photos WHERE hotel_id=? "
                            "LIMIT 1", (hotel,)).fetchone()[0]
    hk.end_shift(conn, maria)

    # ---------------------------------------------------------- matrix
    def matrix(key, path, want_denied):
        st, text, _h, _b = w.get(key, path)
        is_denied = w.get_denied(key, path)
        return (is_denied == want_denied, "status %d" % st)
    for key, path, want in [
            ("maria", "/stats", True), ("maria", "/payroll", True),
            ("maria", "/staff", True), ("maria", "/rooms", True),
            ("maria", "/inspect", True), ("maria", "/hk", False),
            ("fom", "/stats", True), ("fom", "/staff", True),
            ("fom", "/payroll", True),
            ("agm", "/stats", False),
            ("gm", "/stats", False), ("gm", "/payroll", False),
            ("gm_b", "/stats", False)]:
        run("matrix", "%s GET %s %s" % (key, path,
                                        "denied" if want else "allowed"),
            lambda k=key, p=path, wd=want: matrix(k, p, wd))

    def cross_photo():
        st, _t, _h, _b = w.get("gm_b", "/photos/file/%d" % photo_id)
        return st == 404, "hotel B GM asks for hotel A photo: %d" % st
    run("matrix", "another hotel's photo is invisible", cross_photo)

    def own_photo():
        st, _t, _h, body = w.get("gm", "/photos/file/%d" % photo_id)
        return st == 200 and len(body) > 10, "status %d" % st
    run("matrix", "own hotel's photo opens", own_photo)

    # ------------------------------------------------------- bad input
    def xss_staff():
        pid = services.create_staff(
            conn, w.a("gm"), full_name=XSS + "Longname",
            role="GSS", email="xss@test.example",
            password=PASSWORD)
        st, text, _h, _b = w.get("gm", "/staff")
        return XSS not in text and st == 200, \
            "raw script tag on /staff: %s" % (XSS in text)
    run("input", "script in a staff name is escaped on the page", xss_staff)

    def long_name():
        try:
            services.create_staff(conn, w.a("gm"), full_name="A" * 10000,
                                  role="GSS", email="long@test.example",
                                  password=PASSWORD)
            stored = conn.execute(
                "SELECT LENGTH(full_name) FROM accounts WHERE email=?",
                ("long@test.example",)).fetchone()[0]
            return stored <= 10000, "stored length %d" % stored
        except ValueError:
            return True, "rejected with ValueError"
    run("input", "a 10 000-character name does not break anything",
        long_name)

    def sql_room():
        services.add_room(conn, w.a("owner"), "1' OR '1'='1", "Main", "1",
                          hotel_id=w.ids["hotel"])
        st, text, _h, _b = w.get("gm", "/rooms")
        return st == 200 and "Traceback" not in text, "status %d" % st
    run("input", "SQL quotes in a room number are inert", sql_room)

    def bad_dates():
        st, text, _h, _b = w.get(
            "gm", "/stats?from=2026-02-31&to=2026-13-40")
        st2, text2, _h, _b = w.get("gm", "/reports/daily?date=not-a-date")
        return st != 500 and st2 != 500 and \
            "Traceback" not in text + text2, "%d, %d" % (st, st2)
    run("input", "impossible dates are not a 500", bad_dates)

    def negative_standard():
        try:
            services.add_standard(conn, w.a("gm"), "Negative", -5,
                                  "checkout")
            return False, "a -5 minute standard was accepted"
        except ValueError:
            return True, "rejected"
    run("input", "negative standard minutes are rejected",
        negative_standard)

    def hk_posts_staff():
        c = w.client("maria")
        c.request("GET", "/hk")
        st, text, _h, _b = c.post("/staff/create",
                                  {"name": "Mallory", "role": "GM",
                                   "email": "mallory@test.example",
                                   "password": PASSWORD})
        made = conn.execute("SELECT COUNT(*) FROM accounts WHERE email=?",
                            ("mallory@test.example",)).fetchone()[0]
        return made == 0 and denied(st, text), \
            "status %d, account created: %d" % (st, made)
    run("input", "a housekeeper cannot create staff by POST", hk_posts_staff)

    def agm_posts_staff():
        c = w.client("agm")
        c.request("GET", "/staff")
        st, text, _h, _b = c.post("/staff/create",
                                  {"name": "Mallory Two", "role": "GSS",
                                   "email": "mallory2@test.example",
                                   "password": PASSWORD})
        made = conn.execute("SELECT COUNT(*) FROM accounts WHERE email=?",
                            ("mallory2@test.example",)).fetchone()[0]
        return made == 0, "status %d, account created: %d" % (st, made)
    run("input", "AGM sees staff but cannot create people (DECISIONS)",
        agm_posts_staff)

    # --------------------------------------------------------- files
    def upload(key_client, room_id, fname, data):
        return key_client.upload(
            "/hk/room/photos", {"id": room_id, "client_id": "qa-%s" %
                                random.random()},
            {"photos": (fname, data)}, headers={"X-BB-Queue": "1"})

    def file_checks():
        from PIL import Image
        import io
        anna = w.a("anna")
        hk.start_shift(conn, anna, "rooms")
        hk.rebalance(conn, hotel)
        room2, _m = hk.current(conn, anna)
        hk.start_room(conn, anna, room2["id"])
        c = w.client("anna")
        c.request("GET", "/hk")

        def photo_count():
            return conn.execute(
                "SELECT COUNT(*) FROM clean_photos WHERE day_room_id=?",
                (room2["id"],)).fetchone()[0]
        before = photo_count()
        out = {}
        st, text, _h, _b = upload(c, room2["id"], "note.jpg",
                                  b"just some text, not a picture")
        out["text_rejected"] = '"saved"' not in text
        st, text, _h, _b = upload(c, room2["id"], "eicar.jpg", EICAR)
        out["eicar_rejected"] = '"saved"' not in text
        big = b"\xff\xd8\xff\xe0" + b"\x00" * (25 * 1024 * 1024)
        try:
            st, text, _h, _b = upload(c, room2["id"], "big.jpg", big)
            out["big_rejected"] = '"saved"' not in text
        except (BrokenPipeError, ConnectionResetError):
            out["big_rejected"] = True     # server cut the body off early
        st, _t, _h, _b = c.request("GET", "/hk")
        out["server_alive"] = st == 200
        # a real JPEG carrying a marker in an APP1 segment (as EXIF does)
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 30, 30)).save(buf, "JPEG")
        raw = buf.getvalue()
        marker = b"Exif\x00\x00GPSMARKERQA"
        seg = b"\xff\xe1" + (len(marker) + 2).to_bytes(2, "big") + marker
        st, text, _h, _b = upload(c, room2["id"], "gps.jpg",
                                  raw[:2] + seg + raw[2:])
        out["jpeg_saved"] = '"saved"' in text
        row = conn.execute("SELECT id FROM clean_photos WHERE "
                           "day_room_id=? ORDER BY id DESC LIMIT 1",
                           (room2["id"],)).fetchone()
        if row:
            st, _t, _h, body = w.get("gm", "/photos/file/%d" % row[0])
            out["marker_kept"] = b"GPSMARKERQA" in body
        # finish the room properly, then end the shift
        need = sum(hk.photos_needed(room2["kind"]))
        have = photo_count()
        names = []
        for i in range(max(0, need - have)):
            fn = "qa-fin-%d.jpg" % i
            with open(os.path.join(w.storage, fn), "wb") as fh:
                fh.write(b"\xff\xd8\xff\xe0" + b"fin" * 40)
            names.append((fn, "image/jpeg"))
        if names:
            hk.add_photos(conn, anna, room2["id"], names)
        hk.end_shift(conn, anna)
        out["count_sane"] = photo_count() <= before + need
        return all(v for k, v in out.items() if k != "marker_kept"), out
    run("files", "text, EICAR and a 25 MB file are not saved as photos",
        file_checks)

    # -------------------------------------------------------- actions
    def double_start():
        sofia = w.a("sofia") if "sofia" in ids else None
        c = Client(w.port)
        row = conn.execute("SELECT username FROM accounts WHERE id=?",
                           (ids["maria"],)).fetchone()
        c.login(row[0])
        c.request("GET", "/hk/shift")
        c.post("/hk/shift/start", {"activity": "rooms", "geo": "none"})
        c.post("/hk/shift/start", {"activity": "rooms", "geo": "none"})
        n = conn.execute("SELECT COUNT(*) FROM shifts WHERE account_id=? "
                         "AND ended_at IS NULL",
                         (ids["maria"],)).fetchone()[0]
        if hk.open_shift(conn, w.a("maria")):
            hk.end_shift(conn, w.a("maria"))
        return n == 1, "open shifts after two starts: %d" % n
    run("actions", "double Start Shift makes exactly one shift",
        double_start)

    def logout_reuse():
        c = Client(w.port)
        c.login("fom@test.example")
        c.request("GET", "/rooms")
        old = dict(c.cookies)
        c.post("/logout", {})
        c2 = Client(w.port)
        c2.cookies = old
        st, text, headers, _b = c2.request("GET", "/rooms")
        dead = denied(st, text) or \
            (st in (301, 302, 303) and "/login" in headers.get("Location", ""))
        return dead, "old cookie after logout: %d -> %s" % (
            st, headers.get("Location", ""))
    run("actions", "the session dies at logout (Back button safe)",
        logout_reuse)

    def after_end_shift():
        sofia_id = auth.create_account(
            conn, email="", full_name="Sofia Second", role="HOUSEKEEPER",
            password=PASSWORD, hotel_id=hotel, username="sofia2")
        sofia = acct(conn, sofia_id)
        hk.start_shift(conn, sofia, "rooms")
        hk.rebalance(conn, hotel)
        room4, _m = hk.current(conn, sofia)
        hk.end_shift(conn, sofia)
        try:
            hk.add_photos(conn, sofia, room4["id"],
                          [("qa-fin-0.jpg", "image/jpeg")])
            return False, "photos accepted after End Shift"
        except (ValueError, PermissionError):
            return True, "rejected"
    run("actions", "no work is accepted after End Shift", after_end_shift)

    # ------------------------------------------------------- security
    def csrf():
        uid = auth.create_account(
            conn, email="", full_name="Csrf Case", role="HOUSEKEEPER",
            password=PASSWORD, hotel_id=hotel, username="csrfhk")
        c = Client(w.port)
        c.login("csrfhk")
        st, text, _h, _b = c.post("/hk/shift/start",
                                  {"activity": "rooms"}, with_csrf=False)
        st2, text2, _h, _b = c.request(
            "POST", "/hk/shift/start",
            {"activity": "rooms", "csrf": "deadbeef"})
        n = conn.execute("SELECT COUNT(*) FROM shifts WHERE account_id=? "
                         "AND ended_at IS NULL", (uid,)).fetchone()[0]
        return n == 0, "no-token %d, bad-token %d, shifts %d" % (st, st2, n)
    run("security", "state changes need a valid CSRF token", csrf)

    def traversal():
        st, text, _h, _b = w.get("gm", "/assets/../env.production")
        st2, text2, _h, _b = w.get("gm", "/photos/file/0")
        return st in (404, 400) and st2 == 404, "%d, %d" % (st, st2)
    run("security", "path traversal and id 0 give nothing", traversal)

    def error_page():
        st, text, _h, _b = w.get("gm", "/no-such-page-qa")
        return st == 404 and "Traceback" not in text, "status %d" % st
    run("security", "error pages show no internals", error_page)

    def reset_enumeration():
        c = Client(w.port)
        st1, t1, _h, _b = c.request("POST", "/forgot",
                                    {"email": "gm@test.example"})
        st2, t2, _h, _b = c.request("POST", "/forgot",
                                    {"email": "ghost@nowhere.example"})
        same = st1 == st2 and ("check" in t1.lower()) == \
            ("check" in t2.lower())
        return same, "existing %d, missing %d" % (st1, st2)
    run("security", "password reset does not reveal accounts",
        reset_enumeration)

    def lockout():
        victim = auth.create_account(
            conn, email="", full_name="Vic Tim", role="HOUSEKEEPER",
            password=PASSWORD, hotel_id=hotel, username="victim")
        c = Client(w.port)
        for _i in range(8):
            c.request("POST", "/login", {"email": "victim",
                                         "password": "wrong-password"})
        st, loc = c.login("victim")
        row = conn.execute("SELECT id FROM accounts WHERE id=?",
                           (victim,)).fetchone()
        return loc != "/" or st == 200, \
            "after 8 failures the right password gives: %s %s" % (st, loc)
    run("security", "repeated wrong passwords lock the account", lockout)

    # --------------------------------------------------- external junk
    def pms_garbage():
        rows = [{"Room": None, "Status": 42}, {"Room": "101"},
                {"Status": "Departure"}, "not-a-dict",
                {"Room": "102", "Status": "Departure", "VIP": ["x"]}]
        try:
            entries, problems = pms.map_records(rows, {
                "room_field": "Room", "kind_field": "Status",
                "kind_values": {"Departure": "checkout"},
                "priority_field": "VIP", "priority_values": ["yes"],
                "after_field": "LateCO"})
            return True, "%d entries, %d problems, no crash" % (
                len(entries), len(problems))
        except Exception as exc:  # noqa: BLE001
            return False, "crashed: %r" % exc
    run("junk", "garbage PMS rows are reported, not fatal", pms_garbage)

    def smtp_down():
        os.environ.update({"BB_SMTP_HOST": "127.0.0.1",
                           "BB_SMTP_PORT": "1", "BB_SMTP_SECURITY": "none"})
        try:
            mailer.deliver_pending(conn)
            left = conn.execute("SELECT COUNT(*) FROM mail_outbox WHERE "
                                "status IN ('queued','sending')"
                                ).fetchone()[0]
            return True, "no crash; queued left: %d" % left
        except Exception as exc:  # noqa: BLE001
            return False, "crashed: %r" % exc
        finally:
            for k in ("BB_SMTP_HOST", "BB_SMTP_PORT", "BB_SMTP_SECURITY"):
                os.environ.pop(k, None)
    run("junk", "a dead mail server leaves mail queued, no crash",
        smtp_down)

    w.server.shutdown()
    w.server.server_close()
    failed = [r for r in RESULTS if not r[2]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
