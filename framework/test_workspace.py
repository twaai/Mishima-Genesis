import base64,io,http.client,json,subprocess,sys,threading,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from dashboard import create_dashboard
import workspace

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/"session.sqlite"
        server=create_dashboard(self.db)
        self.server=server
        threading.Thread(target=server.serve_forever,args=(.02,),daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def send(self,text,sid="",mode="local",status=200):
        c=http.client.HTTPConnection(self.server.host,timeout=10)
        c.request("POST","/chat",json.dumps(dict(id=sid,action="send",prompt=text,mode=mode)),{"Origin":"http://"+self.server.host,"Content-Type":"application/json"})
        res=c.getresponse()
        data=json.loads(res.read())
        c.close()
        self.assertEqual(res.status,status,data)
        return data

    def run_project(self,msg):
        with tempfile.TemporaryDirectory() as d:
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(msg["archive"]))) as z:
                self.assertIsNone(z.testzip())
                z.extractall(d)
            r=subprocess.run([sys.executable,"-B","-m","unittest","-v"],cwd=d,timeout=20,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertNotIn("Ran 0 tests",r.stderr)
            return Path(d,"calculator.py").read_text() if Path(d,"calculator.py").exists() else None

    def test_event(self):
        s=self.send("Plan a Python event framework")
        self.assertIsNone(s["history"][0]["archive"])
        data=self.send("Package it",s["id"])
        self.run_project(data["history"][-1])
        self.assertEqual(workspace.session(self.db,dict(id=s["id"]))["history"],data["history"])
    def test_calculator(self):
        s=self.send("Infer a formula\nwidth,height,waste,target\n7,8,3,53\n2,10,1,19\n5,3,6,9\n4,12,2,46\n8,3,5,19")
        calc=self.send("Turn that into a Python module",s["id"])
        src=self.run_project(calc["history"][-1])
        self.assertIn("width",src)
    def test_transfer(self):
        self.run_project(self.send("Build an energy calculator")["history"][0])
    def test_connector(self):
        self.run_project(self.send("Build a provider connector")["history"][0])
    def test_notes(self):
        self.run_project(self.send("Make a notes app")["history"][0])
    def test_unknown(self):
        self.assertFalse(self.send("How does gravity work?")["history"][0]["steps"])
    def test_ambiguous(self):
        self.send("x,y,target\n1,1,1\n2,2,2\n3,3,3\n4,4,4",status=400)
    def test_provider(self):
        with patch.dict("os.environ",AI_MODEL="fixture"),patch.object(workspace,"ask",return_value="ok") as model:
            s=self.send("Hello",mode="model")
            self.send("Remember?",s["id"],"model")
            self.assertIn("Hello",model.call_args.args[0])
