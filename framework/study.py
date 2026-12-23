"""Paired evaluation. See STUDY.txt. Source arithmetic features from study 01."""
import prior_experiment as e
import experience as xp
import numpy as np
import csv,json
from pathlib import Path

def batch(seed,n,shift):
    rng=np.random.default_rng(seed)
    labels=rng.choice(e.POOLS[int(shift)],n)
    X=rng.integers(-20 if shift else 1,21,(n,5,6))
    Y=np.array([[e.value(e.forms[t],dict(zip(e.names,map(int,row)))) for row in rows] for t,rows in zip(labels,X)])
    cx=X-X.mean(1,keepdims=True)
    cy=Y-Y.mean(1,keepdims=True)
    corr=(cx*cy[:,:,None]).sum(1)/np.maximum(1e-9,np.sqrt((cx**2).sum(1)*(cy**2).sum(1)[:,None]))
    co=corr[:,e.cols]
    large=(np.abs(Y).max(1)>55)[:,None]
    negative=(Y.min(1)<0)[:,None]
    feat=np.stack([np.abs(co).mean(2),np.abs(co).min(2),co.mean(2),(co[:,:,0]+co[:,:,1]-co[:,:,2])/3,
        large==e.mult,negative==e.sub,np.abs(co[:,:,:2]).mean(2),np.abs(co[:,:,2])],axis=-1)
    feat=np.rint(feat*100)/100
    rows=[dict(zip(e.names,map(int,v)),target=int(y)) for v,y in zip(X[0],Y[0])]
    assert np.allclose(feat[0],list(xp.features(rows,e.names,e.forms)))
    return feat,labels,rng.random((n,len(e.forms)))

def fit(batch,weights,errors):
    feat,labels,_=batch
    for f,t in zip(feat,labels):
        if errors:
            logits=f@weights
            p=np.exp(logits-logits.max())
            mean=p@f/p.sum()
        else:mean=np.zeros(8)
        weights=np.asarray(xp.update(weights,f[t],mean))
    return weights

def rank(batch,w):
    f,t,noise=batch
    s=np.rint((f@w)*1e9)
    ix=np.arange(len(t))
    truth=s[ix,t,None]
    return 1+np.sum((s>truth)|((s==truth)&(noise>noise[ix,t,None])),axis=1)

def run():
    results=[]
    for seed in range(24):
        train=batch([1501,seed],144,False)
        later=batch([1502,seed],144,True)
        a=fit(train,np.zeros(8),True)
        b=fit(later,a.copy(),True)
        success=fit(train,np.zeros(8),False)
        for shift in (False,True):
            test=batch([1521,seed,int(shift)],288,shift)
            r=[rank(test,w) for w in [np.zeros(8),success,a,b]]
            results.append((seed,int(shift),*[int((x<=12).sum()) for x in r],*[float(x.mean()) for x in r],
                int(((r[2]<=12)&(r[3]>12)).sum()),int(((r[2]>12)&(r[3]<=12)).sum())))
    with open("paired.csv","w",newline="") as f:
        writer=csv.writer(f)
        writer.writerow("seed shifted cold success contrast later rank_cold rank_success rank_contrast rank_later lost gained".split())
        writer.writerows(results)
    for shift in (0,1):
        matrix=np.asarray([r for r in results if r[1]==shift]).T
        print("Shifted" if shift else "Familiar","| 6912 trials | each arm")
        for i,label in enumerate(["cold","positive","contrastive","after second family"]):
            print(label, int(matrix[2+i].sum()),"top-12",round(matrix[2+i].mean()/2.88,2),"% mean rank",round(matrix[6+i].mean(),2))
        for i,j in [(4,2),(4,3),(5,4)]:
            diff=(matrix[i]-matrix[j])/2.88
            print(["contrast-cold","contrast-positive","later-contrast"][[2,3,4].index(j)],round(diff.mean(),2),"pp, paired CI",np.round(e.ci(diff),2))
        print("Lost:",int(matrix[-2].sum()),"gained:",int(matrix[-1].sum()))
if __name__=="__main__":run()
