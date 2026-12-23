"""Pre-specified matched experiment. Python 3.12 and numpy only."""
import os
for k in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
    os.environ[k]="1"
import csv, itertools, json, hashlib
from pathlib import Path
import numpy as np
from synthesis import polynomial, value, OPS

HERE=Path(__file__).resolve().parent
N=24
K=12
ZERO=np.zeros(8,dtype=int)
names="abcdef"
def signature(t):
    return tuple(sorted(polynomial(t).items()))
trees={}
for a,b,c in itertools.permutations(names,3):
    for x,y in itertools.product(OPS,repeat=2):
        t=(x,(y,a,b),c)
        trees.setdefault(signature(t),t)
forms=list(trees.values())
index={signature(t):i for i,t in enumerate(forms)}
cols=np.array([[names.index(v) for v in (a,b,c)] for x,(y,a,b),c in forms])
mult=np.array([int("*" in (x,y)) for x,(y,a,b),c in forms])
sub=np.array([int("-" in (x,y)) for x,(y,a,b),c in forms])
# x*(y +/- z) represented with the inner sum/difference on the left
def options(group):
    shapes=[("+","*"),("-","*"),("*","+"),("*","-"),("-","-"),("+","+"),("-","+"),("+","-")]
    # Among the available forms, reserve ab-c and a+b-c (incl. reordering).
    reserve={signature(("-", (op,a,b), c)) for op in "*+" for a,b,c in itertools.permutations(names,3)}
    return np.array([i for i,t in enumerate(forms) if (signature(t) in reserve)==group and (t[0],t[1][0]) in shapes])
POOLS=[options(False),options(True)]

def suite(seed,n,shift):
    rng=np.random.default_rng(seed)
    count=n*36
    targets=rng.choice(POOLS[int(shift)],count)
    X=rng.integers(-20 if shift else 1,21,(count,5,6))
    Y=np.array([[value(forms[t],dict(zip(names,map(int,row)))) for row in rows]
                for t,rows in zip(targets,X)])
    # Eight fixed, quantized heuristics. None evaluates any proposed formula.
    center=X-X.mean(1,keepdims=True)
    yc=Y-Y.mean(1,keepdims=True)
    corr=(center*yc[:,:,None]).sum(1)/np.maximum(1e-9,np.sqrt((center**2).sum(1)*(yc**2).sum(1)[:,None]))
    co=corr[:,cols]
    scale=(np.abs(Y).max(1)>55)[:,None].astype(int)
    negative=(Y.min(1)<0)[:,None].astype(int)
    feat=np.stack([np.abs(co).sum(2)/3, np.abs(co).min(2),co.mean(2),
                   (co[:,:,0]+co[:,:,1]-co[:,:,2])/3,
                   (scale==mult)*1.,(negative==sub)*1.,
                   np.abs(co[:,:,:2]).mean(2),np.abs(co[:,:,2])],axis=-1)
    feat=np.rint(feat*100).astype(np.float32)
    # Lower relative rank = worse than target. Tie breaking is independent of labels.
    noise=rng.random((count,len(forms)))
    ix=np.arange(count)
    ties=(noise>noise[ix,targets,None])
    dif=feat-feat[ix,targets,None,:]
    # Encode tie in an extra bias; integer-valued scores remain exact.
    mat=np.concatenate((dif,ties[...,None]*0.5),axis=2).astype(np.float32)
    return mat.reshape(n,36,len(forms),9),rng.random((5,n,2))

def propose(policy,uniform):
    p=np.exp(policy-np.max(policy))
    indices=np.searchsorted(np.cumsum(p/p.sum()),uniform[...,0])
    out=np.zeros(indices.shape+(8,),dtype=int)
    out.reshape(-1,8)[np.arange(indices.size),indices.ravel()]=np.where(uniform[...,1].ravel()<0.5,-1,1)
    return out

def score(matrix,weights):
    # The score only returns counts. True expressions are never exposed to the policy.
    w=np.column_stack([weights,np.ones(len(weights))]).astype(np.float32)
    above=(matrix.reshape(len(w),-1,9)@w[:,:,None]).reshape(matrix.shape[:3])>0
    return (above.sum(axis=2)<K).sum(axis=1)

def improve(policy,block):
    matrix,draws=block
    w=np.zeros((len(matrix),8),dtype=int)
    best=score(matrix[:,:12],w)
    for draw in draws:
        candidate=w+propose(policy,draw)
        perf=score(matrix[:,:12],candidate)
        good=perf>best
        w[good]=candidate[good]
        best[good]=perf[good]
    return int(score(matrix[:,12:],w).sum())

def fit(seed):
    states={a:[ZERO.copy()] for a in ("fixed","recursive")}
    for generation in range(1,7):
        block=suite([107,seed,generation],4,False)
        draws=np.random.default_rng([221,seed,generation]).random((4,2))
        for arm,history in states.items():
            parent=history[-1]
            controller=parent if arm=="recursive" else ZERO
            incumbent=parent.copy()
            best=improve(incumbent,block)
            for draw in draws:
                trial=incumbent+propose(controller,draw)
                score2=improve(trial,block)
                if score2>best: incumbent,best=trial,score2
            history.append(incumbent)
    return states

def ci(diff):
    rng=np.random.default_rng(8913)
    boot=rng.choice(diff,size=(20000,len(diff))).mean(1)
    return np.quantile(boot,[.025,.975])

def run():
    print("Candidates:",len(forms),"pools:",list(map(len,POOLS)),flush=True)
    assert len(POOLS[0]) and len(POOLS[1]) and not set(POOLS[0])&set(POOLS[1])
    policies=[fit(seed) for seed in range(N)]
    (HERE/"policies.json").write_text(json.dumps(policies,default=lambda x:x.tolist()))
    print("Training complete; evaluating frozen checkpoints",flush=True)
    lines=[]
    passed=True
    with (HERE/"scores.csv").open("w",newline="") as out:
        writer=csv.writer(out)
        for shift in [False,True]:
            title="shifted" if shift else "same-family"
            table=[]
            for seed,hist in enumerate(policies):
                block=suite([803,seed,int(shift)],12,shift)
                metrics={"untuned":improve(ZERO,block)}
                for arm in hist:
                    for g in (3,6): metrics[arm+str(g)]=improve(hist[arm][g],block)
                if not shift and seed==0:writer.writerow(["suite","seed","tasks",*metrics])
                writer.writerow([title,seed,288,*metrics.values()])
                table.append(list(metrics.values()))
            pct=np.asarray(table).T*100/288
            lines.append(title+" | 6912 scored tasks per checkpoint")
            for label,results in zip(metrics,pct):
                lines.append(f"{label}: {results.mean():.3f}%")
            for i in (0,2,3):
                delta=pct[4]-pct[i]
                low,high=ci(delta)
                lines.append(f"recursive6 vs {list(metrics)[i]}: {delta.mean():+.3f} pp [{low:+.3f}, {high:+.3f}], wins {sum(delta>0)}/24")
                passed &= bool(delta.mean()>0 if i==3 else delta.mean()>=2 and low>0)
    lines.append("Decision: "+("bounded criterion met" if passed else "insufficient evidence"))
    print("\n".join(lines))
    (HERE/"results.txt").write_text("\n".join(lines)+"\n")
if __name__=="__main__":run()
