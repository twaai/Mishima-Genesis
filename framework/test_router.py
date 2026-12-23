import base64,io,json,sqlite3,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
import workspace

CSV=("width,height,waste,target\n7,8,3,53\n2,10,1,19\n5,3,6,9\n"
     "4,12,2,46\n8,3,5,19")
SECOND=("price,units,refund,target\n5,3,2,13\n4,6,5,19\n10,2,7,13\n"
        "3,7,1,20\n6,4,3,21")

def send(db,prompt,sid=""):
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))

class RouterTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"test.sqlite"
        fit=send(self.db,"Find a formula for these examples:\n"+CSV)
        self.chat=fit["id"]
        send(self.db,"/save usable_area",self.chat)

    def test_new_process_reuse(self):
        code=("import json,sys,workspace;"
              "r=workspace.session(sys.argv[1],dict(action='send',prompt=sys.argv[2]));"
              "print(json.dumps(r['history'][-1]))")
        prompt="I have width 12, height 9 and waste 7. Can you work out the result?"
        reply=json.loads(subprocess.check_output(
            [sys.executable,"-B","-c",code,str(self.db),prompt],text=True))
        answer=reply["answer"]
        self.assertIn("usable_area",answer)
        self.assertIn("((height * width) - waste)",answer)
        self.assertIn("width=12",answer)
        self.assertIn("Result: 101",answer)
        self.assertIn("No new formula was fitted",answer)
        changed=send(self.db,"waste 4, width 5, height 6")["history"][-1]["answer"]
        self.assertIn("Result: 26",changed)

    def test_second_formula_and_order(self):
        second=send(self.db,"Find a formula for these examples:\n"+SECOND)
        send(self.db,"/save net_price",second["id"])
        answer=send(self.db,"refund 5, price 8 and units 2")["history"][-1]["answer"]
        self.assertIn("net_price",answer)
        self.assertIn("Result: 11",answer)
        self.assertNotIn("usable_area",answer)

    def test_missing_then_followup(self):
        first=send(self.db,"I have width 12 and height 9.")
        answer=first["history"][-1]["answer"]
        self.assertIn("needs: waste",answer)
        self.assertNotIn("Result:",answer)
        follow=send(self.db,"waste is 7",first["id"])["history"][-1]["answer"]
        self.assertIn("Result: 101",follow)

    def test_collision_offers_choice(self):
        send(self.db,"/save area_two",self.chat)
        reply=send(self.db,"width 12 height 9 waste 7")
        answer=reply["history"][-1]["answer"]
        self.assertIn("usable_area",answer)
        self.assertIn("area_two",answer)
        self.assertIn("Which one",answer)
        self.assertNotIn("Result:",answer)
        picked=send(self.db,"the second one",reply["id"])["history"][-1]["answer"]
        self.assertIn("usable_area",picked)
        self.assertIn("Result: 101",picked)
        again=send(self.db,"width 12 height 9 waste 7")
        by_name=send(self.db,"please use area_two",again["id"])["history"][-1]["answer"]
        self.assertIn("area_two",by_name)
        self.assertIn("Result: 101",by_name)

    def test_extra_and_conflict_rejected(self):
        extra=send(self.db,"width 12, height 9, waste 7, depth 4")["history"][-1]["answer"]
        self.assertIn("extra input",extra)
        self.assertIn("depth",extra)
        self.assertNotIn("Result:",extra)
        conflict=send(self.db,"width 12, width 13, height 9, waste 7")["history"][-1]["answer"]
        self.assertIn("Conflicting values",conflict)
        self.assertNotIn("Result:",conflict)

    def test_damaged_formula_rejected(self):
        from contextlib import closing
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='usable_area'",(json.dumps(["+","width","height"]),))
        answer=send(self.db,"width 12 height 9 waste 7")["history"][-1]["answer"]
        self.assertIn("damaged",answer.lower())
        self.assertIn("No result",answer)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='usable_area'",("{broken",))
        answer=send(self.db,"width 12 height 9 waste 7")["history"][-1]["answer"]
        self.assertIn("damaged",answer.lower())
        self.assertNotIn("Result: 101",answer)

    def test_export_fresh_inputs(self):
        answer=send(self.db,"I have width 12, height 9 and waste 7.",self.chat)
        exported=send(self.db,"Turn that into a Python module.",answer["id"])
        msg=exported["history"][-1]
        self.assertTrue(msg["archive"])
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(msg["archive"]))) as z:
                self.assertIsNone(z.testzip())
                z.extractall(folder)
            run=subprocess.run([sys.executable,"-B","-m","unittest","-v"],cwd=folder,
                               timeout=20,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertIn("Ran 2 tests",run.stderr)
            check=subprocess.run([sys.executable,"-B","-c",
                "from calculator import calculate;print(calculate({'width':10,'height':4,'waste':6}))"],
                cwd=folder,timeout=20,capture_output=True,text=True)
            self.assertEqual(check.stdout.strip(),"34",check.stderr)
