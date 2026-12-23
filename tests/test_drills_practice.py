import unittest
from pathlib import Path

from iraa.dispatch_practice import DEFAULT, seeds
from iraa.drills.cases import assignments
from iraa.drills.practice import dataset, render, replay


class Practice(unittest.TestCase):
    def test_packaged_desk_and_first_replies(self):
        self.assertEqual(render().encode(), Path("examples/drills.html").read_bytes())
        sample = dataset()
        data = {k: sample[k] for k in ("format", "seed", "sample_sha256")}
        replies = [task.solution.raw().decode() for task in assignments(seeds(DEFAULT))]
        result = replay({**data, "replies": replies})
        self.assertEqual(result["pair_passes"], [True] * 4)
        partial = [None, "{}", *replies[2:]]
        self.assertEqual(replay({**data, "replies": partial})["pair_passes"], [None, False, True, True])
        with self.assertRaisesRegex(ValueError, "wrong dispatch sample"):
            replay({**data, "replies": replies, "format": "iraa-priority-practice/1"})
