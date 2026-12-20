import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import assignment_map, evidence, plan
from tests.test_evidence import infer
from tests.test_recurring import jobs
from tests.test_transfer import WORKFLOWS, resolve
from tests.test_trial import MODEL, OTHER


class AssignmentMapTest(unittest.TestCase):
    def test_choices_and_holds_stay_attached_to_their_test_seed(self):
        groups = jobs(flip=True)
        with patch("iraa.recurring.load_samples", return_value=(groups, {}, [])):
            report = assignment_map.cohort([])
        data = report["scores"]
        full = data[""]["rules"]["screened"]
        self.assertEqual((full["held"], full["passed"], full["assigned"]), (8, 0, 12))
        a = data["a"]
        self.assertEqual(a["choices"]["53"]["screened"], MODEL.label)
        self.assertIsNone(a["choices"]["29"]["screened"])
        self.assertEqual(a["rules"]["screened"]["calls"], 4)
        self.assertEqual(a["rules"]["screened"]["held"], 4)
        self.assertEqual(a["workers"][OTHER.label]["passed"], 1)
        for rule, result in data[""]["rules"].items():
            for key in ("held", "calls", "verified", "done", "false", "damage", "length", "tokens"):
                self.assertEqual(result[key], sum(data[j]["rules"][rule][key] for j in ("a", "b")))

    def test_missing_suppresses_partial_worker_and_all_routing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "data"
            design = plan.Design((MODEL, OTHER), ("single",), seeds=(7, 29, 53), workflows=WORKFLOWS)
            study = plan.freeze(root, design)
            evidence.run_pending(study, infer, resolve, Mock(), 1)
            snapshot = assignment_map.cohort([root])
            data = snapshot["scores"][""]
            self.assertEqual(data["rules"], {})
            self.assertEqual(sum(w["covered"] for w in data["workers"].values()), 1)
            self.assertTrue(all("passed" not in w for w in data["workers"].values()))
            dest = root / "guide.html"
            args = ["--group", str(root), "--html", str(dest)]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(assignment_map.main(args), 0)
                self.assertEqual(assignment_map.main(args), 2)
            self.assertEqual(dest.read_text(), assignment_map.render([snapshot]))

    def test_embedded_data_cannot_end_script_or_load_remote_code(self):
        sample = {"name": "</script><img src=x>&", "seeds": [7]}
        html = assignment_map.render([sample])
        self.assertNotIn(sample["name"], html)
        self.assertNotIn("<script src", html)
        payload = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(payload), [sample])
        with self.assertRaises(ValueError):
            assignment_map.render([])

    def test_one_complete_setting_has_worker_metrics_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "data"
            design = plan.Design((MODEL,), ("single",), seeds=(7, 29, 53), workflows=WORKFLOWS)
            study = plan.freeze(root, design)
            evidence.run_pending(study, infer, resolve, Mock())
            data = assignment_map.cohort([root])["scores"][""]
            self.assertEqual(data["rules"], {})
            self.assertEqual(data["workers"][MODEL.label]["covered"], 30)
            self.assertEqual(data["workers"][MODEL.label]["tokens"], 6900)
