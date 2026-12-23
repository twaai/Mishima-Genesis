"""Small, inspectable text transformations learned from labeled examples."""
import argparse, json, re, unicodedata
from pathlib import Path

PATTERNS={
    "email":re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w-])"),
    "reference":re.compile(r"\b[A-Za-z]{2,8}-[0-9]{3,10}\b"),
    "date":re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
}
CLEAN={"keep":str,"lower":str.lower,"upper":str.upper,"title":str.title}
PAIR=re.compile(r"^\s*([\w -]{1,40}?)\s*[:=]\s*(.+?)\s*$")

def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s).split())

def parse(text):
    if not isinstance(text,str) or not 0<len(text)<=12000:
        raise ValueError("Expected 1-12000 characters")
    fields={}
    for piece in re.split(r"[;|\r\n]",text):
        m=PAIR.fullmatch(norm(piece))
        if m:
            fields.setdefault("field:"+m[1].casefold(),[]).append(m[2])
    clean=norm(text)
    for name,pattern in PATTERNS.items():
        hits=pattern.findall(clean)
        if hits:
            fields["pattern:"+name]=hits
    return fields,set(re.findall(r"[^\W\d_]+",clean.casefold()))

def infer(items):
    if not 4<=len(items)<=100:
        raise ValueError("Supply 4-100 examples")
    names=items[0]["target"]
    if not isinstance(names,dict) or not names:
        raise ValueError("Expected nonempty target object")
    data=[]
    for x in items:
        if not isinstance(x["target"],dict) or x["target"].keys()!=names.keys() or not all(isinstance(v,str) and v.strip() for v in x["target"].values()):
            raise ValueError("All examples need the same nonempty string fields")
        data.append(parse(x["text"]))
    sources=set.intersection(*(set(fields) for fields,_ in data))
    plan={}
    for name in names:
        wanted=[x["target"][name] for x in items]
        if len(set(wanted))<2:
            raise ValueError("Vary the examples for "+name)
        candidates=[]
        for src in sorted(sources):
            values=[fields[src] for fields,_ in data]
            if any(len(v)!=1 for v in values):
                continue
            for op,fn in CLEAN.items():
                if all(fn(v[0])==w for v,w in zip(values,wanted)):
                    candidates.append(dict(source=src,clean=op))
        if len(candidates)>1:
            raise ValueError("Ambiguous extraction for "+name+"; vary case or sources")
        if candidates:
            plan[name]=candidates[0]
            continue
        mapping={}
        for label in sorted(set(wanted)):
            group=[tokens for (_,tokens),w in zip(data,wanted) if w==label]
            others=set().union(*(tokens for (_,tokens),w in zip(data,wanted) if w!=label))
            unique=set.intersection(*group)-others
            if len(group)<2 or len(unique)!=1:
                raise ValueError("No unique classification cue for "+name)
            mapping[unique.pop()]=label
        plan[name]={"keywords":mapping}
    return plan

def apply(plan,text,model=None):
    fields,tokens=parse(text)
    result={}
    issues={}
    for name,rule in plan.items():
        if model is not None and name=="queue" and "keywords" in rule:
            from improvement import predict
            label=predict(model,text)
            values=[label] if label else []
        elif "keywords" in rule:
            values=[v for k,v in rule["keywords"].items() if k in tokens]
        else:
            values=[CLEAN[rule["clean"]](v) for v in fields.get(rule["source"],[])]
        if len(values)==1:
            result[name]=values[0]
        else:
            issues[name]="ambiguous" if values else "missing"
    return {"review":issues} if issues else {"record":result}

def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            row=json.loads(line)
            if not isinstance(row,dict):
                raise ValueError("Expected one JSON object per line")
            yield row

def main(argv):
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["learn-text","apply-text"])
    p.add_argument("input",type=Path)
    p.add_argument("--rules",type=Path,required=True)
    p.add_argument("--out",type=Path)
    p.add_argument("--model",type=Path)
    args=p.parse_args(argv)
    if args.action=="learn-text":
        import itertools
        plan=infer(list(itertools.islice(rows(args.input),101)))
        raw=json.dumps(plan,ensure_ascii=False,indent=2)
        with args.rules.open("x",encoding="utf8") as f:
            f.write(raw)
        print(raw)
        return
    if not args.out: p.error("Supply --out")
    plan=json.loads(args.rules.read_text(encoding="utf8"))
    model=json.loads(args.model.read_text())["model"] if args.model else None
    counts={"record":0,"review":0}
    with args.out.open("x",encoding="utf8") as stream:
        try:
            for index,row in enumerate(rows(args.input),1):
                output=apply(plan,row["text"],model)
                counts[next(iter(output))]+=1
                stream.write(json.dumps({"line":index,**output},ensure_ascii=False)+"\n")
        except Exception:
            stream.close()
            args.out.unlink()
            raise
    print(counts)
