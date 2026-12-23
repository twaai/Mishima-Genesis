from pathlib import Path
import json,random,tempfile,subprocess,sys

def save(path,rows):
    with path.open("w",encoding="utf8") as f:
        for row in rows:
            f.write(json.dumps(row,ensure_ascii=False)+"\n")

def training():
    for i,(word,team) in enumerate([("invoice","Billing"),("login","Accounts"),("parcel","Delivery")]*4):
        address=["ANN","boB","cARL","Dan"][i//3]
        ident=["ab","tK","Rs","xy"][i//3]+"-"+str(100+i)
        notes=[f"please check {word}",f"{word} issue",f"where is the {word}",f"{word} today"]
        parts=[f"case {ident}",f"write to {address}@Example.org",notes[i//3]]
        yield dict(text=" ; ".join(parts[i%3:]+parts[:i%3]),target=dict(ticket=ident.upper(),email=address.lower()+"@example.org",queue=team))

def stock():
    for i,(item,zone) in enumerate([("Blue   Tape","east Dock"),("STEEL Nut","WEST B"),("hand saw","bay C"),("Red  PAINT","rack D")]):
        yield dict(text=f"Bin = {zone} | Product: {item} ; note {i}",target=dict(location=zone.upper(),item=" ".join(item.split()).lower()))

def run(*args):
    p=subprocess.run([sys.executable,"-B","mishima.py",*args],text=True,capture_output=True)
    if p.returncode: raise RuntimeError(p.stderr)
    print(p.stdout.strip())

def examples(rng):
    for i in range(10000):
        code=f"Cs-{i+10000}"
        email=f"Person{i}+Test@Mail.Example.org"
        cue,team=rng.choice([("INVOICE","Billing"),("Login","Accounts"),("PARCEL","Delivery")])
        parts=[f"re: {code}",f"<{email}>",f"Can someone help with this {cue} please?", "Forwarded yesterday"]
        rng.shuffle(parts)
        yield rng.choice(["\n","  | "," ; "," "]).join(parts),dict(ticket=code.upper(),email=email.lower(),queue=team)
    for i in range(1000):
        t="Ref: ID-8877 ; ask Max@example.org ; "
        yield t+["invoice or login","unknown","parcel or email Ann@example.org","login for ID-777"][i%4],None

def inventory(rng):
    for i in range(2000):
        parts=[f"PRODUCT =  box   Number {i} ",f"bin: Section   a{i}", "reordered stock"]
        rng.shuffle(parts)
        yield rng.choice(["\n",";","|"]).join(parts),dict(location=f"SECTION A{i}",item=f"box number {i}")

def verify(name,source):
    rule=tmp/(name+".json")
    run("learn-text",name+".jsonl","--rules",rule)
    samples=list(source(random.Random(802)))
    inputs=tmp/"input.jsonl"
    save(inputs,({"text":s} for s,_ in samples))
    out=tmp/(name+".jsonl")
    run("apply-text",inputs,"--rules",rule,"--out",out)
    with out.open(encoding="utf8") as f:
        for i,((_,expected),line) in enumerate(zip(samples,f,strict=True),1):
            row=json.loads(line)
            if row["line"]!=i or (not row.get("review") if expected is None else row.get("record")!=expected):
                raise RuntimeError(f"Mismatch at {i}: {row}")
    print(name,len(samples),"checks passed")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        verify("support",examples)
        verify("stock",inventory)
