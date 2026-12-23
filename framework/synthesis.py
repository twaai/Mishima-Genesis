import argparse, csv, json, operator, re
from itertools import product
from pathlib import Path

OPS={"+":operator.add,"-":operator.sub,"*":operator.mul}

def check(name):
    if not isinstance(name,str) or not re.fullmatch("[a-z][a-z0-9_]{0,39}",name) or name=="target":
        raise ValueError("Use lowercase field names; target is reserved")
    return name

def show(t):
    if isinstance(t,str):
        return check(t)
    op,a,b=t
    if op not in OPS:
        raise ValueError("Unknown operation")
    return f"({show(a)} {op} {show(b)})"

def value(t,row):
    if isinstance(t,str):
        return row[t]
    op,a,b=t
    return OPS[op](value(a,row),value(b,row))

def polynomial(t):
    if isinstance(t,str):
        return {(t,):1}
    op,x,y=t
    a,b=polynomial(x),polynomial(y)
    if op=="*":
        if len(a)*len(b)>4096: raise ValueError("Expansion limit exceeded")
        result={}
        for (k,v),(j,w) in product(a.items(),b.items()):
            key=tuple(sorted(k+j))
            result[key]=result.get(key,0)+v*w
    else:
        result={k:OPS[op](a.get(k,0),b.get(k,0)) for k in a.keys()|b.keys()}
    return {k:v for k,v in result.items() if v}

def expand(t,db,budget):
    budget[0]-=1
    if budget[0]<0:
        raise ValueError("Rule chain too complex to compare")
    if isinstance(t,str):
        return expand(db[t],db,budget) if t in db else t
    return (t[0],expand(t[1],db,budget),expand(t[2],db,budget))

def eligible(rows,db):
    available=set(rows[0])-{"target"}
    if len(available)>8:
        raise ValueError("Use at most eight raw fields")
    ready=[]
    for name in sorted(db):
        for k in order(name,db):
            if k in available:
                continue
            needs=set(re.findall("[a-z][a-z0-9_]*",show(db[k])))
            if needs<=available:
                available.add(k)
                ready.append(k)
    if len(available)>24:
        raise ValueError("Use a smaller library: limit 24 eligible fields and rules")
    enriched=[enrich(dict(row),ready,db) for row in rows]
    return ready,enriched

def automatic(rows,db):
    ready,enriched=eligible(rows,db)
    expr=search(enriched,db)
    selected=order("@result",{**db,"@result":expr})[:-1]
    print(f"Eligible: {len(ready)}/{len(db)} | Selected: {', '.join(selected) or 'raw inputs only'}")
    return expr

def search(rows,db=None,priority=None):
    names=sorted(set(rows[0])-{"target"})
    if not 1<=len(names)<=(24 if db is not None else 8) or not 3<=len(rows)<=100:
        raise ValueError("Use 1-8 inputs and 3-100 examples")
    levels=[names]
    for size in range(3):
        if size:
            levels.append([(op,x,y) for i in range(size) for x,y in product(levels[i],levels[size-i-1]) for op in OPS])
        hits={}
        # Try ranked three-variable forms first. Retain the full ambiguity scan.
        if size==2 and priority:
            levels[size]=list(priority)+[t for t in levels[size] if not (isinstance(t[1],tuple) and len({t[1][1],t[1][2],t[2]})==3)]
        for expr in levels[size]:
            if all(value(expr,r)==r["target"] for r in rows):
                key=tuple(sorted(polynomial(expand(expr,db or {},[128])).items()))
                hits.setdefault(key,expr)
                if len(hits)>1: break
        if len(hits)>1:
            raise ValueError("Ambiguous examples: add varied inputs")
        if hits:
            return next(iter(hits.values()))
    raise ValueError("No exact match within two operations")

def records(path,training=False):
    with Path(path).open(encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream)
        fields=reader.fieldnames or []
        if not fields or len(fields)!=len(set(fields)) or ("target" in fields)!=training:
            raise ValueError("Invalid columns: target required only for learning")
        for k in fields:
            if k!="target": check(k)
        for row in reader:
            if None in row or any(not re.fullmatch(r"-?[0-9]{1,15}",v or "") for v in row.values()):
                raise ValueError(f"Expected integer inputs at line {reader.line_num}")
            yield {k:int(v) for k,v in row.items()}

def load(root):
    db={}
    for f in sorted(root.glob("*.json")):
        t=json.loads(f.read_text())
        show(t)
        db[check(f.stem)]=t
    return db

def order(name,db):
    done=[]
    def visit(k,stack):
        if k in stack:
            raise ValueError("Circular dependency")
        if k in done: return
        for field in re.findall("[a-z][a-z0-9_]*",show(db[k])):
            if field in db: visit(field,stack+[k])
        done.append(k)
    visit(name,[])
    return done

def enrich(row,keys,db):
    for k in keys:
        if k in row:
            raise ValueError("Input shadows saved tool: "+k)
        row[k]=value(db[k],row)
        if row[k].bit_length()>512:
            raise ValueError("Result too large")
    return row

def discover(rows,db):
    """Look for target = anchor +/- helper, or helper - anchor."""
    ready,data=eligible(rows,db)
    try:
        direct=search(data,db)
    except ValueError as exc:
        if "No exact match" not in str(exc):
            raise
    else:
        return None,direct
    names=sorted(set(data[0])-{"target"})
    residuals={}
    for x in names:
        for sign,reverse in [("-",False),("+",False),("-",True)]:
            key=tuple((r["target"]+r[x] if reverse else
                       r[x]-r["target"] if sign=="-" else r["target"]-r[x]) for r in data)
            residuals.setdefault(key,[]).append((sign,reverse,x))
    signatures=set()
    choices=[]
    for x,y,z in product(names,repeat=3):
        for op,inner in product(OPS,repeat=2):
            for h in ((op,x,(inner,y,z)),(op,(inner,x,y),z)):
                values=tuple(value(h,r) for r in data)
                for sign,reverse,anchor in residuals.get(values,()):
                    formula=(sign,h,anchor) if reverse else (sign,anchor,h)
                    signatures.add(tuple(sorted(polynomial(expand(formula,db,[128])).items())))
                    if len(signatures)>1:
                        raise ValueError("Ambiguous discovery: supply more examples")
                    score=(anchor not in db,show(h).count("-"),show(h),anchor)
                    choices.append((score,h,sign,reverse,anchor))
    if not choices:
        raise ValueError("No matching additive decomposition")
    _,helper,sign,reverse,anchor=min(choices,key=lambda item:item[0])
    names_taken=set(names)|set(db)
    for t in db.values():
        names_taken.update(re.findall("[a-z][a-z0-9_]*",show(t)))
    label=next(f"derived{i}" for i in range(len(names_taken)+1) if f"derived{i}" not in names_taken)
    final=(sign,label,anchor) if reverse else (sign,anchor,label)
    return (label,helper),final

def verify_pair(db,name,expr,helper,examples,path):
    label,h=helper
    both={**db,label:h,name:expr}
    keys=order(name,both)
    seen={tuple(sorted((k,v) for k,v in r.items() if k!="target")) for r in examples}
    count=0
    for r in records(path,True):
        expected=r.pop("intermediate")
        target=r.pop("target")
        key=tuple(sorted(r.items()))
        if set(r)!=set(examples[0])-{"target"} or key in seen:
            raise ValueError("Check rows must be distinct, unseen and have matching fields")
        seen.add(key)
        result=enrich(r,keys,both)
        if result[label]!=expected or result[name]!=target:
            raise ValueError("Independent check failed; nothing saved")
        count+=1
    if count<3:
        raise ValueError("Need at least three independent check rows")
    print("Verified helper and final formula on",count,"unseen rows")

def main(argv):
    p=argparse.ArgumentParser(prog="mishima")
    p.add_argument("action",choices=["learn","apply","tools"])
    p.add_argument("name",nargs="?")
    p.add_argument("csv",nargs="?",type=Path)
    p.add_argument("--library",type=Path,default=Path("library"))
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--use")
    mode.add_argument("--auto",action="store_true",help="Search compatible saved formulas")
    mode.add_argument("--discover",action="store_true")
    p.add_argument("--check",type=Path)
    p.add_argument("--save",action="store_true")
    p.add_argument("--out",type=Path)
    a=p.parse_args(argv)
    db=load(a.library)
    if a.action=="tools":
        for k,t in db.items(): print(k,"=",show(t))
        return
    name=check(a.name)
    if not a.csv: p.error("Supply a CSV")
    if a.action=="learn":
        if name in db or any(name in re.findall("[a-z][a-z0-9_]*",show(t)) for t in db.values()):
            raise ValueError("Name already used")
        keys=order(a.use,db) if a.use else []
        rows=[]
        for r in records(a.csv,True):
            if len(rows)>=100 or name in r or set(r)&db.keys():
                raise ValueError("Too many examples or conflicting input names")
            rows.append(enrich(r,keys,db))
        if not rows: raise ValueError("Empty examples")
        helper=None
        if a.discover:
            helper,expr=discover(rows,db)
            if helper:
                label,h=helper
                if label==name: raise ValueError("Choose a different output name")
                print(label,"=",show(h))
                if a.check:
                    verify_pair(db,name,expr,helper,rows,a.check)
                elif a.save:
                    raise ValueError("New helpers require --check before saving")
            elif a.check:
                raise ValueError("Direct match: no new helper to check")
        else:
            expr=automatic(rows,db) if a.auto else search(rows)
        print(name,"=",show(expr),f"({len(rows)} examples)")
        if a.save:
            a.library.mkdir(exist_ok=True)
            if helper:
                path=a.library/(label+".json")
                with path.open("x") as f: json.dump(h,f)
            try:
                with (a.library/(name+".json")).open("x") as f: json.dump(expr,f)
            except OSError:
                if helper: path.unlink()
                raise
        return
    if not a.out: p.error("Provide --out NEW.csv")
    keys=order(name,db)
    count=0
    with a.out.open("x",newline="") as stream:
        try:
            for r in records(a.csv):
                enriched=enrich(r,keys,db)
                if not count:
                    writer=csv.DictWriter(stream,fieldnames=list(enriched))
                    writer.writeheader()
                writer.writerow(enriched)
                count+=1
            if not count: raise ValueError("Empty input")
        except Exception:
            stream.close()
            a.out.unlink()
            raise
    print(" -> ".join(keys),":",count,"rows")
