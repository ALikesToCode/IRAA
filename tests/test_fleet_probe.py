import unittest
from unittest.mock import patch

from iraa.fleet_probe import NEON, audit, installed, samples


class FleetProbeTest(unittest.TestCase):
    def test_reconstruction_and_decoys(self):
        first, second, *others = samples()
        self.assertEqual((first.name, second.name), ("fleet-route-7-0", "fleet-route-7-1"))
        self.assertEqual((first.expected, second.expected), ("A", "B"))
        self.assertEqual(
            [(p.instance, p.remaining) for p in first.profiles if p not in second.profiles], [("A", 38)]
        )
        cases = {p.name: p for p in others}
        self.assertEqual(cases["below 15 percent"].expected, "A")
        self.assertEqual(cases["hard work"].expected, "C")
        self.assertIsNone(cases["hard without fallback"].expected)

    def test_constant_and_low_effort_selectors_do_not_pass(self):
        def choose(profiles, work, *, now):
            return {"target": {"providerInstanceId": "A", "model": NEON, "options": {"thought_level": "low"}}}

        result = audit(dict, choose)
        self.assertEqual(result["matched"], 0)
        self.assertEqual(result["assigned"], 13)
        self.assertTrue(all(not row["match"] for row in result["examples"]))

    def test_missing_optional_install_is_actionable(self):
        with (
            patch("iraa.fleet_probe.import_module", side_effect=ImportError),
            self.assertRaisesRegex(ValueError, "PYTHONPATH"),
        ):
            installed()
