"""Personal accounts: login/logout, role assignment, session rights."""
import unittest

from bellmanboard import auth, roles, services
from helpers import PASSWORD, account, make_fixture


class AuthTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()

    def tearDown(self):
        self.conn.close()

    def test_login_logout_and_persistence(self):
        ivanov = auth.authenticate(
            self.conn, "ivanov@test.example", PASSWORD)
        self.assertIsNotNone(ivanov)
        token = auth.create_session(self.conn, ivanov["id"])
        got = auth.get_account_by_session(self.conn, token)
        self.assertEqual(got["full_name"], "Ivan Ivanov")
        auth.destroy_session(self.conn, token)
        self.assertIsNone(auth.get_account_by_session(self.conn, token))

    def test_wrong_password_and_unknown_email(self):
        self.assertIsNone(auth.authenticate(
            self.conn, "ivanov@test.example", "nope"))
        self.assertIsNone(auth.authenticate(
            self.conn, "ghost@test.example", PASSWORD))

    def test_deactivated_account_loses_login_and_session(self):
        ivanov = account(self.conn, self.ids, "ivanov")
        token = auth.create_session(self.conn, ivanov["id"])
        auth.set_active(self.conn, ivanov["id"], False)
        self.assertIsNone(auth.authenticate(
            self.conn, "ivanov@test.example", PASSWORD))
        self.assertIsNone(auth.get_account_by_session(self.conn, token))

    def test_role_change_kills_open_session_rights(self):
        rdm = account(self.conn, self.ids, "rdm")
        self.assertTrue(roles.has_cap(rdm["role"], "stats.view"))
        token = auth.create_session(self.conn, rdm["id"])
        self.assertIsNotNone(auth.get_account_by_session(
            self.conn, token))
        gm = account(self.conn, self.ids, "gm")
        auth.set_role(self.conn, rdm["id"], "HKS",
                      hotel_id=gm["hotel_id"])
        # The already-open session no longer resolves: old rights ended.
        self.assertIsNone(auth.get_account_by_session(self.conn, token))
        fresh = auth.authenticate(self.conn, "rdm@test.example",
                                  PASSWORD)
        self.assertEqual(fresh["role"], "HKS")
        self.assertFalse(roles.has_cap(fresh["role"], "stats.view"))

    def test_role_must_be_enabled_for_the_hotel(self):
        gm = account(self.conn, self.ids, "gm")
        services.set_hotel_role_enabled(
            self.conn, account(self.conn, self.ids, "owner"),
            gm["hotel_id"], "GSS", False)
        with self.assertRaises(ValueError):
            auth.create_account(
                self.conn, email="new@test.example", full_name="New",
                role="GSS", password=PASSWORD, hotel_id=gm["hotel_id"])

    def test_gm_creates_personal_account(self):
        gm = account(self.conn, self.ids, "gm")
        aid = auth.create_account(
            self.conn, email="newtech@test.example",
            full_name="New Tech", role="MAINTENANCE",
            password=PASSWORD, hotel_id=gm["hotel_id"],
            created_by=gm["id"])
        row = self.conn.execute("SELECT * FROM accounts WHERE id=?",
                                (aid,)).fetchone()
        self.assertEqual(row["role"], "MAINTENANCE")
        self.assertEqual(row["created_by"], gm["id"])

    def test_no_view_as_anywhere_in_product_code(self):
        import os
        root = os.path.join(os.path.dirname(__file__), "..",
                            "bellmanboard")
        for name in os.listdir(root):
            if name.endswith(".py"):
                text = open(os.path.join(root, name),
                            encoding="utf-8").read()
                self.assertNotIn("bb_view_role", text, name)
                self.assertNotIn("view_role", text, name)
                self.assertNotIn("switch_role", text, name)


if __name__ == "__main__":
    unittest.main()
