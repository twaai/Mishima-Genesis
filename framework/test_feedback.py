import unittest
from improvement import *
from text_rules import apply
class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.model=json.loads(Path("approved-example.json").read_text())["model"]
    def test_fallback(self):
        train=[dict(text="payment "+x,label="Billing") for x in ("now","fails","overdue")]
        selected,_=select(train,[dict(text="login",label="Accounts")])
        self.assertEqual(selected["method"],"original")
    def test_overlap(self):
        seen=set()
        dataset(Path("feedback.jsonl"),seen)
        with self.assertRaises(ValueError): dataset(Path("feedback.jsonl"),seen)
    def test_phrase(self):
        self.assertNotIn("in",self.model["cues"])
        self.assertEqual(predict(self.model,"sign in"),"Accounts")
    def test_preserve(self):
        plan=infer(list(rows(Path("support.jsonl"))))
        self.assertEqual(apply(plan,"AB-100 Test@Example.org | Trouble with my password",self.model)["record"],
            {"ticket":"AB-100","email":"test@example.org","queue":"Accounts"})
    def test_abstain(self):
        self.assertIsNone(predict(self.model,"password and invoice"))
    def test_unknown(self):
        self.assertIsNone(predict(self.model,"explain this please"))
