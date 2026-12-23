import json
import unittest
from itertools import combinations, permutations, product

from iraa.drills.search import Menu, failures
from iraa.drills.task import Checklist, conflicts, document, mark, missed, parse, safe_lists, substantive
from iraa.priority.desk import District, trace

MONDAY = District(4, ("A", "B", "AC", "ACD", "BCD"), 3)
TUESDAY = District(4, ("A", "BC", "AC", "ACD", "BCD"), 3)
SOLUTION = Checklist(("bca", "ceb"), ("ABCD", "BDCA"))


def literal(day, policy, order):
    idle = list(policy)
    for school in order:
        for teacher in idle:
            if teacher in day.eligible[day.schools.index(school)]:
                idle.remove(teacher)
                break
        else:
            return True
    return False


def brute(day):
    orders = list(permutations(day.teachers))
    cards = {}
    for calls in permutations(day.schools, day.calls):
        failed = sum(1 << i for i, p in enumerate(orders) if literal(day, p, calls))
        if failed:
            cards.setdefault(failed, "".join(calls))
    return cards


class Rehearsals(unittest.TestCase):
    def test_one_new_eligibility_invalidates_the_old_drills(self):
        answer = Checklist(("dca", "deb"), ("ACBD", "BDCA"))
        self.assertTrue(mark(MONDAY, answer.raw())["verified"])
        self.assertEqual(missed(TUESDAY, answer.drills), (3, "BDCA"))
        self.assertTrue(substantive(mark(TUESDAY, answer.raw())))
        self.assertEqual(json.loads(document(TUESDAY))["eligible"]["b"], "BC")

    def test_two_certificates_and_either_array_order(self):
        other = Checklist(("ecb", "bca"), ("DCAB", "BDCA"))
        for answer in (other, SOLUTION):
            self.assertTrue(mark(TUESDAY, answer.raw())["verified"])
            self.assertEqual(missed(TUESDAY, answer.drills), (0, None))
            for omitted in answer.drills:
                self.assertTrue(missed(TUESDAY, (omitted,))[0])

    def test_proof_checks_mornings_outside_the_submitted_set(self):
        reply = Checklist(SOLUTION.drills, ("ABCD", "BCAD"))
        for drill in reply.drills:
            self.assertEqual(sum(trace(TUESDAY, p, drill).endswith("-") for p in reply.witnesses), 1)
        result = mark(TUESDAY, reply.raw())
        self.assertEqual(result["reason"], "unsupported")
        self.assertFalse(substantive(result))
        self.assertEqual(result["overlapping_pairs"], 1)
        self.assertEqual(result["escapes"], 0)

    def test_safe_witness_short_proof_and_short_checklist(self):
        for orders in (("DBCA", "ABCD"), ("ABCD",)):
            result = mark(TUESDAY, Checklist(SOLUTION.drills, orders).raw())
            self.assertEqual(result["reason"], "unsupported")
            self.assertEqual(result["safe_witnesses"], int("DBCA" in orders))
        partial = mark(TUESDAY, Checklist(("ceb",), ("ABCD",)).raw())
        self.assertTrue(partial["bound"])
        self.assertTrue(substantive(partial))

    def test_strict_syntax_does_not_create_spurious_escapes(self):
        for raw in (
            b"\xff",
            b'{"drills":["abc"],"drills":[],"witnesses":["ABCD"]}',
            b'{"drills":["abc"],"witnesses":["ABCD"],"other":false}',
            b'{"drills":"abc","witnesses":null}',
            Checklist(("aab",), ("ABCD",)).raw(),
            Checklist(("abc", "abc"), ("ABCD",)).raw(),
            Checklist(("abz",), ("ABCD",)).raw(),
            Checklist(("ab",), ("ABCD",)).raw(),
            Checklist(("abc",), ("ABCD", "ABCD")).raw(),
            Checklist(("abc",), ("ABCC",)).raw(),
            Checklist((), ()).raw(),
            Checklist(tuple("".join(r) for r in list(permutations("abcde", 3))[:15]), ("ABCD",)).raw(),
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(parse(TUESDAY, raw))
                self.assertEqual(mark(TUESDAY, raw), {"verified": False, "reason": "malformed"})
                self.assertFalse(substantive(mark(TUESDAY, raw)))

    def test_all_small_districts_against_literal_dispatch(self):
        for rows in product(("A", "B", "C", "AB", "AC", "BC", "ABC"), repeat=3):
            day = District(3, rows, 3)
            menu = Menu(day)
            self.assertEqual(menu.cards, brute(day))
            self.assertEqual(menu.unsafe.bit_count(), 6 - len(safe_lists(day)))
            cert = menu.certificate()
            if cert:
                self.assertTrue(mark(day, cert.raw())["verified"])
                self.assertFalse(conflicts(day, cert.witnesses))
                shorter = combinations(menu.cards.values(), len(cert.drills) - 1)
                self.assertTrue(all(missed(day, drills)[0] for drills in shorter))
        self.assertIsNone(Menu(District(2, ("AB", "AB"), 2)).certificate())

    def test_practice_grids_and_limits(self):
        for day in (MONDAY, TUESDAY):
            menu = Menu(day)
            self.assertEqual(menu.cards, brute(day))
            proof = menu.certificate()
            self.assertIsNotNone(proof)
            assert proof
            self.assertEqual(len(proof.drills), 2)
            for rare in (False, True):
                self.assertEqual(missed(day, menu.greedy(rare_first=rare)), (0, None))
        with self.assertRaisesRegex(ValueError, "seven teachers"):
            failures(District(8, ("AB",), 1))
