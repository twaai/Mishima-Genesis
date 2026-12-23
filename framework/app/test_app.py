import unittest, tempfile, threading, json, http.client
from pathlib import Path
from unittest.mock import patch
from app import create
from settings import WORKSPACES

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"test.db"
        self.start()
    def start(self):
        self.s=create(self.db)
        threading.Thread(target=self.s.serve_forever,args=(0.02,),daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
    def call(self,action="state",code=200,origin=None,**values):
        c=http.client.HTTPConnection(self.s.host,timeout=3)
        c.request("POST","/api",json.dumps(dict(action=action,**values)),{"Origin":origin or "http://"+self.s.host,"Content-Type":"application/json"})
        r=c.getresponse()
        self.assertEqual(r.status,code)
        data=json.loads(r.read())
        c.close()
        return data
    def seed(self):
        self.call("save",title="Guide",body="Returns within 30 days.\nShipping takes 3 days.")
    def test_http(self):
        c=http.client.HTTPConnection(self.s.host)
        c.request("GET","/")
        self.assertIn(b"Ask your documents",c.getresponse().read())
        c.close()
    def test_persistent(self):
        self.seed()
        data=self.call("ask",q="returns?",mode="Evidence")
        self.assertEqual(data["history"][0][1],"Returns within 30 days.\n[Guide]")
        self.s.shutdown()
        self.start()
        self.assertEqual(data,self.call())
    @unittest.skipUnless(len(WORKSPACES)>1,"needs two spaces")
    def test_isolation(self):
        self.seed()
        self.call("ask",q="returns",mode="Evidence")
        other=self.call(space=WORKSPACES[1])
        self.assertEqual([other["docs"],other["history"]],[[],[]])
    def test_plugin(self):
        self.seed()
        self.assertIn("[ ] Shipping",self.call("ask",q="shipping",mode="Checklist")["history"][0][1])
    def test_unknown(self):
        self.assertIn("No matching",self.call("ask",q="hello",mode="Evidence")["history"][0][1])
    def test_model(self):
        self.seed()
        with patch("engine.ask",return_value="30 days") as model:
            self.call("ask",q="returns",mode="Model")
            self.assertNotIn("Shipping",model.call_args.args[0])
    def test_origin(self):
        self.call(origin="http://example.invalid",code=403)
    def test_remove(self):
        self.seed()
        self.assertEqual(self.call("remove",title="Guide")["docs"],[])
