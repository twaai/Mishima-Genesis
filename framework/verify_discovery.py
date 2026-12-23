import csv,random,subprocess,sys,shutil,tempfile
from pathlib import Path

def run(*args,fail=None):
    proc=subprocess.run([sys.executable,"-B","mishima.py",*args,"--library",lib],capture_output=True,text=True)
    print((proc.stdout+proc.stderr).strip())
    if fail is None:
        proc.check_returncode()
    elif not proc.returncode or fail not in proc.stderr:
        raise RuntimeError("Unexpected result")

def data(task,n,low,path,labels=False):
    expected=[]
    with path.open("w",newline="") as f:
        w=csv.writer(f)
        fields=("units price refund cost boxes rate fee" if task==1 else "loads insurance boxes rate fee").split()
        w.writerow(fields+((["intermediate","target"] if task==1 else ["target"]) if labels else []))
        for _ in range(n):
            b=rng.randint(low,low+20)
            s=rng.randint(5,970)
            fee=rng.randint(0,900)
            shipping=b*s+fee
            if task==1:
                units,price,refund,cost=rng.randint(1,300),rng.randint(99,5000),rng.randint(0,9000),rng.randint(50,4000)
                inputs=[units,price,refund,cost,b,s,fee]
                answer=units*(price-cost)-refund-b*s-fee
            else:
                loads,insurance=rng.randint(1,40),rng.randint(0,7000)
                inputs=[loads,insurance,b,s,fee]
                answer=loads*b*s+loads*fee+insurance
            expected.append((shipping,answer))
            w.writerow(inputs+(([shipping,answer] if task==1 else [answer]) if labels else []))
    return expected

def validate(task,name):
    src=tmp/(name+".csv")
    out=tmp/(name+"out.csv")
    expected=data(task,100000,100,src)
    run("apply",name,src,"--out",out)
    with out.open() as f:
        for row,pair in zip(csv.DictReader(f),expected,strict=True):
            if (int(row["derived0"]),int(row[name]))!=pair:
                raise RuntimeError("Mismatch")
    print(name,": 100000/100000 helper and output pairs matched")

if __name__=="__main__":
    rng=random.Random(701)
    with tempfile.TemporaryDirectory() as folder:
        tmp=Path(folder)
        lib=tmp/"rules"
        shutil.copytree("partial_library",lib)
        check=tmp/"check.csv"
        bad=tmp/"bad.csv"
        task=tmp/"quote_examples.csv"
        data(2,14,1,task,True)
        base=("learn","result","composition.csv")
        run(*base,"--auto",fail="No exact match")
        run("learn","quote",task,"--auto",fail="No exact match")
        run(*base,"--discover")
        data(1,50,40,check,True)
        lines=check.read_text().splitlines()
        fields=lines[1].split(",")
        fields[-2]=str(int(fields[-2])+1)
        lines[1]=",".join(fields)
        bad.write_text("\n".join(lines))
        run(*base,"--discover","--check",bad,"--save",fail="Independent check failed")
        if len(list(lib.glob("*.json")))!=7: raise RuntimeError("Unexpected write")
        run(*base,"--discover","--check",check,"--save")
        validate(1,"result")
        run("learn","quote",task,"--auto","--save")
        validate(2,"quote")
