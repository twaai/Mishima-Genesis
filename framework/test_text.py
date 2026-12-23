import unittest
from text_rules import infer,apply
from verify_text import training,stock

class TextTests(unittest.TestCase):
    def test_refuse_ambiguous(self):
        data=list(stock())
        for row in data:
            row["text"]+="; Copy: "+row["target"]["item"].upper()
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            infer(data)
    def test_conflict(self):
        self.assertIn("review",apply(infer(list(training())),"parcel invoice AB-111 x@demo.org"))
    def test_no_guess(self):
        self.assertIn("review",apply(infer(list(training())),"password AB-111 x@demo.org"))
    def test_variable(self):
        with self.assertRaises(ValueError):
            infer(list(stock())[:1])
    def test_duplicate(self):
        self.assertIn("review",apply(infer(list(stock())),"Product: red; Product: blue; Bin: A"))
    def test_reordered(self):
        self.assertEqual(apply(infer(list(stock())),"product=  GLASS jar | BIN = rr")["record"],dict(item="glass jar",location="RR"))
