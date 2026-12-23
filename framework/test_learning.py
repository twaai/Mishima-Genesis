import unittest, tempfile, json
from pathlib import Path
from synthesis import main,search,value,order,records

class Learning(unittest.TestCase):
    def test_square(self):
        self.assertEqual(value(search([dict(x=i,target=i*i) for i in (2,3,5)]),{"x":11}),121)
    def test_ambiguity(self):
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            search([dict(x=i,y=i,target=i) for i in (2,3,5)])
    def test_cycle(self):
        with self.assertRaisesRegex(ValueError,"Circular"):
            order("first",dict(first="second",second="first"))
    def test_bad_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"bad.csv"
            p.write_text("price\n1.5\n")
            with self.assertRaises(ValueError):list(records(p))
    def test_preserve(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"old.csv"
            p.write_text("original")
            with self.assertRaises(FileExistsError):
                main(["apply","profit","orders_demo.csv","--out",str(p)])
            self.assertEqual(p.read_text(),"original")
    def test_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            main(["learn","net","sales.csv","--library",folder])
            self.assertEqual(list(Path(folder).iterdir()),[])
