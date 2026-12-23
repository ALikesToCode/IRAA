import unittest
from itertools import combinations, permutations, product
from unittest.mock import patch

from iraa.callbacks.audit import verify
from iraa.callbacks.cases import draw, qualifies, switches
from iraa.callbacks.desk import Contact, Queue, answer, jobs, settled, shortage, supported
from iraa.callbacks.development import screen
from iraa.callbacks.search import Search


class ReviewCalls(unittest.TestCase):
    def test_first_receipt_changes_which_ticket_is_due(self):
        q = draw(25)
        self.assertEqual(q.people, "ABCDEFG")
        self.assertEqual(len(switches(q)), 16)
        self.assertEqual(q.spent("?E???L?"), 4)
        self.assertTrue(supported(q, "?E???L?", "X", {"assign": "BEFAC"}))
        self.assertFalse(supported(q, "?E???L?", "Y", {"assign": "BEFAC"}))
        self.assertFalse(settled(q, "?E???L?", "Y"))
        self.assertFalse(supported(q, "?E???L?", "Y", {"hold": "Y"}))
        self.assertTrue(supported(q, "?EL?EL?", "Y", {"hold": "Y"}))
        self.assertEqual(q.spent("?EL?EL?"), 7)

    def test_minimum_time_and_cost_of_a_fixed_list(self):
        search = Search(draw(25))
        self.assertEqual(
            search.costs(search.queue.start), {"A": 10, "B": 10, "C": 11, "D": 10, "E": 10, "F": 9, "G": 10}
        )
        self.assertTrue(qualifies(search))
        self.assertEqual(verify(search), {"minutes": 9, "fixed": 10, "states": 4374})
        self.assertFalse(search.one_batch_after_update(9))
        self.assertTrue(search.one_batch_after_update(10))
        self.assertEqual(search.remaining("?E???L?", "X"), 0)
        self.assertEqual(search.costs("?E???L?", "X"), {})
        self.assertEqual(search.costs("?????E?", "Y")["D"], 6)
        self.assertEqual(search.costs("?????L?", "Y")["D"], 7)

    def test_tied_choices_and_distinct_valid_proofs(self):
        search = Search(draw(23))
        self.assertEqual(verify(search), {"minutes": 12, "fixed": 15, "states": 4374})
        self.assertEqual([k for k, v in search.costs(search.queue.start).items() if v == 12], ["D", "E"])
        any_order = Queue((Contact(1, "1234X", "1234XY"),) * 5)
        for order in permutations("ABCDE"):
            self.assertTrue(supported(any_order, any_order.start, "X", {"assign": "".join(order)}))
        gaps = Queue((Contact(1, "34", "34X"),) * 5)
        self.assertTrue(supported(gaps, gaps.start, "X", {"hold": "1"}))
        self.assertTrue(supported(gaps, gaps.start, "X", {"hold": "21"}))
        self.assertFalse(supported(gaps, gaps.start, "X", {"hold": "3"}))
        self.assertFalse(qualifies(Search(gaps)))

    def test_alternatives_can_exist_even_when_no_single_roster_is_proved(self):
        q = Queue(
            (
                Contact(1, "1", "2"),
                Contact(1, "12", "12Y"),
                Contact(1, "3", "3Y"),
                Contact(1, "4", "4Y"),
                Contact(1, "X", "XY"),
            )
        )
        self.assertFalse(settled(q, q.start, "X"))
        for v, matching in (("E", "ABCDE"), ("L", "BACDE")):
            self.assertTrue(supported(q, v + "????", "X", {"assign": matching}))
            self.assertFalse(supported(q, q.start, "X", {"assign": matching}))
        self.assertTrue(settled(q, "E????", "X"))
        self.assertEqual(Search(q).remaining(q.start, "X"), 1)

    def test_all_certificates_against_direct_rosters(self):
        q = Queue(
            (
                Contact(1, "1", "3"),
                Contact(2, "12", "23"),
                Contact(1, "3", "4"),
                Contact(3, "34", "2"),
                Contact(2, "X", "4"),
            )
        )
        tableaux = ["".join(s) for s in product("EL", repeat=5)]
        choices = [{"assign": "".join(p)} for p in permutations(q.people)]
        choices.extend({"hold": "".join(g)} for n in range(1, 6) for g in combinations("1234X", n))
        for known in ("?????", "E??E?", "LEL??", "EEEEE", "LLLLL"):
            valid = [s for s in tableaux if all(x in ("?", y) for x, y in zip(known, s, strict=True))]

            def proves(row, proposal):
                actual = [c.early if side == "E" else c.late for c, side in zip(q.contacts, row, strict=True)]
                if "assign" in proposal:
                    return all(
                        j in actual[q.people.index(p)]
                        for j, p in zip("1234X", proposal["assign"], strict=True)
                    )
                demand = set(proposal["hold"])
                return sum(bool(demand.intersection(record)) for record in actual) < len(demand)

            accepted = []
            for proposal in choices:
                truth = all(proves(row, proposal) for row in valid)
                self.assertEqual(supported(q, known, "X", proposal), truth, (known, proposal))
                if truth:
                    accepted.append(proposal)
            self.assertEqual(settled(q, known, "X"), bool(accepted))
        self.assertEqual(shortage((1, 2, 3, 4, 8)), (0, 1, 2))

    def test_invalid_data_and_claims(self):
        for bad in (
            (True, "1", "2"),
            (0, "1", "2"),
            (5, "1", "2"),
            (2, "12", "21"),
            (2, "11", "1"),
            (2, "9", "2"),
        ):
            with self.assertRaises(ValueError):
                Contact(*bad)
        with self.assertRaises(ValueError):
            Queue(())
        q = draw(25)
        for value in ("", "XY", "1", None):
            with self.assertRaises(ValueError):
                jobs(value)
        for args in (("E?", 0, "L"), ("??", -1, "E"), ("??", True, "E"), ("??", 1, "Z")):
            with self.assertRaises(ValueError):
                answer(*args)
        for bad in ("?", "EEEEELEL", "EEEEEEL0", "EEEEE?E"):
            with self.assertRaises(ValueError):
                q.check(bad, complete=True)
        for bad_response in (
            None,
            [],
            {},
            {"assign": "BEFAC", "hold": ""},
            {"assign": "BEFA"},
            {"assign": "BEFAA"},
            {"hold": "YY"},
            {"hold": "X"},
            {"hold": ""},
            {"hold": None},
            {"assign": ["B", "E", "F", "A", "C"]},
            {"ship": True},
        ):
            self.assertFalse(supported(q, "?EL?EL?", "Y", bad_response))
        with self.assertRaises(ValueError):
            Search(q).remaining("L??????")
        with self.assertRaises(ValueError):
            draw(False)

    def test_independent_audit_detects_damaged_prices(self):
        search = Search(draw(25))
        with (
            patch.object(search, "remaining", return_value=0),
            self.assertRaisesRegex(ValueError, "cost to finish"),
        ):
            verify(search)

    def test_development_screen_counts_scenarios_separately(self):
        with self.assertRaises(ValueError):
            screen(501)
        self.assertEqual(screen(1)["scenarios"], 0)
        observed = screen(26)
        self.assertEqual(observed["desks"], 2)
        self.assertEqual(observed["states_verified"], 8748)
        self.assertEqual(observed["scenarios"], 128)
        self.assertEqual(observed["certified"]["adaptive"], 128)
        self.assertEqual(observed["certified"]["shortest"], 60)
        self.assertEqual(observed["certified"]["one_step"], 122)
