import unittest
from pathlib import Path
from synthesis import automatic, load, records, order, enrich, value

class Composition(unittest.TestCase):
    def setUp(self):
        self.db=load(Path("demo_library"))
        self.rows=list(records("composition.csv",True))
    def test_labels(self):
        mapping={name:f"item{99-i}" for i,name in enumerate(self.db)}
        def rename(t):
            return mapping.get(t,t) if isinstance(t,str) else [t[0],rename(t[1]),rename(t[2])]
        db={mapping[k]:rename(v) for k,v in self.db.items()}
        db["result"]=automatic(self.rows,db)
        self.assertEqual(set(order("result",db)),{mapping["f02"],mapping["f03"],mapping["f07"],"result"})
        row=dict(units=35,price=300,refund=19,cost=180,boxes=3,rate=50,fee=9)
        self.assertEqual(enrich(row,order("result",db),db)["result"],4022)
    def test_missing(self):
        for k in ["f02","f09","f01"]:
            del self.db[k]
        with self.assertRaisesRegex(ValueError,"No exact match"):
            automatic(self.rows,self.db)
    def test_duplicate(self):
        self.db["same"]=self.db["f03"]
        self.assertIsNotNone(automatic(self.rows,self.db))
    def test_cycle(self):
        with self.assertRaisesRegex(ValueError,"Circular"):
            automatic(self.rows,{"loop":"loop"})
    def test_ambiguous(self):
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            automatic([dict(a=i,b=i,target=i) for i in range(3)],self.db)
