"""Shared fixture: an empty install -> owner -> hotel with every role
enabled -> GM -> two Maintenance workers, a housekeeper, a checker and
one account per remaining role.  No demo data ships with the product;
tests build their own fixture exactly like an auditor would."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bellmanboard import auth, db, roles, services  # noqa: E402

PASSWORD = "test-pass-1"


def make_fixture():
    tmp = tempfile.mkdtemp(prefix="bb2-test-")
    conn = db.connect(os.path.join(tmp, "test.db"))
    owner_id = auth.create_account(
        conn, email="owner@test.example", full_name="Olga Owner",
        role="OWNER", password=PASSWORD)
    owner = conn.execute("SELECT * FROM accounts WHERE id=?",
                         (owner_id,)).fetchone()
    hotel_id = services.create_hotel(
        conn, owner, "Test Hotel", roles.hotel_roles())
    ids = {"owner": owner_id, "hotel": hotel_id}

    def mk(key, email, name, role, color="#2f5aa8"):
        aid = auth.create_account(
            conn, email=email, full_name=name, role=role,
            password=PASSWORD, hotel_id=hotel_id, created_by=owner_id,
            color=color)
        ids[key] = aid
        return aid

    mk("gm", "gm@test.example", "Grace Manager", "GM", "#177a45")
    mk("ivanov", "ivanov@test.example", "Ivan Ivanov", "MAINTENANCE",
       "#a8322a")
    mk("petrov", "petrov@test.example", "Petr Petrov", "MAINTENANCE",
       "#64449b")
    mk("housekeeper", "hk@test.example", "Hanna Housekeeper",
       "HOUSEKEEPER")
    mk("checker", "checker@test.example", "Chris Checker", "CHECKER")
    mk("fom", "fom@test.example", "Fiona Front", "FOM")
    mk("ehk", "ehk@test.example", "Elena Executive", "EHK")
    mk("hks", "hks@test.example", "Hugo Supervisor", "HKS")
    mk("rdm", "rdm@test.example", "Roman Rooms", "RDM")
    mk("gsm", "gsm@test.example", "Gina Guest", "GSM")
    mk("gss", "gss@test.example", "Greta Guest", "GSS")
    return conn, ids


def account(conn, ids, key):
    return conn.execute("SELECT * FROM accounts WHERE id=?",
                        (ids[key],)).fetchone()
