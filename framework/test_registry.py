import tempfile,subprocess,sys,unittest
from pathlib import Path
import dashboard,workspace
class Registry(unittest.TestCase):
    def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"test.sqlite"
            def send(q,sid=""):return workspace.session(db,dict(action="send",prompt=q,id=sid))
            sid=send("width,height,waste,target\n7,8,3,53\n2,10,1,19\n5,3,6,9\n4,12,2,46\n8,3,5,19")["id"]
            send("/save area",sid)
            self.assertIn("area",send("/tools")["history"][0]["answer"])
            with self.assertRaises(ValueError):send("/save area",sid)
            with self.assertRaises(ValueError):send("/run area width=8")
            code="import workspace,sys;print(workspace.session(sys.argv[1],dict(action='send',prompt='/run area width=8 height=5 waste=3'))['history'][0]['answer'])"
            self.assertEqual(subprocess.check_output([sys.executable,"-B","-c",code,str(db)],text=True).strip(),"area = 37")
