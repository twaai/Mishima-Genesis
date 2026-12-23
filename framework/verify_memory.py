"""End-to-end test against the actual memory, with a process restart."""
import sys,sqlite3,json,subprocess,tempfile
from pathlib import Path
from contextlib import closing
from test_experience import example
import experience as xp,workspace, synthesis as syn

def measure(path):
    with closing(sqlite3.connect(path)) as c:
        w=json.loads(c.execute("select weights from experience order by rowid desc limit 1").fetchone()[0])
    cold=[];after=[];original=[]
    for i in range(200,400):
        rows=workspace.transfer.read(example(i))
        target=xp.signature(syn.search(rows))
        for weights,stats in [([0.]*8,cold),(w,after)]:
            _,forms,_,_,order=xp.rank(rows,weights)
            stats.append(order.index(list(forms).index(target))+1)
        original.append(list(forms).index(target)+1)
    print("200 new width * height - waste tasks; 23 distinct three-field candidates per task")
    for key,ranks in [("fixed catalog order",original),("cold random ties",cold),("trained after restart",after)]:
        print(key, "mean rank",sum(ranks)/len(ranks),"first correct",ranks.count(1))
    print("Previously missed, now first:",sum(i>1 and j==1 for i,j in zip(cold,after)))
    print("Previously first, now missed:",sum(i==1 and j>1 for i,j in zip(cold,after)))

if __name__=="__main__":
    if len(sys.argv)>1:measure(sys.argv[1])
    else:
        with tempfile.TemporaryDirectory() as temp:
            db=Path(temp)/"trial.sqlite"
            for i in range(40):
                s=workspace.session(db,dict(action="send",mode="learn",prompt=example(i)))
                assert s["count"]==i+1
            subprocess.run([sys.executable,"-B",__file__,str(db)],check=True)
