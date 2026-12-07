"""The owner's mandatory acceptance scenario, verbatim:

GM assigns Ivanov the Maintenance role -> Ivanov signs in on his own
account and sees only his tasks -> Petrov (also Maintenance, own
login) sees only his -> when Ivanov closes a task the system records
that Ivanov closed it -> after sign-out and a fresh sign-in the data
is still there.  Petrov must not open or change Ivanov's task by a
direct link, and a staff member must not open GM functions.
"""
import unittest

from bellmanboard import auth, services
from helpers import PASSWORD, account, make_fixture


class AcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = account(self.conn, self.ids, "gm")
        self.ivanov = account(self.conn, self.ids, "ivanov")
        self.petrov = account(self.conn, self.ids, "petrov")
        for number in ("101", "102"):
            services.add_room(self.conn, self.gm, number, "Main", "1")
        rooms = services.list_rooms(self.conn, self.gm)
        self.t_ivanov = services.create_ticket(
            self.conn, self.gm, "Leaking tap", "Room 101", "urgent",
            rooms[0]["id"])
        services.assign_ticket(self.conn, self.gm, self.t_ivanov,
                               self.ivanov["id"])
        self.t_petrov = services.create_ticket(
            self.conn, self.gm, "Broken lamp", "Room 102", "normal",
            rooms[1]["id"])
        services.assign_ticket(self.conn, self.gm, self.t_petrov,
                               self.petrov["id"])

    def tearDown(self):
        self.conn.close()

    def test_each_technician_sees_only_his_own_tasks(self):
        ivan_list = services.list_tickets(self.conn, self.ivanov)
        self.assertEqual([t["id"] for t in ivan_list],
                         [self.t_ivanov])
        petr_list = services.list_tickets(self.conn, self.petrov)
        self.assertEqual([t["id"] for t in petr_list],
                         [self.t_petrov])

    def test_direct_link_to_colleagues_task_is_refused(self):
        with self.assertRaises(PermissionError):
            services.get_ticket(self.conn, self.petrov, self.t_ivanov)
        with self.assertRaises(PermissionError):
            services.work_ticket(self.conn, self.petrov,
                                 self.t_ivanov, "in_progress")
        with self.assertRaises(PermissionError):
            services.work_ticket(self.conn, self.petrov,
                                 self.t_ivanov, "closed")

    def test_closing_records_the_person_and_survives_relogin(self):
        services.work_ticket(self.conn, self.ivanov, self.t_ivanov,
                             "in_progress")
        services.work_ticket(self.conn, self.ivanov, self.t_ivanov,
                             "closed")
        # Sign out and back in: the result persists, with the name.
        token = auth.create_session(self.conn, self.gm["id"])
        auth.destroy_session(self.conn, token)
        gm2 = auth.authenticate(self.conn, "gm@test.example", PASSWORD)
        ticket = services.get_ticket(self.conn, gm2, self.t_ivanov)
        self.assertEqual(ticket["status"], "closed")
        self.assertEqual(ticket["closed_by"], self.ivanov["id"])

    def test_manager_sees_all_tasks(self):
        rows = services.list_tickets(self.conn, self.gm)
        self.assertEqual({t["id"] for t in rows},
                         {self.t_ivanov, self.t_petrov})

    def test_staff_cannot_open_gm_functions(self):
        hk = account(self.conn, self.ids, "housekeeper")
        with self.assertRaises(PermissionError):
            services.hotel_staff(self.conn, hk)
        with self.assertRaises(PermissionError):
            services.create_hotel(self.conn, hk, "Nope", ["GM"])
        with self.assertRaises(PermissionError):
            services.assign_ticket(self.conn, self.ivanov,
                                   self.t_petrov, self.ivanov["id"])
        with self.assertRaises(PermissionError):
            services.add_supply_item(self.conn, self.ivanov, "Soap")


if __name__ == "__main__":
    unittest.main()
