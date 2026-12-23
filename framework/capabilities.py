"""Capability-gap diagnosis and data-only tool contracts. Proposals never execute."""
import json,re,sqlite3
import synthesis as syn

TABLE="CREATE TABLE IF NOT EXISTS proposals(name TEXT PRIMARY KEY,contract TEXT)"
WANT=re.compile(r"\b(?:propose|proposal|need\s+(?:a\s+)?(?:new\s+)?(?:tool|skill|formula|calculator)|"
                r"want\s+(?:a\s+)?(?:new\s+)?(?:tool|skill|formula|calculator)|"
                r"missing\s+capabilit(?:y|ies)|capability\s+gap)\b",re.I)

def ensure(c):
    c.execute(TABLE)

def wants_proposal(text):
    return WANT.search(text or "") is not None

def exists(c,table,name):
    try:return c.execute("SELECT 1 FROM "+table+" WHERE name=?",(name,)).fetchone() is not None
    except sqlite3.OperationalError:return False

def validate_contract(obj,expected=None):
    try:
        if not isinstance(obj,dict):
            raise ValueError
        name=syn.check(obj["name"])
        if expected is not None and name!=expected:
            raise ValueError
        inputs=obj["inputs"]
        if not isinstance(inputs,list) or not 1<=len(inputs)<=8 or len(set(inputs))!=len(inputs):
            raise ValueError
        for k in inputs:
            if syn.check(k)!=k:
                raise ValueError
        output=syn.check(obj["output"])
        if output in inputs:
            raise ValueError
        if obj.get("status")!="proposed" or obj.get("executable") is not False:
            raise ValueError
        if obj.get("validation")!="No formula or independent tests yet.":
            raise ValueError
        return dict(name=name,inputs=list(inputs),output=output,status="proposed",
                    executable=False,validation="No formula or independent tests yet.")
    except Exception as exc:
        raise ValueError("Stored proposal failed its checks.") from exc

def create_proposal(c,name,inputs,output="result"):
    ensure(c)
    name=syn.check(name)
    if not isinstance(inputs,list) or not 1<=len(inputs)<=8:
        raise ValueError("A tool contract needs 1-8 input names.")
    if any(not isinstance(k,str) or syn.check(k)!=k for k in inputs):
        raise ValueError("Use lowercase input field names.")
    if len(set(inputs))!=len(inputs):
        raise ValueError("Use distinct input field names.")
    output=syn.check(output)
    if output in inputs:
        raise ValueError("The output name must differ from every input.")
    if exists(c,"skills",name):
        raise ValueError("A saved tool already uses that name.")
    if exists(c,"workflows",name):
        raise ValueError("A saved workflow already uses that name.")
    if exists(c,"proposals",name):
        raise ValueError("Proposal already exists. Choose another name or drop it.")
    contract=validate_contract(dict(name=name,inputs=list(inputs),output=output,status="proposed",
                                    executable=False,validation="No formula or independent tests yet."))
    try:c.execute("INSERT INTO proposals VALUES(?,?)",(name,json.dumps(contract)))
    except sqlite3.IntegrityError:raise ValueError("Proposal already exists. Choose another name.")
    return contract

def load_proposals(c):
    ensure(c)
    result=[]
    for name,raw in c.execute("SELECT name,contract FROM proposals ORDER BY name"):
        try:
            obj=json.loads(raw)
            contract=validate_contract(obj,str(name))
            result.append(dict(name=contract["name"],contract=contract,error=None))
        except Exception as exc:
            result.append(dict(name=str(name),contract=None,error=str(exc) or "invalid proposal"))
    return result

def describe(contract):
    return contract["name"]+": "+", ".join(contract["inputs"])+" -> "+contract["output"]

def next_name(c,provided):
    base="_".join(sorted(provided))[:40].rstrip("_") or "proposed_tool"
    if not re.fullmatch("[a-z][a-z0-9_]{0,39}",base) or base=="target":
        base="proposed_tool"
    name=base;n=2
    while exists(c,"skills",name) or exists(c,"workflows",name) or exists(c,"proposals",name):
        suffix="_"+str(n);name=base[:40-len(suffix)].rstrip("_")+suffix;n+=1
    return name

def closest_capabilities(values,entries,workflows,limit=3):
    provided=set(values)
    ranked=[]
    for e in entries:
        if e["error"]:continue
        keys=e["keys"];overlap=len(provided&keys)
        if not overlap:continue
        ranked.append(((-overlap,len(provided^keys),e["name"]),dict(
            kind="formula",name=e["name"],text=e["formula"],inputs=sorted(keys),
            missing=sorted(keys-provided),extra=sorted(provided-keys))))
    for w in workflows:
        if w["error"]:continue
        plan=w["plan"];keys=set(plan["external"]);overlap=len(provided&keys)
        if not overlap:continue
        ranked.append(((-overlap,len(provided^keys),w["name"]),dict(
            kind="workflow",name=w["name"],text=" -> ".join(plan["order"]),inputs=sorted(keys),
            missing=sorted(keys-provided),extra=sorted(provided-keys))))
    ranked.sort(key=lambda pair:pair[0])
    return [item for _,item in ranked[:limit]]

def matching_proposals(c,values):
    provided=sorted(k for k in values if k!="target")
    return [p["contract"] for p in load_proposals(c)
            if not p["error"] and sorted(p["contract"]["inputs"])==provided]

def diagnosis_lines(values,entries,workflows):
    provided=sorted(values)
    lines=["Capability gap: no saved formula or workflow accepts exactly: "+", ".join(provided)+"."]
    closest=closest_capabilities(values,entries,workflows)
    if closest:
        lines.append("Closest saved capabilities:")
        for item in closest:
            bits=[f"{item['kind']} {item['name']} = {item['text']}",
                  "uses "+", ".join(item["inputs"])]
            if item["missing"]:
                bits.append("missing "+", ".join(item["missing"]))
            if item["extra"]:
                bits.append("unexpected "+", ".join(item["extra"]))
            lines.append("- "+" | ".join(bits))
    return lines

def gap_reply(c,text,values,entries,workflows,propose=False):
    usable={k:v for k,v in values.items() if k!="target"}
    inputs=sorted(usable)
    if not inputs:
        return dict(answer="Capability gap, but there are no input field names to form a contract. Use /propose name input1 input2 -> output.",steps=["Capability diagnosis"])
    lines=diagnosis_lines(usable,entries,workflows)
    existing=matching_proposals(c,usable)
    if propose:
        name=next_name(c,inputs)
        try:
            contract=create_proposal(c,name,inputs,"result")
        except ValueError as exc:
            lines.append("Could not record a proposal: "+str(exc))
            return dict(answer="\n".join(lines),steps=["Capability diagnosis","Proposal rejected"])
        lines.append("Proposed tool "+contract["name"]+" (not executable)\n"
                     "Contract: inputs "+", ".join(contract["inputs"])+" -> output "+contract["output"]+"\n"
                     "Status: proposed; no formula or independent tests yet.")
        if len(inputs)<2:
            lines.append("Note: the current offline CSV builder needs 2-8 inputs and 4-100 distinct integer examples, so this one-input contract cannot be fitted through /save yet.")
        else:
            lines.append("To build it, supply 4-100 distinct integer examples with columns "+
                         ",".join(contract["inputs"])+",target, fit and verify a formula, then /save "+contract["name"]+".")
        lines.append("The saved tool's input columns must match the contract. Saving it retires the proposal placeholder; the stored proposal will not run on its own. Drop it with /proposals drop "+contract["name"]+".")
        if existing:
            lines.append("Matching existing proposal(s): "+", ".join(p["name"] for p in existing)+".")
        return dict(answer="\n".join(lines),steps=["Capability diagnosis","Tool proposal recorded"],proposal=contract)
    if existing:
        lines.append("Existing proposal(s), not executable: "+", ".join(describe(p) for p in existing)+".")
    lines.append("No result was computed.")
    lines.append("Record a contract with /propose name "+" ".join(inputs)+" -> result, or supply integer CSV examples with columns "+
                 ",".join(inputs)+",target and use /save name after fitting.")
    return dict(answer="\n".join(lines),steps=["Capability diagnosis"])

def diagnose(c,values,entries,workflows):
    usable={k:v for k,v in values.items() if k!="target"}
    provided=set(usable)
    exact=[e for e in entries if not e["error"] and e["keys"]==provided]
    spoiled=[e for e in entries if e["error"] and e["keys"]==provided]
    wf=[w for w in workflows if not w["error"] and set(w["plan"]["external"])==provided]
    if not exact and not wf:
        text=gap_reply(c,"",usable,entries,workflows,propose=False)["answer"]
        if spoiled:
            text="Rejected damaged saved formula(s): "+", ".join(e["name"] for e in spoiled)+".\n"+text
        return text
    lines=[]
    if exact:
        lines.append("Saved formula(s) accepting exactly these inputs:")
        lines+=["- "+e["name"]+" = "+e["formula"] for e in exact]
    if wf:
        lines.append("Saved workflow(s) accepting exactly these inputs:")
        lines+=["- "+w["name"]+": "+" -> ".join(w["plan"]["order"]) for w in wf]
    if spoiled:
        lines.append("Rejected damaged saved formula(s): "+", ".join(e["name"] for e in spoiled)+".")
    lines.append("No capability gap for these inputs. Use a saved name in chat, or /run name key=value (formula) or /workflow run name key=value (workflow).")
    existing=matching_proposals(c,usable)
    if existing:
        lines.append("Existing proposal(s) with the same inputs (not executable): "+", ".join(describe(p) for p in existing)+".")
    return "\n".join(lines)

def command(c,words):
    ensure(c)
    op=words[0]
    if op=="/propose":
        if len(words)<3:
            raise ValueError("Use /propose name input1 [input2 ...] [-> output]")
        name=syn.check(words[1]);rest=words[2:]
        arrows=[i for i,w in enumerate(rest) if w in ("->","=>","→")]
        if len(arrows)>1:raise ValueError("Use one -> before the output name.")
        if arrows:
            pos=arrows[0];inputs=rest[:pos];outputs=rest[pos+1:]
            if len(outputs)!=1:raise ValueError("Provide one output name after ->.")
            output=outputs[0]
        else:
            inputs=rest;output="result"
        contract=create_proposal(c,name,inputs,output)
        if len(contract["inputs"])<2:
            when=("Status: proposed; no formula or independent tests yet. The current offline CSV builder needs 2-8 inputs, "
                  "so this one-input contract cannot be fitted through /save yet; keep it as a placeholder or drop it.")
        else:
            when=("Status: proposed; no formula or independent tests yet. Supply 4-100 distinct integer examples with columns "+
                  ",".join(contract["inputs"])+",target and use /save "+contract["name"]+" when verified (saving retires this proposal).")
        return ("Proposed tool "+contract["name"]+" (not executable)\n"
                "Contract: inputs "+", ".join(contract["inputs"])+" -> output "+contract["output"]+"\n"+when)
    if op=="/proposals":
        if len(words)==1 or words[1] in ("list","ls"):
            proposals=load_proposals(c)
            if not proposals:return "No tool proposals."
            lines=[]
            for p in proposals:
                if p["error"]:lines.append(p["name"]+" = [invalid proposal: "+p["error"]+"]")
                else:lines.append(describe(p["contract"])+" [proposed, not executable]")
            return "\n".join(lines)
        action=words[1]
        if len(words)!=3:raise ValueError("Use /proposals list, /proposals show name or /proposals drop name")
        name=words[2]
        found=next((p for p in load_proposals(c) if p["name"]==name),None)
        if action=="show":
            if not found:raise ValueError("Unknown proposal. Try /proposals list")
            if found["error"]:
                msg=found["error"]
                if not msg.startswith("Stored proposal failed"):
                    msg="Stored proposal failed its checks: "+msg
                raise ValueError(msg)
            contract=found["contract"]
            return (f"Proposal {contract['name']}\nInputs: {', '.join(contract['inputs'])}\n"
                    f"Output: {contract['output']}\nStatus: {contract['status']} (not executable)\n"
                    f"Validation: {contract['validation']}\nExamples schema: {','.join(contract['inputs'])},target")
        if action in ("drop","delete","remove"):
            removed=c.execute("DELETE FROM proposals WHERE name=?",(name,)).rowcount
            if not removed:raise ValueError("Unknown proposal. Try /proposals list")
            return "Dropped proposal "+name+". Saved tools and workflows are unchanged."
        raise ValueError("Use /proposals list, /proposals show name or /proposals drop name")
    if op=="/diagnose":
        import registry
        if len(words)<2:raise ValueError("Use /diagnose name=integer ...")
        values=registry.parse_assignments(words[1:])
        entries=registry.load_all(c);workflows=registry.load_workflows(c,entries)
        return diagnose(c,values,entries,workflows)
    raise ValueError("Use /propose, /proposals or /diagnose")
