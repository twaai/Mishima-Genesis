import json,sqlite3,threading,webbrowser,sys
from pathlib import Path
from contextlib import closing
import improvement as imp
import synthesis as syn
import text_rules as txt
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"app"))
from app import Handler,ThreadingHTTPServer

LOCK=threading.Lock()
DOMAINS=("Support","Inventory","Calculations")
def benchmark(domain):
    if domain=="Support":
        return [(x["text"],x["label"]) for x in txt.rows(ROOT/"holdout.jsonl")]
    if domain=="Inventory":
        return [(f"PRODUCT = {item}   {i} | Bin: Zone   {i}",dict(location=f"ZONE {i}",item=f"{item.lower()} {i}"))
                for i,item in enumerate(["Felt","Wire","Cloth","Pipe","Glass","Oak","Hinge","Tape","Paper","Steel"],1)]
    rows=[]
    for r in syn.records(ROOT/"independent.csv",True):
        target=r.pop("target")
        helper=r.pop("intermediate")
        rows.append((r,dict(shipping=helper,result=target)))
    return rows

def baseline(d):
    if d=="Support": return imp.baseline()
    if d=="Inventory":
        rules=txt.infer(list(txt.rows(ROOT/"stock.jsonl")))
        for v in rules.values(): v["clean"]="keep"
        return dict(method="Raw fields",rules=rules)
    return dict(method="Partial library")

def predict(d,model,x):
    if d=="Support": return imp.predict(model,x)
    if d=="Inventory": return txt.apply(model["rules"],x).get("record")
    if "db" not in model:return None
    if not isinstance(x,dict) or set(x)!=set("units price refund cost boxes rate fee".split()) or not all(type(v)==int and abs(v)<10**15 for v in x.values()):
        raise ValueError("Expected seven integer inputs as shown in the example")
    db=model["db"]
    row=syn.enrich(dict(x),syn.order("result",db),db)
    return dict(shipping=row[model["helper"]],result=row["result"])

def cases(d,extra):
    return benchmark(d)+[(x["text"],x["label"]) for x in extra]

def assess(d,m,extra=()):
    s=dict(correct=0,wrong=0,review=0)
    misses=[]
    for x,y in cases(d,extra):
        v=predict(d,m,x)
        k="review" if v is None else "correct" if v==y else "wrong"
        s[k]+=1
        if k!="correct" and len(misses)<4: misses.append(dict(input=x,expected=y,actual=v))
    return s,misses

def propose(d,feedback):
    if d=="Support":
        train=list(txt.rows(ROOT/"feedback.jsonl"))+feedback
        valid=list(txt.rows(ROOT/"validation.jsonl"))
        chosen,table=imp.select(train,valid)
        variants=[dict(method=k,correct=v["correct"],total=len(valid)) for k,v in table.items()]
        return chosen,variants,"Selected on 15 validation notes. Compared below on 30 separate examples."
    if d=="Inventory":
        rules=txt.infer(list(txt.rows(ROOT/"stock.jsonl")))
        return dict(method="Normalize fields",rules=rules),[],"Learned from four labeled notes. Uppercase locations and lowercase items."
    db=syn.load(ROOT/"partial_library")
    examples=list(syn.records(ROOT/"composition.csv",True))
    helper,expr=syn.discover(examples,db)
    if not helper: raise ValueError("Expected an intermediate formula")
    key,h=helper
    db.update({key:h,"result":expr})
    return dict(method="Discovered formula",db=db,helper=key),[],f"12 examples. Shipping = {syn.show(h)}. Result = profit before shipping minus shipping."

def better(old,new):
    return new["correct"]>old["correct"] and new["wrong"]<=old["wrong"]

def gate(d,active,model,extra):
    old=assess(d,active,extra)[0]
    new=assess(d,model,extra)[0]
    if new["correct"]<old["correct"] or new["wrong"]>old["wrong"]:
        return "Regression"
    if d=="Support":
        for text,label in cases(d,extra):
            before,after=predict(d,active,text),predict(d,model,text)
            if before==label and after!=label or before is None and after not in (None,label):
                return "Regression"
        if not better(assess(d,active)[0],assess(d,model)[0]) and new["correct"]-old["correct"]<2:
            return "Need two new passes" if better(old,new) else "No gain"
    return "Eligible" if better(old,new) else "No gain"

def cycle(db,data):
    d=data.get("domain","Support")
    if d not in DOMAINS:raise ValueError("Unknown domain")
    action=data.get("action","state")
    with LOCK,closing(sqlite3.connect(db)) as c,c:
        c.execute("CREATE TABLE IF NOT EXISTS cycles(domain TEXT PRIMARY KEY,state TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,domain TEXT,event TEXT,details TEXT,stamp TEXT DEFAULT CURRENT_TIMESTAMP)")
        c.execute("BEGIN IMMEDIATE")
        record=c.execute("SELECT state FROM cycles WHERE domain=?",(d,)).fetchone()
        s=json.loads(record[0]) if record else dict(active=baseline(d),past=[],proposal=None,feedback=[],revision=0)
        def log(event,details):
            c.execute("INSERT INTO audit(domain,event,details) VALUES(?,?,?)",(d,event,json.dumps(details)))
        extra=s.setdefault("checks",[])
        active=s["active"]
        score,errors=assess(d,active,extra)
        if action not in ("state","try") and data.get("revision")!=s["revision"]:
            raise ValueError("State changed. Refresh before continuing.")
        reply={}
        if action=="evaluate":
            model,variants,why=propose(d,s["feedback"])
            candidate,misses=assess(d,model,extra)
            reason=gate(d,active,model,extra)
            ok=reason=="Eligible"
            if extra:
                why+=f" Also checked {len(extra)} reserved messages. These never train the classifier."
            s["proposal"]=dict(model=model,score=candidate,eligible=ok,reason=reason,why=why,variants=variants,errors=misses)
            log(reason,dict(method=model["method"],before=score,after=candidate,variants=variants))
        elif action=="approve":
            p=s["proposal"]
            if not p or not p["eligible"] or gate(d,active,p["model"],extra)!="Eligible":raise ValueError("No verified improvement")
            s["past"].append(active)
            s["active"]=p["model"]
            s["proposal"]=None
            log("Approved",dict(method=s["active"]["method"],before=score,after=p["score"]))
        elif action=="rollback":
            if not s["past"]:raise ValueError("No prior version")
            s["active"]=s["past"].pop()
            s["proposal"]=None
            log("Rolled back",dict(method=s["active"]["method"],before=score,after=assess(d,s["active"],extra)[0]))
        elif action in ("feedback","reserve"):
            x=data["text"].strip()
            y=data["label"]
            if d!="Support" or not 1<=len(x)<=500 or y not in ("Accounts","Billing","Delivery"):raise ValueError("Invalid feedback")
            existing=s["feedback"]+extra+[r for f in ("feedback","validation","holdout") for r in txt.rows(ROOT/(f+".jsonl"))]
            if any(txt.norm(r["text"]).casefold()==txt.norm(x).casefold() for r in existing):
                raise ValueError("Duplicate or evaluation example. Add a new message.")
            if len(s["feedback"])+len(extra)>=300:raise ValueError("Feedback limit reached")
            if action=="reserve":
                extra.append(dict(text=x,label=y))
            else:
                s["feedback"].append(dict(text=x,label=y))
            s["proposal"]=None
            log("Test reserved" if action=="reserve" else "Feedback added",dict(label=y))
        elif action=="try":
            x=data["text"].strip()
            if not 0<len(x)<=3000:raise ValueError("Enter 1–3000 characters")
            if d=="Calculations":x=json.loads(x)
            reply["result"]=predict(d,active,x)
        elif action!="state":raise ValueError("Unknown action")
        if action not in ("state","try"):
            s["revision"]+=1
            c.execute("INSERT OR REPLACE INTO cycles VALUES(?,?)",(d,json.dumps(s)))
        history=[dict(event=e,details=json.loads(v),stamp=t) for e,v,t in c.execute("SELECT event,details,stamp FROM audit WHERE domain=? ORDER BY id DESC LIMIT 40",(d,))]
        score,errors=assess(d,s["active"],extra)
        return dict(reply,checks=len(extra),revision=s["revision"],method=s["active"]["method"],score=score,errors=errors,history=history,proposal=s["proposal"],rollback=bool(s["past"]),feedback=len(s["feedback"]))

class Web(Handler):
    def do_GET(self):
        if self.headers.get("Host")!=self.server.host:return self.send_data(403,{})
        if self.path=="/documents":
            self.path="/"
            return super().do_GET()
        if self.path not in ("/","/research"):return self.send_data(404,{})
        self.send_data(200,(ROOT/("dashboard.html" if self.path=="/research" else "workspace.html")).read_text(encoding="utf-8-sig"),"text/html")
    def do_POST(self):
        if self.path not in ("/cycle","/transfer","/chat"):return super().do_POST()
        if self.headers.get("Host")!=self.server.host or self.headers.get("Origin")!="http://"+self.server.host or self.headers.get("Content-Type")!="application/json":
            return self.send_data(403,{})
        try:
            n=int(self.headers["Content-Length"])
            if not 0<n<24000: raise ValueError("Invalid request size")
            body=json.loads(self.rfile.read(n))
            if self.path=="/chat":
                import workspace
                self.send_data(200,workspace.session(self.server.db,body))
            elif self.path=="/transfer":
                from transfer import compare
                self.send_data(200,compare(body["csv"]))
            else:
                self.send_data(200,cycle(self.server.db,body))
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            self.send_data(400,dict(error=str(e)))

def create_dashboard(path):
    server=ThreadingHTTPServer(("127.0.0.1",0),Web)
    server.host=f"127.0.0.1:{server.server_port}"
    server.db=path
    return server

if __name__=="__main__":
    with create_dashboard(ROOT/"local.sqlite") as server:
        url="http://"+server.host
        print(url,flush=True)
        if "--no-browser" not in sys.argv:webbrowser.open(url)
        server.serve_forever()

