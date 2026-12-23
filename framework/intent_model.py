"""Stdlib-only small multinomial Naive Bayes classifier for local intent routing experiments."""
import json,math,re
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"intent_data"
SPLITS=("train","dev","test")

def load_split(split):
    if split not in SPLITS:
        raise ValueError("Unknown split: "+str(split))
    path=DATA/(split+".jsonl")
    rows=[]
    for line_no,line in enumerate(path.read_text(encoding="utf8").splitlines(),1):
        if not line.strip():
            continue
        try:
            item=json.loads(line)
        except ValueError as exc:
            raise ValueError(f"Malformed {split} row {line_no}") from exc
        if not isinstance(item,dict) or not all(isinstance(item.get(k),str) and item[k] for k in ("template","intent","text")):
            raise ValueError(f"Malformed {split} row {line_no}")
        row={k:item[k] for k in ("template","intent","text")}
        if "selected" in item:
            if not isinstance(item["selected"],bool):
                raise ValueError(f"Malformed {split} row {line_no}")
            row["selected"]=item["selected"]
        rows.append(row)
    if not rows:
        raise ValueError(f"Empty split: {split}")
    return rows

def tokens(text):
    return ["<num>" if t.isdigit() else t for t in re.findall(r"[a-z0-9]+",text.lower())]

def features(text):
    words=tokens(text)
    return words+[a+"_"+b for a,b in zip(words,words[1:])]

class NaiveBayes:
    """Multinomial NB with add-alpha smoothing; digits collapse to one numeric token."""
    def __init__(self,alpha=0.1):
        if not isinstance(alpha,(int,float)) or isinstance(alpha,bool) or not math.isfinite(alpha) or alpha<=0:
            raise ValueError("alpha must be a positive finite number.")
        self.alpha=float(alpha)

    def fit(self,rows):
        rows=list(rows)
        if not rows:
            raise ValueError("Training rows are required.")
        labels=set()
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get("intent"),str) or not row["intent"]:
                raise ValueError("Each row needs an intent.")
            if not isinstance(row.get("text"),str):
                raise ValueError("Each row needs text.")
            labels.add(row["intent"])
        self.labels=sorted(labels)
        counts={c:Counter() for c in self.labels}
        totals={c:0 for c in self.labels}
        priors={c:0 for c in self.labels}
        vocab=set()
        for row in rows:
            label=row["intent"]
            priors[label]+=1
            for feature in features(row["text"]):
                counts[label][feature]+=1
                totals[label]+=1
                vocab.add(feature)
        self.vocab_size=len(vocab)
        self.feature_count=sum(totals.values())
        n=len(rows)
        self.log_prior={c:math.log(priors[c]/n) for c in self.labels}
        if not vocab:
            raise ValueError("Training text produced no features.")
        self.log_likelihood={}
        self.log_default={}
        self.feature_slots=0
        for c in self.labels:
            denominator=totals[c]+self.alpha*self.vocab_size
            self.log_default[c]=math.log(self.alpha/denominator)
            table={f:math.log((count+self.alpha)/denominator) for f,count in counts[c].items()}
            self.log_likelihood[c]=table
            self.feature_slots+=len(table)
        return self

    def scores(self,text):
        if not hasattr(self,"labels"):
            raise ValueError("Fit the model before scoring.")
        observed=features(text)
        result={}
        for label in self.labels:
            table=self.log_likelihood[label]
            unseen=self.log_default[label]
            result[label]=self.log_prior[label]+sum(table.get(f,unseen) for f in observed)
        return result

    def predict_proba(self,text):
        scores=self.scores(text)
        highest=max(scores.values())
        weights={label:math.exp(score-highest) for label,score in scores.items()}
        total=sum(weights.values())
        return {label:value/total for label,value in weights.items()}

    def predict(self,text):
        probs=self.predict_proba(text)
        label=min(probs,key=lambda c:(-probs[c],c))
        return label,probs[label]

def train(rows,alpha=0.1):
    return NaiveBayes(alpha).fit(rows)
