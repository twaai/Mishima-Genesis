from dashboard import cycle,imp,benchmark
import json,tempfile
from pathlib import Path

# Three training examples, two validation messages, three unseen probes per new term.
waves=[
("Billing", "Surcharge is high|Explain surcharge please|Unexpected surcharge yesterday","What caused this surcharge?|Dispute the surcharge","Surcharge twice this month|Remove that surcharge|Can you reimburse a surcharge?"),
("Accounts","Passcode expired|Reset my passcode|Missing passcode again","How do I change the passcode?|Passcode not working","Temporary passcode rejected|Can't enter passcode|Forgot the passcode yesterday"),
("Delivery","Freight delayed|Track my freight|Damaged freight today","The freight never reached us|Freight missing","Trace freight now|Freight was lost|Waiting on freight")
]
import itertools, sqlite3,random
from contextlib import closing

def run(folder,sequence):
    db=folder/"trial.sqlite"
    rev=0
    def call(action,**kw):
        nonlocal rev
        response=cycle(db,dict(action=action,revision=rev,**kw))
        rev=response["revision"]
        return response
    call("evaluate")
    call("approve")
    probes=[]
    for i,(label,train,val,unseen) in enumerate(sequence):
        for msg in train.split("|"):
            call("feedback",text=msg,label=label)
        assert not call("evaluate")["proposal"]["eligible"]
        for j,msg in enumerate(val.split("|")):
            call("reserve",text=msg,label=label)
            decision=call("evaluate")["proposal"]
            assert decision["eligible"]==bool(j),decision
        call("approve")
        probes.extend((t,label) for t in unseen.split("|"))
        for t,y in probes:
            assert call("try",text=t)["result"]==y,(t,y)
    with closing(sqlite3.connect(db)) as c:
        model=json.loads(c.execute("SELECT state FROM cycles WHERE domain='Support'").fetchone()[0])["active"]
    assert call("evaluate")["proposal"]["eligible"] is False
    call("rollback")
    assert call("try",text=probes[-1][0])["result"] is None
    assert all(call("try",text=t)["result"]==y for t,y in probes[:-3])
    print(" -> ".join(x[0] for x in sequence),": 3 approvals; 18/18 cumulative probes; rollback passed")
    return model

def pressure(model):
    rng=random.Random(743)
    terms=[("surcharge","Billing"),("freight","Delivery"),("passcode","Accounts")]
    outcomes={}
    for i in range(100000):
        a,b=rng.sample(terms,2)
        word=a[0].upper() if rng.random()<0.5 else a[0]
        kind=i%4
        name,t,y=[
          ("single keyword",f"Please investigate {word} request {i}",a[1]),
          ("two conflicting cues",f"Both {word} and {b[0]} need help #{i}",None),
          ("no known cue",f"Question regarding policy {i}",None),
          ("negated issue",f"My {word} never arrived. Case {i}",a[1])
        ][kind]
        out=imp.predict(model,t)
        group=outcomes.setdefault(name,dict(matched=0,unexpected_review=0,wrong_team=0))
        group["matched" if out==y else "unexpected_review" if out is None else "wrong_team"]+=1
    for category,counts in outcomes.items(): print(category,counts)
    print("Separate hand-written cases:")
    hard=[
      ("I forgot the passcode to check a surcharge","Accounts"),
      ("The freight has not arrived","Delivery"),
      ("My passcode no longer works","Accounts"),
      ("My passcode is fine but explain the surcharge","Billing"),
      ("Help me with my access code","Accounts"),
      ("Where is the truck?","Delivery"),
      ("My freight is fine; I need another passcode","Accounts"),
      ("Someone added an extra handling fee","Billing"),
      ("Dispute the amount on a freight receipt","Billing"),
      ("Can you send me the passcode by text?","Accounts"),
      ("Please remove the surcharge","Billing"),
      ("The freight was damaged","Delivery")]
    print(imp.score(model,[dict(text=t,label=y) for t,y in hard]))
    for t,y in hard:
        out=imp.predict(model,t)
        if out!=y:print(t,"=>",out or "review","expected",y)

if __name__=="__main__":
    if not __debug__: raise RuntimeError("Run without optimization")
    for seq in itertools.permutations(waves):
        with tempfile.TemporaryDirectory() as temp:
            model=run(Path(temp),seq)
    pressure(model)
