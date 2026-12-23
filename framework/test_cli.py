import unittest,json
from pathlib import Path
from mishima import validate
class Checks(unittest.TestCase):
    def test_demo(self):
        self.assertEqual(len(validate(json.loads(Path("pulse.json").read_text(encoding="utf-8-sig")))),3)
    def reject(self,src,path="x.py"):
        with self.assertRaises((SyntaxError,ValueError)):
            validate({"name":"example","files":{path:src}})
    def test_stub(self): self.reject("def missing(value):\n    pass")
    def test_escape(self): self.reject("print('outside destination')","../out.py")
    def test_syntax(self): self.reject("def invalid(:")
    def test_call(self): self.reject("def twice(x): return x*2\ntwice()")
if __name__=="__main__": unittest.main(verbosity=2)
