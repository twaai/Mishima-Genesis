import json,sqlite3,subprocess,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path
import workspace

AREA="width,height,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
USABLE="area,waste,target\n56,3,53\n20,1,19\n15,6,9\n48,2,46\n24,5,19"
SUM="width,height,target\n2,3,5\n4,5,9\n6,7,13\n3,8,11"
CROSS_A="b,dummy,target\n1,5,2\n2,9,4\n3,1,6\n4,7,8"
CROSS_B="a,dummy,target\n1,5,2\n2,9,4\n3,1,6\n4,7,8"

def send(db,prompt,sid=""):
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"test.sqlite"
        for csv,name in [(AREA,"area"),(USABLE,"usable_area"),(SUM,"sumwh")]:
            chat=send(self.db,csv)
            send(self.db,"/save "+name,chat["id"])

    def answer(self,prompt,sid=""):
        return send(self.db,prompt,sid)["history"][-1]["answer"]

    def test_save_order_run_and_restart(self):
        out=self.answer("/workflow save build_area usable_area area")
        self.assertIn("build_area: area -> usable_area",out)
        self.assertIn("Inputs needed: height, waste, width",out)
        self.assertIn("Final output: usable_area",out)
        listed=self.answer("/workflow list")
        self.assertIn("build_area",listed)
        run=self.answer("/workflow run build_area width=12 height=9 waste=7")
        self.assertIn("1. area = (height * width)",run)
        self.assertIn("2. usable_area = (area - waste)",run)
        self.assertIn("Result: usable_area = 101",run)
        code=("import json,sys,workspace;"
              "print(json.dumps(workspace.session(sys.argv[1],dict(action='send',prompt=sys.argv[2]))['history'][-1]))")
        reply=json.loads(subprocess.check_output(
            [sys.executable,"-B","-c",code,str(self.db),"Use build_area with width 5, height 6 and waste 4."],text=True))
        self.assertIn("Result: usable_area = 26",reply["answer"])
        self.assertIn("No new formula was fitted for this request.",reply["answer"])

    def test_branching_multiple_outputs_and_show(self):
        self.answer("/workflow save two_tools area sumwh")
        shown=self.answer("/workflow show two_tools")
        self.assertIn("Dependency order: area -> sumwh",shown)
        self.assertIn("Inputs needed: height, width",shown)
        self.assertIn("Final output(s): area, sumwh",shown)
        run=self.answer("/workflow run two_tools width=4 height=5")
        self.assertIn("Results: area = 20, sumwh = 9",run)

    def test_cycle_and_validation_errors(self):
        a=send(self.db,CROSS_A); send(self.db,"/save a",a["id"])
        b=send(self.db,CROSS_B); send(self.db,"/save b",b["id"])
        with self.assertRaisesRegex(ValueError,"Circular"):
            self.answer("/workflow save loop a b")
        with self.assertRaisesRegex(ValueError,"two or more"):
            self.answer("/workflow save one area")
        with self.assertRaisesRegex(ValueError,"distinct"):
            self.answer("/workflow save dup area area")
        with self.assertRaisesRegex(ValueError,"Unknown"):
            self.answer("/workflow save bad area missing_skill")
        self.answer("/workflow save build_area area usable_area")
        with self.assertRaisesRegex(ValueError,"already used by a saved tool"):
            self.answer("/workflow save area area usable_area")
        chat=send(self.db,AREA)
        with self.assertRaisesRegex(ValueError,"already used by a workflow"):
            send(self.db,"/save build_area",chat["id"])
        with self.assertRaisesRegex(ValueError,"Workflow name already saved"):
            self.answer("/workflow save build_area area usable_area")
        with self.assertRaisesRegex(ValueError,"Expected inputs"):
            self.answer("/workflow run build_area width=12 height=9")
        with self.assertRaisesRegex(ValueError,"Expected inputs"):
            self.answer("/workflow run build_area width=12 height=9 waste=7 depth=1")

    def test_chat_missing_extra_conflict_and_delete(self):
        self.answer("/workflow save build_area area usable_area")
        missing=send(self.db,"Run build_area with width 12")
        text=missing["history"][-1]["answer"]
        self.assertIn("Workflow build_area",text)
        self.assertIn("height, waste",text)
        self.assertNotIn("Result:",text)
        follow=self.answer("height 9, waste 7",missing["id"])
        self.assertIn("Result: usable_area = 101",follow)
        extra=self.answer("Use build_area with width 12, height 9, waste 7, depth 2")
        self.assertIn("extra input",extra)
        self.assertIn("depth",extra)
        self.assertNotIn("Result:",extra)
        conflict=self.answer("Use build_area with width 12, width 13, height 9, waste 7")
        self.assertIn("Conflicting values",conflict)
        self.assertNotIn("Result:",conflict)
        delete=self.answer("/workflow delete build_area")
        self.assertIn("Deleted workflow build_area",delete)
        self.assertIn("No saved workflows",self.answer("/workflow list"))
        self.assertIn("area",self.answer("/tools"))
        self.assertIn("usable_area",self.answer("/tools"))

    def test_damaged_skill_and_damaged_workflow_rejected(self):
        self.answer("/workflow save build_area area usable_area")
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",(json.dumps(["+","width","height"]),))
        with self.assertRaisesRegex(ValueError,"Workflow dependency failed its checks"):
            self.answer("/workflow run build_area width=12 height=9 waste=7")
        chat=self.answer("Use build_area with width 12 height 9 waste 7")
        self.assertIn("Rejected damaged workflow",chat)
        self.assertNotIn("Result:",chat)
        listed=self.answer("/workflow list")
        self.assertIn("invalid workflow",listed)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='area'",(json.dumps(["*","width","height"]),))
            c.execute("UPDATE workflows SET steps=? WHERE name='build_area'",(json.dumps(["usable_area","area"]),))
        with self.assertRaisesRegex(ValueError,"Stored workflow failed its checks"):
            self.answer("/workflow run build_area width=12 height=9 waste=7")
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE workflows SET steps=? WHERE name='build_area'",(json.dumps(["area","missing"]),))
        with self.assertRaisesRegex(ValueError,"Stored workflow failed its checks"):
            self.answer("/workflow show build_area")
