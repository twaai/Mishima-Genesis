"""Bounded structural transfer. All operations act on integers, never on code."""
import csv,io,itertools,json,re
from pathlib import Path
import synthesis as syn

ROOT=Path(__file__).resolve().parent

def read(raw):
    reader=csv.DictReader(io.StringIO(raw.strip()))
    fields=reader.fieldnames or []
    if not 3<=len(fields)<=9 or len(set(fields))!=len(fields) or 'target' not in fields:
        raise ValueError("Include 2-8 unique inputs and a target column.")
    for col in fields:
        if col!="target": syn.check(col)
    rows=[]
    for r in reader:
        if None in r or any(not re.fullmatch(r"-?[0-9]{1,15}",(v or "").strip()) for v in r.values()):
            raise ValueError("Use integer values and a consistent number of columns.")
        rows.append({k:int(v) for k,v in r.items()})
    if not 4<=len(rows)<=100 or len({tuple(v for k,v in r.items() if k!="target") for r in rows})!=len(rows):
        raise ValueError("Use 4-100 distinct input rows.")
    return rows

def rebind(t,mapping):
    if isinstance(t,str):return mapping[t]
    return (t[0],rebind(t[1],mapping),rebind(t[2],mapping))

def transfer(rows,db):
    fields=sorted(set(rows[0])-{"target"})
    tested=0
    # Prefer direct transfer. Only try one extra operation when direct reuse fails.
    for extra in (False,True):
        hits={}
        for name in sorted(db):
            tree=syn.expand(db[name],db,[64])
            keys=sorted(set(re.findall("[a-z][a-z0-9_]*",syn.show(tree))))
            for dest in itertools.permutations(fields,len(keys)):
                mapping=dict(zip(keys,dest))
                expr=rebind(tree,mapping)
                options=[expr] if not extra else []
                if extra:
                    for col in fields:
                        if col not in dest:
                            options.extend([("+",expr,col),("-",expr,col),("-",col,expr),("*",expr,col)])
                for option in options:
                    tested+=1
                    if tested>100000:raise ValueError("Search limit reached; remove unused columns.")
                    if not all(syn.value(option,r)==r["target"] for r in rows):continue
                    signature=tuple(sorted(syn.polynomial(option).items()))
                    hits.setdefault(signature,dict(source=name,mapping=mapping,tree=option,formula=syn.show(option),
                        extra=extra,unused=[k for k in fields if k not in re.findall("[a-z][a-z0-9_]*",syn.show(option))]))
                    if len(hits)>1:raise ValueError("Ambiguous: different formulas fit. Vary the input columns.")
        if hits:
            return dict(next(iter(hits.values())),tested=tested,examples=len(rows))
    raise ValueError("No exact transfer. None of the available formulas fit.")

def compare(raw):
    rows=read(raw)
    db=syn.load(ROOT/"library")
    try:
        syn.discover(rows,db)
        previous="Found a fit"
    except ValueError as exc:
        previous=str(exc)
    return dict(transfer(rows,db),previous=previous)

if __name__=="__main__":
    import sys
    print(json.dumps(compare(Path(sys.argv[1]).read_text(encoding="utf-8-sig")),indent=2))
