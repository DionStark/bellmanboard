"""Screens of each role, through the normal sign-in (review 7).

    python3 tools/role_screens.py OUT_DIR

Fictitious test hotel: a full board, a long surname, English and French,
a photo the server refused (bad connection case), an empty hotel, an
error message.  Writes PNG files named <nn>-<role>-<what>.png.
"""
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, acct, load_board, make_fixture, start_server  # noqa
from bellmanboard import hk, services  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/role-screens"
os.makedirs(OUT, exist_ok=True)


def main():
    conn, ids = make_fixture()
    load_board(conn, ids)
    conn.execute("UPDATE accounts SET full_name=? WHERE id=?",
                 ("Nadia Bouchard-Villeneuve de la Fontaine", ids["anna"]))
    conn.commit()
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    anna = acct(conn, ids["anna"])
    hk.start_shift(conn, anna, "rooms")
    gm = acct(conn, ids["gm"])
    services.create_ticket(conn, gm, "Leaking tap in the bathroom", "",
                           "urgent", conn.execute(
                               "SELECT id FROM rooms WHERE hotel_id=? LIMIT 1",
                               (ids["hotel"],)).fetchone()[0])
    server, port = start_server(ids["_db"])
    base = "http://127.0.0.1:%d" % port
    shots = []
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=("/usr/bin/google-chrome"
                                 if os.path.exists("/usr/bin/google-chrome")
                                 else None),
                               args=["--no-sandbox"])

        def page_for(who, mobile):
            ctx = br.new_context(
                viewport={"width": 390, "height": 844} if mobile else
                {"width": 1440, "height": 1000},
                device_scale_factor=2 if mobile else 1, is_mobile=mobile)
            pg = ctx.new_page()
            pg.goto(base + "/login")
            pg.fill("input[name=email]", who)
            pg.fill("input[name=password]", PASSWORD)
            pg.click("button[type=submit]")
            pg.wait_for_load_state()
            return ctx, pg

        def shot(pg, name, full=False):
            path = os.path.join(OUT, name + ".png")
            pg.wait_for_timeout(400)
            pg.screenshot(path=path, full_page=full)
            shots.append(path)

        # housekeeper: room screen, then a photo the server refused
        ctx, pg = page_for("maria", True)
        pg.goto(base + "/hk")
        shot(pg, "01-housekeeper-room-en")
        pg.route("**/hk/room/photos", lambda r: r.fulfill(
            status=422, content_type="application/json",
            body=json.dumps({"status": "rejected",
                             "message": "The file is not an image."})))
        from PIL import Image
        Image.new("RGB", (1200, 900), (150, 160, 170)).save("/tmp/rs.jpg")
        pg.set_input_files("form[data-photos] input[type=file]",
                           "/tmp/rs.jpg")
        pg.wait_for_timeout(2500)
        shot(pg, "02-housekeeper-photo-refused-en", full=True)
        conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                     (ids["maria"],))
        conn.commit()
        pg.unroute("**/hk/room/photos")
        pg.route("**/hk/room/photos", lambda r: r.abort())
        pg.goto(base + "/hk")
        pg.wait_for_timeout(2500)
        shot(pg, "03-housekeeper-offline-fr", full=True)
        ctx.close()
        # trainee-like long name on the phone
        ctx, pg = page_for("anna", True)
        pg.goto(base + "/hk")
        shot(pg, "04-housekeeper-long-name")
        ctx.close()
        # technician
        ctx, pg = page_for("ivanov@test.example", True)
        pg.goto(base + "/fix")
        shot(pg, "05-technician-list")
        ctx.close()
        # FOM board, GM summary, error message
        ctx, pg = page_for("fom@test.example", False)
        pg.goto(base + "/rooms")
        shot(pg, "06-fom-board")
        pg.goto(base + "/reports/daily")
        shot(pg, "07-fom-daily-summary-send")
        pg.goto(base + "/stats/housekeepers")
        shot(pg, "08-fom-no-right")
        ctx.close()
        ctx, pg = page_for("gm@test.example", False)
        pg.goto(base + "/stats")
        shot(pg, "09-gm-statistics", full=True)
        ctx.close()
        ctx, pg = page_for("gm_b@test.example", False)
        pg.goto(base + "/rooms")
        shot(pg, "10-gm-empty-hotel")
        ctx.close()
        ctx, pg = page_for("operator@test.example", False)
        pg.goto(base + "/operator")
        shot(pg, "11-operator-console", full=True)
        ctx.close()
        br.close()
    server.shutdown()
    server.server_close()
    print("\n".join(shots))


if __name__ == "__main__":
    main()
