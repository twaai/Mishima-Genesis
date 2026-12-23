"""Feedback-driven selection of a queue classifier; no executable code is learned."""
from pathlib import Path
from collections import Counter,defaultdict
import argparse,json,re
from text_rules import rows,infer,norm

def features(text):
    words=re.findall(r"[^\W\d_]+",norm(text).casefold())
    return set(words)|{a+" "+b for a,b in zip(words,words[1:])}

def baseline():
    return dict(method="original",cues=infer(list(rows(Path(__file__).with_name("support.jsonl"))))["queue"]["keywords"])

def dataset(path,seen):
    samples=list(rows(path))
    for x in samples:
        key=norm(x["text"]).casefold()
        if not key or key in seen:
            raise ValueError("Empty or overlapping examples")
        seen.add(key)
        if x["label"] not in {"Accounts","Billing","Delivery"}:
            raise ValueError("Invalid queue")
    if not samples: raise ValueError("Empty dataset")
    return samples

def learn(data):
    counts=defaultdict(Counter)
    for x in data:
        for cue in features(x["text"]):
            counts[cue][x["label"]]+=1
    cues=baseline()["cues"].copy()
    for cue,labels in sorted(counts.items()):
        if len(labels)==1 and sum(labels.values())>=3:
            if any(cue in phrase.split() and " " in phrase and freq==labels
                   for phrase,freq in counts.items()):
                continue
            cues.setdefault(cue,next(iter(labels)))
    return cues

def predict(model,text):
    clauses=[text.casefold()]
    if model["method"]=="context":
        clauses=re.split(r"[.;,!?]|\b(?:but|however)\b",clauses[0])
        # A negated resolution is still an open issue.
        clauses=[x for x in clauses if re.search(
            r"\b(?:not|never|no longer|\w+n['\u2019]t)\s+(?:yet\s+)?(?:arrived?|worked?|works|work|resolved|fine|correct|went through|go through)\b",x)
            or not re.search(
            r"\b(?:works?(?: fine)?|worked|went through|arrived|resolved|is fine|is correct|no problem with|not (?:an? |about ))\b",x)]
    labels={model["cues"][token] for c in clauses for token in features(c) if token in model["cues"]}
    return next(iter(labels)) if len(labels)==1 else None

def score(model,data):
    counts=dict(correct=0,review=0,wrong=0)
    for item in data:
        label=predict(model,item["text"])
        counts["review" if label is None else "correct" if label==item["label"] else "wrong"]+=1
    return counts

def select(training,validation):
    cues=learn(training)
    choices=[baseline(),dict(method="learned",cues=cues),dict(method="context",cues=cues)]
    scores=[score(m,validation) for m in choices]
    best=0
    for i in (1,2):
        if scores[i]["wrong"]<=scores[0]["wrong"] and scores[i]["correct"]>scores[0]["correct"]:
            if scores[i]["correct"]-2*scores[i]["wrong"]>scores[best]["correct"]-2*scores[best]["wrong"]:
                best=i
    return choices[best],{m["method"]:s for m,s in zip(choices,scores)}

def main(argv):
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["improve","evaluate","classify"])
    p.add_argument("source")
    p.add_argument("--validation",type=Path)
    p.add_argument("--model",type=Path,required=True)
    a=p.parse_args(argv)
    if a.action=="improve":
        if not a.validation: p.error("Need --validation")
        seen=set()
        train=dataset(Path(a.source),seen)
        valid=dataset(a.validation,seen)
        model,table=select(train,valid)
        print("Validation:",json.dumps(table))
        print("Selected:",model["method"])
        with a.model.open("x") as f:
            json.dump(dict(model=model,scores=table),f,indent=2)
    else:
        model=json.loads(a.model.read_text())["model"]
        if a.action=="classify":
            print(predict(model,a.source) or "Needs review")
        else:
            data=dataset(Path(a.source),set())
            for m in [baseline(),model]:
                print(m["method"],score(m,data))
