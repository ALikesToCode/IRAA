import unittest

from iraa.dockets import locate
from iraa.file_numbers import block
from tools.desk_data import TARGET, cases, render


class DeskExportTest(unittest.TestCase):
    def test_reproduce_published_cases(self):
        self.assertEqual(TARGET.read_bytes(), render().encode())

    def test_all_synthetic_entries_match_the_study(self):
        for source in cases():
            for version, case in enumerate(block(source["seed"])):
                rows = [entry.copy() for entry in source["rows"]]
                if version & 1:
                    i, new = source["revision"]
                    rows[i][5] = new
                if version & 2:
                    i, new = source["alternate"]
                    rows[i][1] = new
                self.assertEqual(source["request"], case.facts["lookup"])
                for entry, expected in zip(rows, case.facts["journal"], strict=True):
                    office, file, edition, status, values = expected
                    self.assertEqual(entry[:4], [office, file, edition, status])
                    self.assertEqual(entry[4:], [values[k] for k in ("code", "queued_grant", "active_grant")])
                selected = rows[source["revision"][0]]
                self.assertEqual(selected[4], locate(case.facts)["code"])
                actions = [w.value for w in case.alternatives[0]]
                self.assertEqual(actions, [selected[4]] if selected[5] == selected[6] else [])
