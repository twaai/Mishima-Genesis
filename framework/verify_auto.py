import csv, json, random, subprocess, sys, tempfile
from pathlib import Path

columns="units price refund cost boxes rate fee".split()
def sample(rng,low,high):
    return [rng.randint(low,high),rng.randint(100,5000),rng.randint(0,5000),rng.randint(1,4000),rng.randint(1,15),rng.randint(10,900),rng.randint(0,300)]
def expected(row):
    u,p,r,c,b,s,f=row
    return u*(p-c)-r-b*s-f

def run(*args,fail=None):
    p=subprocess.run([sys.executable,"-B","mishima.py",*args,"--library",lib],capture_output=True,text=True)
    if fail:
        if p.returncode==0 or fail not in p.stderr:
            raise RuntimeError(p.stdout+p.stderr)
    elif p.returncode:
        raise RuntimeError(p.stdout+p.stderr)
    print((p.stdout+p.stderr).strip())

def verify(folder):
    global lib
    lib=folder/"rules"
    rng=random.Random(960)
    training=folder/"examples.csv"
    with training.open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(columns+["target"])
        for i in range(12):
            row=sample(rng,1,9)
            w.writerow(row+[expected(row)])
    run("learn","result",training,fail="No exact match")
    run("learn","f07","sales.csv","--auto","--save")
    run("learn","f02","profit.csv","--auto","--save")
    tasks=[
        ("f04","units price",lambda u,p:u*p),
        ("f01","price cost",lambda p,c:p-c),
        ("f09","units cost",lambda u,c:u*c),
        ("f05","boxes rate",lambda b,s:b*s),
        ("f08","rate fee",lambda s,f:s+f),
        ("f06","hours wage",lambda h,w:h*w),
        ("f03","boxes rate fee",lambda b,s,f:b*s+f)]
    for name,fields,fn in tasks:
        data=folder/(name+".csv")
        with data.open("w",newline="") as f:
            w=csv.writer(f)
            w.writerow(fields.split()+["target"])
            for _ in range(10):
                row=[rng.randint(1,400) for k in fields.split()]
                w.writerow(row+[fn(*row)])
        run("learn",name,data,"--save")
    run("learn","result",training,"--auto","--save")
    test,out=folder/"held.csv",folder/"out.csv"
    with test.open("w",newline="") as f:
        w=csv.writer(f)
        w.writerow(columns)
        for _ in range(100000):
            w.writerow(sample(rng,10,250))
    run("apply","result",test,"--out",out)
    count=0
    with test.open() as a,out.open() as b:
        for row,actual in zip(csv.DictReader(a),csv.DictReader(b),strict=True):
            if int(actual["result"])!=expected([int(row[k]) for k in columns]):
                raise RuntimeError("Mismatch at "+str(count))
            count+=1
    if count!=100000: raise RuntimeError("Incomplete test")
    print("100000/100000 unseen synthetic rows matched. No --use supplied.")
    bad=folder/"ambiguous.csv"
    bad.write_text("x,y,target\n1,1,1\n2,2,2\n3,3,3\n")
    run("learn","ambiguous",bad,"--auto","--save",fail="Ambiguous")
    if (lib/"ambiguous.json").exists(): raise RuntimeError("Ambiguous tool saved")
    print("PASS: ambiguous tool rejected")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder))
