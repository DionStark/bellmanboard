"""Shared fixtures.  An empty install -> Owner -> hotel A (every role) and
hotel B (to prove isolation) -> people for every role.  Tests build
their own data exactly like an auditor would; no demo data ships."""
import http.client
import os
import re
import sys
import tempfile
import threading
import urllib.parse

os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")   # fast hashing in tests
os.environ.setdefault("BB_COOKIE_SECURE", "0")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bellmanboard import auth, clock, db, roles, services  # noqa: E402
from datetime import datetime as _dt, timezone as _tz  # noqa: E402

# Every test day is Tue 8 Dec 2026, 11:00 in Edmonton (18:00 UTC): the
# suite no longer depends on the hour it runs at (the server's update
# script runs it at night too).  BB_TEST_REAL_CLOCK=1 uses the real clock.
if os.environ.get("BB_TEST_REAL_CLOCK") != "1":
    clock.set_base(_dt(2026, 12, 8, 18, 0, tzinfo=_tz.utc))

PASSWORD = "Test-Pass-2026x"
SECRET = "s" * 40


def acct(conn, account_id):
    row = dict(conn.execute("SELECT * FROM accounts WHERE id=?",
                            (account_id,)).fetchone())
    row["_caps"] = services.effective_caps(conn, row)
    return row


def make_fixture(path=None):
    tmp = tempfile.mkdtemp(prefix="bb-test-")
    db_path = path or os.path.join(tmp, "test.db")
    conn = db.connect(db_path)
    owner_id = auth.create_account(conn, email="owner@test.example",
                                   full_name="Olga Owner", role="OWNER",
                                   password=PASSWORD)
    owner = acct(conn, owner_id)
    ids = {"owner": owner_id, "_tmp": tmp, "_db": db_path}
    ha = services.create_hotel(conn, owner, "Hotel A", roles.hotel_roles(),
                               "America/Edmonton")
    hb = services.create_hotel(conn, owner, "Hotel B", roles.hotel_roles(),
                               "America/Edmonton")
    ids["hotel"], ids["hotel_b"] = ha, hb

    def mk(key, role, hotel=ha, email=None, phone="", username=""):
        ids[key] = auth.create_account(
            conn, email=email if email is not None else
            "%s@test.example" % key, full_name=key.title(), role=role,
            password=PASSWORD, hotel_id=hotel, created_by=owner_id,
            phone=phone, username=username)

    for key, role in [("gm", "GM"), ("agm", "AGM"), ("om", "OM"),
                      ("rdm", "RDM"), ("fom", "FOM"), ("ehk", "EHK"),
                      ("hks", "HKS"), ("fos", "FOS"), ("gsm", "GSM"),
                      ("gss", "GSS"), ("checker", "CHECKER"),
                      ("ivanov", "MAINTENANCE"), ("petrov", "MAINTENANCE")]:
        mk(key, role)
    mk("maria", "HOUSEKEEPER", email="", phone="+14035550101",
       username="maria")
    mk("anna", "HOUSEKEEPER", email="", phone="+14035550102",
       username="anna")
    mk("gm_b", "GM", hotel=hb)
    mk("fom_b", "FOM", hotel=hb)
    ids["operator"] = auth.create_account(
        conn, email="operator@test.example", full_name="Oscar Operator",
        role="OPERATOR", password=PASSWORD)
    # the room stock is built by the Owner (09.12, evening)
    services.add_room_range(conn, owner, "", 101, 106, "Main", "1",
                            hotel_id=ha)
    services.add_room_range(conn, owner, "B", 1, 3, "Main", "1",
                            hotel_id=hb)
    return conn, ids


def day(conn, ids):
    return clock.hotel_today(conn, ids["hotel"])


def load_board(conn, ids, text="101 checkout\n102 checkout\n103 stayover\n"
               "104 arrival\n105 checkout\n106 stayover"):
    gm = acct(conn, ids["gm"])
    services.load_day(conn, gm, day(conn, ids),
                      services.parse_manual_day(text))
    return {r["number"]: r for r in services.day_board(conn, gm,
                                                       day(conn, ids))}


class Client:
    """Minimal browser: keeps the session cookie, reads CSRF tokens."""

    def __init__(self, port):
        self.port = port
        self.cookies = {}
        self.csrf = None

    def request(self, method, path, fields=None, headers=None, body=None,
                content_type=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=20)
        hdrs = dict(headers or {})
        if self.cookies:
            hdrs["Cookie"] = "; ".join("%s=%s" % kv
                                       for kv in self.cookies.items())
        if fields is not None:
            body = urllib.parse.urlencode(fields, doseq=True)
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        elif content_type:
            hdrs["Content-Type"] = content_type
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        for header, value in resp.getheaders():
            if header.lower() == "set-cookie":
                name, _, rest = value.partition("=")
                val = rest.split(";")[0]
                if "Max-Age=0" in value:
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = val
        conn.close()
        text = data.decode("utf-8", "replace")
        m = re.search(r'name="csrf" value="([0-9a-f]+)"', text)
        if m:
            self.csrf = m.group(1)
        return resp.status, text, dict(resp.getheaders()), data

    def login(self, email, password=PASSWORD):
        status, body, headers, _ = self.request(
            "POST", "/login", {"email": email, "password": password})
        if status == 303 and headers.get("Location") == "/":
            self.request("GET", "/profile")
        return status, headers.get("Location")

    def post(self, path, fields=None, with_csrf=True):
        fields = dict(fields or {})
        if with_csrf:
            fields.setdefault("csrf", self.csrf or "")
        return self.request("POST", path, fields)

    def upload(self, path, fields, files, headers=None):
        boundary = "----bbtest"
        parts = []
        all_fields = dict(fields)
        all_fields.setdefault("csrf", self.csrf or "")
        for k, v in all_fields.items():
            parts.append(("--%s\r\nContent-Disposition: form-data; "
                          "name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v))
                         .encode())
        items = files.items() if isinstance(files, dict) else \
            [(k, (fn, d)) for k, fn, d in files]
        for k, (fname, data) in items:
            parts.append(("--%s\r\nContent-Disposition: form-data; "
                          "name=\"%s\"; filename=\"%s\"\r\nContent-Type: "
                          "application/octet-stream\r\n\r\n"
                          % (boundary, k, fname)).encode() + data + b"\r\n")
        parts.append(("--%s--\r\n" % boundary).encode())
        return self.request("POST", path, body=b"".join(parts),
                            content_type="multipart/form-data; boundary=%s"
                            % boundary, headers=headers)


def start_server(db_path, storage=None):
    from bellmanboard import web
    storage = storage or os.path.join(os.path.dirname(db_path), "uploads")
    server = web.build_server(db_path, storage, SECRET)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200
