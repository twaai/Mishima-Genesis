import random,csv,itertools,sys,tempfile,subprocess,json
from pathlib import Path
import synthesis as syn
from transfer import transfer,read,rebind
ROOT=Path(__file__).resolve().parent

def source():
    net=syn.search(list(syn.records(ROOT/"sales.csv",True)))
    db={"net":net}
    db["profit"]=syn.automatic(list(syn.records(ROOT/"profit.csv",True)),db)
    if syn.load(ROOT/"library")!=json.loads(json.dumps(db)):raise AssertionError("Source mismatch")
    return db

def rows(kind,seed,count,training):
    rng=random.Random(seed)
    keys={"energy":"hours generated draw startup sites temp","factory":"batches output rejects scrap reserve shift"}[kind].split()
    for _ in range(count):
        a=rng.randint(2,15) if training else rng.randint(20,120)
        b=rng.randint(200,900)
        c=rng.randint(1,180)
        d=rng.randint(0,190)
        e=rng.randint(2,25)
        f=rng.randint(1,50)
        target=(a*b*e-a*c*e-d*e) if kind=="energy" else a*b-a*c-(d+e)
        yield dict(zip(keys+[ "target"],[a,b,c,d,e,f,target]))

def nofit(fn):
    try: fn()
    except ValueError as e:
        if not any(k in str(e) for k in ["No matching","No exact","Ambiguous"]):raise
        return
    raise AssertionError("Unexpected fit")

def run():
    db=source()
    for i,kind in enumerate(["energy","factory"]):
        train=list(rows(kind,600+i,6,True))
        if "--fixtures" in sys.argv:
            with (ROOT/(kind+".csv")).open("x",newline="") as f:
                w=csv.DictWriter(f,fieldnames=train[0].keys());w.writeheader();w.writerows(train)
        actual=read((ROOT/(kind+".csv")).read_text())
        if actual!=train:raise AssertionError("Unexpected fixture")
        nofit(lambda:syn.discover(train,db))
        nofit(lambda:transfer(train,{"net":db["net"]}))
        result=transfer(train,db)
        print(kind,":",result["formula"],"| ignored:",result["unused"],"| tested:",result["tested"])
        print("Previous solver and net-only control both failed to fit.")
        bad=[dict(r,target=r["target"]+int(k==0)) for k,r in enumerate(train)]
        nofit(lambda:transfer(bad,db))
        for trial in range(20):
            names=list("abcdef")
            random.Random(trial).shuffle(names)
            mapping=dict(zip(list(train[0])[:-1],names))
            def mask(r):return {mapping.get(k,k):v for k,v in r.items()}
            alias=transfer([mask(r) for r in rows(kind,1000+trial,6,True)],db)
            for x in rows(kind,2000+trial,50,False):
                if syn.value(alias["tree"],mask(x))!=x["target"]:raise AssertionError("Name sensitivity")
        print("20/20 renamed training sets, 1000 probe predictions matched. Inconsistent data rejected.")
        misses=0
        for r in rows(kind,444+i,50000,False):
            if syn.value(result["tree"],r)!=r["target"]: misses+=1
        print("Unseen rows: 50000 | mismatches:",misses)
        if misses: raise AssertionError("transfer failed")
    # A duplicated quantity has two equally plausible meanings.
    dup=[dict(r,copy=r["batches"]) for r in train]
    nofit(lambda:transfer(dup,db))
    unrelated=[dict(x=k,y=k+1,z=2*k,target=k*k*k+11) for k in range(1,8)]
    nofit(lambda:transfer(unrelated,db))
    print("PASS: ambiguous inputs and unrelated task rejected")

if __name__=="__main__":run()
