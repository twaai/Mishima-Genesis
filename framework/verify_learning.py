import csv, random, subprocess, sys, tempfile
from pathlib import Path

def run(*args,success=True):
    result=subprocess.run([sys.executable,"-B","mishima.py",*args,"--library",library],text=True,capture_output=True)
    print((result.stdout+result.stderr).strip())
    if (result.returncode==0)!=success:
        raise RuntimeError("Unexpected exit status")
    return result.stderr

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as temp:
        base=Path(temp)
        library=base/"library"
        assert "No exact match" in run("learn","profit","profit.csv",success=False)
        run("learn","net","sales.csv","--save")
        run("learn","profit","profit.csv","--use","net","--save")
        run("tools")
        test=base/"unseen.csv"
        out=base/"result.csv"
        randomizer=random.Random(581)
        with test.open("w",newline="") as f:
            w=csv.writer(f)
            w.writerow(["units","price","refund","cost"])
            for i in range(100000):
                w.writerow([randomizer.randint(10,200),randomizer.randint(100,9999),randomizer.randint(0,25000),randomizer.randint(1,9000)])
        run("apply","profit",test,"--out",out)
        total=0
        losses=0
        with test.open() as src,out.open() as dst:
            for a,b in zip(csv.DictReader(src),csv.DictReader(dst),strict=True):
                u,p,r,c=map(int,a.values())
                expected=(p-c)*u-r
                if int(b["profit"])!=expected or int(b["net"])!=expected+c*u:
                    raise RuntimeError(f"Mismatch at {total}")
                total+=1
                losses+=expected<0
        assert total==100000
        print(f"{total} new rows; {losses} negative results; zero mismatches")
        bad=base/"ambiguous.csv"
        bad.write_text("x,y,target\n1,1,1\n2,2,2\n3,3,3\n")
        assert "Ambiguous" in run("learn","bad",bad,"--save",success=False)
        assert not (library/"bad.json").exists()
        print("Ambiguous rule not saved")
