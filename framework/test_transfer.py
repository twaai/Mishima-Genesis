import unittest,http.client,threading,json
from dashboard import create_dashboard
from transfer import ROOT,compare,read,transfer
import synthesis as syn

class TransferTests(unittest.TestCase):
    def test_formula(self):
        for name,ignored in [("energy","temp"),("factory","shift")]:
            raw=(ROOT/(name+".csv")).read_text()
            fit=compare(raw)
            self.assertEqual(fit["unused"],[ignored])
            self.assertEqual(fit["source"],"profit")
    def test_wrong_fit(self):
        with self.assertRaisesRegex(ValueError,"No exact transfer"):
            compare((ROOT/"energy.csv").read_text().replace("13368","13369"))
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            read("a,b,target\n1,2,3\n"*4)
    def test_no_unique_answer(self):
        rows=read((ROOT/"energy.csv").read_text())
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            transfer([dict(x,extra=x["hours"]) for x in rows],syn.load(ROOT/"library"))
    def test_http(self):
        with create_dashboard(":memory:") as server:
            server.RequestHandlerClass.log_message=lambda *args:None
            threading.Thread(target=server.serve_forever,args=(.02,),daemon=True).start()
            try:
                for origin,status in [("https://example.invalid",403),("http://"+server.host,200)]:
                    c=http.client.HTTPConnection(server.host,timeout=5)
                    c.request("POST","/transfer",json.dumps({"csv":(ROOT/"energy.csv").read_text()}),{"Origin":origin,"Content-Type":"application/json"})
                    res=c.getresponse()
                    self.assertEqual(res.status,status)
                    if status==200:self.assertEqual(json.loads(res.read())["examples"],6)
                    c.close()
            finally:server.shutdown()
