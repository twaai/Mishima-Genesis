"""Ordinary supervised ranking; no edits to the model architecture or scoring rule."""
import hashlib,itertools,math,json,random
from functools import lru_cache
import synthesis as syn

def update(weights,correct,expected):
    return [0.998*w+0.85*(v-e) for w,v,e in zip(weights,correct,expected)]

def signature(t):
    return tuple(sorted(syn.polynomial(t).items()))

@lru_cache(maxsize=12)
def catalog(names):
    forms={}
    for a,b,c in itertools.permutations(names,3):
        for x,y in itertools.product(syn.OPS,repeat=2):
            tree=(x,(y,a,b),c)
            forms.setdefault(signature(tree),tree)
    return forms

def features(rows,names,forms):
    def center(v):
        avg=sum(v)/len(v)
        return [x-avg for x in v]
    y=center([r["target"] for r in rows])
    corr={}
    for k in names:
        v=center([r[k] for r in rows])
        corr[k]=sum(a*b for a,b in zip(v,y))/max(1e-9,math.sqrt(sum(a*a for a in v)*sum(b*b for b in y)))
    large=max(abs(r["target"]) for r in rows)>55
    neg=min(r["target"] for r in rows)<0
    for op,(inner,a,b),c in forms:
        x,z,k=corr[a],corr[b],corr[c]
        yield [round(100*v)/100 for v in ((abs(x)+abs(z)+abs(k))/3,min(abs(x),abs(z),abs(k)),
              (x+z+k)/3,(x+z-k)/3,large==("*" in (op,inner)),neg==("-" in (op,inner)),(abs(x)+abs(z))/2,abs(k))]

def rank(rows,weights):
    names=tuple(sorted(set(rows[0])-{"target"}))
    if not 3<=len(names)<=8:return None
    forms=catalog(names)
    feats=list(features(rows,names,forms.values()))
    scores=[sum(a*b for a,b in zip(v,weights)) for v in feats]
    fingerprint=hashlib.sha256(json.dumps(sorted(tuple(r[n] for n in names+("target",)) for r in rows)).encode()).hexdigest()
    rng=random.Random(fingerprint)
    order=sorted(range(len(scores)),key=lambda i:(scores[i],rng.random()),reverse=True)
    return fingerprint,forms,feats,scores,order

def learn(c,rows):
    c.execute("CREATE TABLE IF NOT EXISTS experience(id TEXT PRIMARY KEY, weights TEXT, first_guess TEXT, winner TEXT, position INT, size INT)")
    c.execute("BEGIN IMMEDIATE")
    prior=c.execute("SELECT weights FROM experience ORDER BY rowid DESC LIMIT 1").fetchone()
    weights=json.loads(prior[0]) if prior else [0.]*8
    ranked=rank(rows,weights)
    if ranked is None:return syn.search(rows),None
    fingerprint,forms,feats,scores,order=ranked
    trees=list(forms.values())
    winner=syn.search(rows,priority=[trees[i] for i in order])
    key=signature(winner)
    if key not in forms:return winner,None
    index=list(forms).index(key)
    pos=order.index(index)+1
    before=max(scores)
    probs=[math.exp(v-before) for v in scores]
    total=sum(probs)
    expectation=[sum(w*x for w,x in zip(probs,col))/total for col in zip(*feats)]
    next_weights=update(weights,feats[index],expectation)
    added=c.execute("INSERT OR IGNORE INTO experience VALUES (?,?,?,?,?,?)",
        (fingerprint,json.dumps(next_weights),syn.show(trees[order[0]]),syn.show(winner),pos,len(trees))).rowcount
    count=c.execute("SELECT count(*) FROM experience").fetchone()[0]
    return winner,dict(position=pos,size=len(trees),first=syn.show(trees[order[0]]),count=count,added=bool(added))
