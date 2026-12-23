import unittest,json
from pathlib import Path
from mishima import stages_for
class Planning(unittest.TestCase):
    def test_cycle(self):
        with self.assertRaisesRegex(ValueError,"Circular"):
            stages_for({"a.py":"import b","b.py":"import a"})
    def test_missing(self):
        with self.assertRaisesRegex(ValueError,"missing"):
            stages_for({"lib/a.py":"from .missing import x"})
    def test_stages(self):
        stages=stages_for(json.loads(Path("questions.json").read_text())["files"])
        self.assertEqual(stages[0],("answers/index.py","answers/records.py"))
        self.assertEqual(stages[-1],("test_answers.py",))
        self.assertEqual(len(stages),5)
