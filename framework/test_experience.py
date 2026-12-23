import unittest,subprocess,tempfile,sys,random,json,sqlite3
from pathlib import Path
import workspace,experience as xp,synthesis as syn

def example(i):
    rng=random.Random(100+i)
    header="width,height,waste,target"
    data=[]
    for _ in range(7):
        a,b,c=rng.sample(range(1,40),3)
        data.append(f"{a},{b},{c},{a*b-c}")
    return header+"\n"+"\n".join(data)

class ExperienceTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/'local.sqlite'
    def learn(self,i):
        return workspace.session(self.db,dict(action="send",prompt=example(i),mode="learn"))
    def test_restart(self):
        s=self.learn(1)
        code="import workspace,sys,json; print(json.dumps(workspace.session(sys.argv[1],{})))"
        check=json.loads(subprocess.check_output([sys.executable,"-B","-c",code,str(self.db)]))
        self.assertEqual(check["last"],list(s["last"]))
        self.assertEqual(check["count"],1)
        self.assertEqual(self.learn(2)["count"],2)
    def test_undo(self):
        a=self.learn(3)
        b=self.learn(4)
        with self.assertRaises(ValueError):workspace.session(self.db,dict(action="undo",last=a["last"][0]))
        restored=workspace.session(self.db,dict(action="undo",last=b["last"][0]))
        self.assertEqual(a["last"],restored["last"])
        self.assertEqual(b["history"][-1]["answer"],self.learn(4)["history"][-1]["answer"])
    def test_optin(self):
        self.assertEqual(workspace.session(self.db,dict(action="send",prompt=example(1)))["count"],0)
        self.learn(1)
        lines=example(1).splitlines()
        self.assertEqual(workspace.session(self.db,dict(action="send",mode="learn",prompt="\n".join([lines[0]]+lines[:0:-1])))["count"],1)
    def test_rejection(self):
        with self.assertRaises(ValueError):
            workspace.session(self.db,dict(action="send",mode="learn",prompt="a,b,c,target\n1,1,3,1\n2,2,4,2\n3,3,1,3\n4,4,1,4"))
        self.assertEqual(workspace.session(self.db,{})["count"],0)
    def test_identical_results(self):
        for i in range(12):
            rows=workspace.transfer.read(example(i))
            match=syn.search(rows)
            result=self.learn(i)
            self.assertIn("First guess",result["history"][-1]["answer"])
            self.assertEqual(xp.signature(match),xp.signature(("-",("*","width","height"),"waste")))
    def test_reuse(self):
        self.assertEqual(len(xp.catalog(tuple('abcdef'))),460)

