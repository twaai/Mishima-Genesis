import csv, json, random, subprocess, sys, tempfile, time
from pathlib import Path
from collections import Counter

def run(*args,success=True):
    result=subprocess.run([sys.executable,"-B",*args],capture_output=True,text=True)
    if (result.returncode==0)!=success:
        raise RuntimeError(result.stderr or result.stdout)
    return result

def table(path,rows):
    with path.open("w",newline="") as f:
        csv.writer(f).writerows(rows)

def check():
    with tempfile.TemporaryDirectory() as folder:
        d=Path(folder)
        for name in ("tickets","orders"):
            run("mishima.py","build",name+".json","--out",d/name)
        policy=json.loads(Path("tickets.json").read_text(encoding="utf-8-sig"))
        policy["rules"][1]["priority"]=20
        bad=d/"bad.json"
        bad.write_text(json.dumps(policy))
        failure=run("mishima.py","build",bad,"--out",d/"bad",success=False)
        assert "Conflicting rules" in failure.stderr and not (d/"bad").exists()
        print(failure.stderr.strip(),"(expected; no output created)")
        rng=random.Random(42)
        rows=[["id","category","impact","region"]]
        expected={}
        for i in range(10000):
            kind=rng.choice(["invoice","login","shipping","other"])
            region=rng.choice(["EU","US","APAC"])
            outage=rng.randrange(10)==0
            rows.append([i,kind.upper() if i%2 else kind,"outage" if outage else "normal",region])
            expected[str(i)]=("Incident response","1") if outage else {
                "invoice":("EU billing","2") if region=="EU" else ("Billing","3"),
                "login":("Account support","4"),"shipping":("Fulfilment","5"),
                "other":("Manual review","0")}[kind]
        table(d/"in.csv",rows)
        start=time.perf_counter()
        run(d/"tickets/run.py",d/"in.csv",d/"out.csv")
        elapsed=time.perf_counter()-start
        with (d/"out.csv").open() as stream:
            actual=list(csv.DictReader(stream))
        assert len(actual)==len(expected) and {r["id"]:(r["queue"],r["rule"]) for r in actual}==expected
        print(f"10000/10000 ticket IDs, queues and rule numbers matched in {elapsed:.3f}s including startup")
        for name,n in Counter(r["queue"] for r in actual).most_common():
            print(name,n)
        table(d/"in.csv",rows[:3]+[rows[1]])
        err=run(d/"tickets/run.py",d/"in.csv",d/"dup.csv",success=False)
        assert "duplicate row" in err.stderr and not (d/"dup.csv").exists()
        print("Duplicate ID rejected before output")
        table(d/"orders.csv",[["id","size","fragile"],["1","large","yes"],["2","large","no"],["3","small","no"]])
        run(d/"orders/run.py",d/"orders.csv",d/"results.csv")
        with (d/"results.csv").open() as stream:
            assert [r["queue"] for r in csv.DictReader(stream)]==["Hand pack","Oversize","Standard"]
        print("3/3 warehouse orders matched using same compiler and different policy")

if __name__=="__main__":
    check()
