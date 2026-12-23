import http.client,json,tempfile,threading,unittest
from pathlib import Path
from dashboard import create_dashboard

class Dashboard(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.start()
    def start(self):
        self.s=create_dashboard(Path(self.temp.name)/"trial.sqlite")
        self.s.RequestHandlerClass.log_message=lambda *args:None
        threading.Thread(target=self.s.serve_forever,args=(.02,),daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
    def call(self,action="state",rev=0,domain="Support",status=200,origin=None,**more):
        c=http.client.HTTPConnection(self.s.host,timeout=15)
        c.request("POST","/cycle",json.dumps(dict(domain=domain,action=action,revision=rev,**more)),{"Origin":origin or "http://"+self.s.host,"Content-Type":"application/json"})
        r=c.getresponse()
        result=json.loads(r.read())
        c.close()
        self.assertEqual(r.status,status,result)
        return result
    def test_pages(self):
        for path,marker in [("/",b"Mishima Genesis"),("/research",b"Improvement dashboard"),("/documents",b"Ask your documents")]:
            c=http.client.HTTPConnection(self.s.host)
            c.request("GET",path)
            self.assertIn(marker,c.getresponse().read())
            c.close()
    def test_persistence_and_rollback(self):
        query="Not an invoice issue. I cannot sign in."
        state=self.call("evaluate")
        self.assertEqual(state["score"]["correct"],5)
        self.assertEqual(state["proposal"]["score"]["correct"],23)
        self.assertEqual(self.call("try",text=query)["result"],"Billing")
        self.call("approve",1)
        self.s.shutdown()
        self.start()
        self.assertEqual(self.call("try",text=query)["result"],"Accounts")
        self.assertEqual(self.call("rollback",2)["history"][0]["event"],"Rolled back")
        self.assertEqual(self.call("try",text=query)["result"],"Billing")
    def test_stale(self):
        self.call("evaluate")
        self.call("approve",1)
        self.call("approve",1,status=400)
    def test_no_gain(self):
        self.call("evaluate")
        self.call("approve",1)
        self.assertFalse(self.call("evaluate",2)["proposal"]["eligible"])
        self.call("approve",3,status=400)
    def test_regression(self):
        self.call("evaluate")
        self.call("approve",1)
        for n,word in enumerate(["today","now","quickly"]):
            self.call("feedback",2+n,text="password "+word,label="Billing")
        state=self.call("evaluate",5)
        self.assertEqual(state["proposal"]["reason"],"Regression")
        self.call("approve",6,status=400)
        self.assertEqual(self.call()["score"]["correct"],23)
    def test_data_separation(self):
        self.call("feedback",text="Please email another invoice",label="Billing",status=400)
        self.call("evaluate")
        self.call("feedback",1,text="My broken app",label="Accounts")
        self.call("approve",2,status=400)
    def test_other_domains(self):
        for d,n in [("Inventory",10),("Calculations",50)]:
            self.call("evaluate",0,d)
            self.assertEqual(self.call("approve",1,d)["score"]["correct"],n)
        self.assertEqual(self.call("try",0,"Inventory",text="Bin: West | Product: PEN")["result"]["item"],"pen")
        self.assertEqual(self.call("try",0,"Calculations",text='{"units":10,"price":2500,"refund":1500,"cost":1600,"boxes":2,"rate":200,"fee":50}')["result"]["result"],7050)
        self.assertEqual(self.call()["revision"],0)
    def test_origin(self):
        self.call("evaluate",origin="https://example.invalid",status=403)
