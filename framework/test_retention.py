import unittest,tempfile
from pathlib import Path
from dashboard import cycle,gate,imp
class SafetyChecks(unittest.TestCase):
    def test_negative_resolution(self):
        model=dict(method="context",cues={"passcode":"Accounts","freight":"Delivery"})
        for s in ["It never arrived","It has not arrived","It hasn't arrived","It hasn’t yet arrived"]:
            self.assertEqual(imp.predict(model,"Freight: "+s),"Delivery")
        self.assertEqual(imp.predict(model,"Passcode no longer works"),"Accounts")
        self.assertEqual(imp.predict(model,"Freight arrived, passcode missing"),"Accounts")
        self.assertIsNone(imp.predict(model,"My passcode works"))
    def test_reserved_is_never_trained(self):
        with tempfile.TemporaryDirectory() as root:
            db=Path(root)/"sandbox.db"
            for i in range(3):
                cycle(db,dict(action="reserve",text=f"badge expired {i}",label="Accounts",revision=i))
            self.assertRaises(ValueError,cycle,db,dict(action="feedback",text="BADGE expired 0",label="Accounts",revision=3))
            s=cycle(db,dict(action="evaluate",revision=3))
            self.assertNotIn("badge",s["proposal"]["model"]["cues"])
    def test_hidden_regression(self):
        old=dict(method="learned",cues={"alpha":"Billing"})
        new=dict(method="learned",cues={"beta":"Accounts"})
        checks=[dict(text=x,label=y) for x,y in [("alpha","Billing"),("beta","Accounts"),("beta again","Accounts"),("beta now","Accounts")]]
        self.assertEqual(gate("Support",old,new,checks),"Regression")
