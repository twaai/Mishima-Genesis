"""Data-only saved formulas: storage, validation, explicit commands and chat routing."""
import json,re,sqlite3
import synthesis as syn
import transfer

TABLE="CREATE TABLE IF NOT EXISTS skills(name TEXT PRIMARY KEY,tree TEXT,training TEXT)"
WORKFLOW_TABLE="CREATE TABLE IF NOT EXISTS workflows(name TEXT PRIMARY KEY,steps TEXT)"
NAME_RE=re.compile(r"[a-z][a-z0-9_]*")
STOP_NAMES={"a","an","and","answer","are","at","be","by","can","could","do","does","equal","equals",
            "for","from","had","has","have","i","in","is","it","of","on","or","please","result",
            "the","this","to","total","use","using","value","was","were","what","with","would"}

def ensure(c):
    c.execute(TABLE)
    c.execute(WORKFLOW_TABLE)

def validate(tree,rows):
    """Return (tree,rows) only when both are well-formed and replay every training row."""
    try:
        syn.show(tree)
        if not isinstance(rows,list) or not 1<=len(rows)<=100:
            raise ValueError
        for r in rows:
            if not isinstance(r,dict) or "target" not in r:
                raise ValueError
            if any(type(v) is not int or abs(v)>=10**15 for v in r.values()):
                raise ValueError
            if syn.value(tree,r)!=r["target"]:
                raise ValueError
            if syn.value(tree,r).bit_length()>512:
                raise ValueError
        keys=set(NAME_RE.findall(syn.show(tree)))
        if not 1<=len(keys)<=8:
            raise ValueError
        if any(not keys<=set(r)-{"target"} for r in rows):
            raise ValueError
        return tree,rows
    except Exception as exc:
        raise ValueError("Stored formula failed its checks.") from exc

def load_skill(c,name):
    found=c.execute("SELECT tree,training FROM skills WHERE name=?",(name,)).fetchone()
    if not found:
        raise ValueError("Unknown tool. Try /tools")
    try:
        tree,rows=map(json.loads,found)
    except Exception as exc:
        raise ValueError("Stored formula failed its checks.") from exc
    return validate(tree,rows)

def load_all(c):
    ensure(c)
    entries=[]
    for name,raw_tree,raw_rows in c.execute("SELECT name,tree,training FROM skills ORDER BY name"):
        text=raw_tree or ""
        keys=set(NAME_RE.findall(text))
        try:
            if not isinstance(name,str) or syn.check(name)!=name:
                raise ValueError("invalid name")
            tree,rows=map(json.loads,(raw_tree,raw_rows))
            tree,rows=validate(tree,rows)
            keys=set(NAME_RE.findall(syn.show(tree)))
            entries.append(dict(name=name,tree=tree,rows=rows,keys=keys,formula=syn.show(tree),error=None))
        except Exception as exc:
            fallback=set(NAME_RE.findall(text+" "+(raw_rows or "")))-{"target"}
            entries.append(dict(name=str(name),tree=None,rows=None,keys=fallback or keys,formula=None,error=str(exc)))
    return entries

def workflow_plan(entries,members):
    """Build a deterministic dependency order for named skills or reject the workflow."""
    if not isinstance(members,list) or len(members)<2:
        raise ValueError("A workflow needs two or more saved skills.")
    if any(not isinstance(m,str) or syn.check(m)!=m for m in members) or len(set(members))!=len(members):
        raise ValueError("A workflow needs distinct saved skill names.")
    by_name={e["name"]:e for e in entries}
    for m in members:
        if m not in by_name:
            raise ValueError("Unknown workflow dependency: "+m)
        if by_name[m]["error"]:
            raise ValueError("Workflow dependency failed its checks: "+m)
    chosen=set(members)
    deps={m:{k for k in by_name[m]["keys"] if k in chosen} for m in members}
    order=[]
    remaining=list(members)
    while remaining:
        ready=[m for m in remaining if deps[m]<=set(order)]
        if not ready:
            raise ValueError("Circular workflow dependency: "+", ".join(remaining))
        pick=ready[0]
        order.append(pick)
        remaining.remove(pick)
    keys_by={m:by_name[m]["keys"] for m in members}
    external=sorted(set().union(*(keys_by[m] for m in order))-chosen)
    final=[m for m in order if not any(m in keys_by[other] for other in order if other!=m)]
    suggested=sorted(k for k in external if k in by_name and k not in chosen)
    return dict(order=order,external=external,final=final,deps=deps,suggested=suggested,by_name=by_name)

def load_workflows(c,entries=None):
    ensure(c)
    entries=load_all(c) if entries is None else entries
    result=[]
    for name,raw in c.execute("SELECT name,steps FROM workflows ORDER BY name"):
        try:
            if not isinstance(name,str) or syn.check(name)!=name:
                raise ValueError("invalid workflow name")
            steps=json.loads(raw)
            if not isinstance(steps,list) or len(steps)<2:
                raise ValueError("workflow needs two or more steps")
            plan=workflow_plan(entries,steps)
            if plan["order"]!=steps:
                raise ValueError("stored step order failed the dependency check")
            result.append(dict(name=name,plan=plan,error=None))
        except Exception as exc:
            result.append(dict(name=str(name),plan=None,error=str(exc) or "invalid workflow"))
    return result

def workflow_reply(name,plan,values):
    env=dict(values)
    order=plan["order"]
    external=set(plan["external"])
    final=plan["final"]
    trace=[];steps_out=[]
    for index,step in enumerate(order,1):
        entry=plan["by_name"][step]
        result=syn.value(entry["tree"],env)
        if result.bit_length()>4096:
            raise ValueError("Result too large.")
        shown=", ".join(f"{k}={env[k]}" for k in sorted(entry["keys"]))
        computation=render(entry["tree"],env)
        trace.append(f"{index}. {step} = {entry['formula']}\n   Inputs: {shown}\n   Computation: {computation} = {result}")
        env[step]=result
        steps_out.append(step)
    supplied=", ".join(f"{k}={values[k]}" for k in sorted(external))
    answer=(f"Used saved workflow {name}\n"
            f"Dependency order: {' -> '.join(order)}\n"
            f"Matched inputs from your message: {supplied}\n"
            +"\n".join(trace)+"\n")
    if len(final)==1:
        answer+=f"Result: {final[0]} = {env[final[0]]}\n"
    else:
        answer+="Results: "+", ".join(f"{k} = {env[k]}" for k in final)+"\n"
    answer+="No new formula was fitted for this request."
    return dict(answer=answer,steps=["Saved workflow: "+name,"Validate saved skills","Check dependencies","Evaluate steps"]),dict(
        selected_workflow=dict(name=name,steps=order,inputs={k:values[k] for k in sorted(external)},
                               outputs={k:env[k] for k in final},env=env))

def workflow_input_reply(wf,values,context):
    name=wf["name"];plan=wf["plan"]
    external=set(plan["external"]);provided=set(values)
    missing=sorted(external-provided);extra=sorted(provided-external)
    if not missing and not extra:
        reply,new_context=workflow_reply(name,plan,values)
        if "csv" in context:new_context["csv"]=context["csv"]
        return reply,new_context
    lines=[]
    if missing:
        lines.append(f"Workflow {name} = {' -> '.join(plan['order'])} needs inputs: {', '.join(sorted(external))}.")
        if provided:lines.append("Already supplied: "+", ".join(f"{k}={values[k]}" for k in sorted(provided))+".")
        lines.append("Please provide integer values for: "+", ".join(missing)+".")
    if extra:
        lines.append(f"Workflow {name} uses inputs: {', '.join(sorted(external))}; extra input(s): {', '.join(extra)}.")
        lines.append("I did not discard extra inputs, so no result was computed.")
    if missing and not extra:
        new_context={k:v for k,v in context.items() if k!="pending"}
        new_context["pending"]=dict(kind="workflow_missing",name=name,inputs=dict(values),needed=missing)
        return dict(answer="\n".join(lines),steps=["Saved workflow lookup","Missing inputs"]),new_context
    new_context={k:v for k,v in context.items() if k!="pending"}
    return dict(answer="\n".join(lines),steps=["Saved workflow lookup","Workflow inputs rejected"]),new_context

def parse_assignments(tokens):
    values={}
    for term in tokens:
        k,_,v=term.partition("=")
        if k in values or not re.fullmatch("-?[0-9]{1,15}",v):
            raise ValueError("Use distinct name=integer inputs.")
        if k=="target":
            raise ValueError("Use distinct name=integer inputs.")
        syn.check(k)
        values[k]=int(v)
    return values

def render(tree,values):
    if isinstance(tree,str):
        return str(values[tree])
    op,a,b=tree
    return "("+render(a,values)+" "+op+" "+render(b,values)+")"

def parse_inputs(text):
    """Read explicit name/value pairs without inferring unnamed numbers."""
    values={};seen={};conflicts=[]
    pattern=re.compile(r"(?<![A-Za-z0-9_'])([A-Za-z][A-Za-z0-9_]{0,39})\s*(?:(?:=|:)\s*|(?:is|to)\s+)?(-?[0-9]{1,15})(?![A-Za-z0-9_]|\.[0-9])")
    for m in pattern.finditer(text):
        name=m.group(1).lower();number=int(m.group(2))
        if name in STOP_NAMES:
            continue
        if name in seen and number not in seen[name]:
            seen[name].append(number)
            conflicts.append((name,list(seen[name])))
        else:
            seen.setdefault(name,[])
            if number not in seen[name]:
                seen[name].append(number)
        if len(seen[name])==1:
            values[name]=number
    return values,conflicts

def mentioned(text,name):
    return re.search(r"(?<![A-Za-z0-9_])"+re.escape(name)+r"(?![A-Za-z0-9_])",text,re.I) is not None

def ordinal(text,count):
    choices=[(r"\b(?:first|1st)\b",0),(r"\b(?:second|2nd)\b",1),(r"\b(?:third|3rd)\b",2)]
    for pat,index in choices:
        if index<count and re.search(pat,text,re.I):
            return index
    return None

def describe(entry):
    return entry["name"]+" = "+entry["formula"]

def result_reply(entry,values):
    result=syn.value(entry["tree"],values)
    if result.bit_length()>4096:
        raise ValueError("Result too large.")
    formula=entry["formula"]
    shown=", ".join(f"{k}={values[k]}" for k in sorted(entry["keys"]))
    computation=render(entry["tree"],values)
    answer=(f"Used saved formula {describe(entry)}\n"
            f"Matched inputs from your message: {shown}\n"
            f"Computation: {computation} = {result}\n"
            f"Result: {result}\n"
            "No new formula was fitted for this request.")
    context={"selected":dict(name=entry["name"],tree=entry["tree"],rows=entry["rows"],
                             inputs=dict(values),result=result)}
    steps=["Saved skill: "+entry["name"],"Validate stored formula","Match inputs","Evaluate"]
    return dict(answer=answer,steps=steps),context

def route(c,text,context):
    """Return (reply,context) when the message refers to a saved formula or workflow, else None."""
    entries=load_all(c)
    workflows=load_workflows(c,entries)
    context=dict(context or {})
    pending=context.get("pending")
    import assistant
    values,conflicts=parse_inputs(text)
    values,conflicts=assistant.apply_aliases(values,conflicts,assistant.load_aliases(c,entries))
    if pending and isinstance(pending,dict) and pending.get("kind") in ("workflow_missing","missing") and not values and not conflicts:
        bare=assistant.BARE_VALUE.fullmatch(text)
        if bare:
            needed=pending.get("needed",[])
            if not isinstance(needed,list):
                needed=[]
            if len(needed)==1 and isinstance(needed[0],str):
                values={needed[0]:int(bare.group(1))}
            elif len(needed)>1:
                names=", ".join(str(x) for x in needed)
                return dict(answer="I still need integer values for: "+names+".\n"
                                   "Please reply with names and values, for example \"width 12, height 9\".",
                            steps=["Saved skill lookup","Missing inputs"]),context
    all_keys=set().union(*(e["keys"] for e in entries))
    name_mention=any(mentioned(text,e["name"]) for e in entries)
    import capabilities
    wants=capabilities.wants_proposal(text)
    triggered=bool(set(values)&all_keys) or name_mention or (wants and bool(values))
    if pending and pending.get("kind")=="workflow_missing" and values and not conflicts:
        allowed=set(pending.get("inputs",{}))|set(pending.get("needed",[]))
        if set(values)<=allowed:
            merged=dict(pending.get("inputs",{}))
            for k,v in values.items():
                if k in merged and merged[k]!=v:
                    context.pop("pending",None)
                    return dict(answer=f"Conflicting values: {k} was {merged[k]} earlier and {v} now. I did not compute a result.",steps=["Saved workflow lookup"]),context
                merged[k]=v
            context.pop("pending",None)
            wf=next((w for w in workflows if w["name"]==pending.get("name")),None)
            if wf and not wf["error"]:
                return workflow_input_reply(wf,merged,context)
            if wf and wf["error"]:
                return dict(answer="Rejected damaged workflow "+wf["name"]+": "+wf["error"]+". No result was computed.",steps=["Saved workflow lookup","Rejected stored workflow"]),context
            return dict(answer="That saved workflow is no longer available. No result was computed.",steps=["Saved workflow lookup"]),context
    if pending and pending.get("kind")=="missing" and values and not conflicts:
        allowed=set(pending.get("inputs",{}))|set(pending.get("needed",[]))
        if set(values)<=allowed:
            merged=dict(pending.get("inputs",{}))
            for k,v in values.items():
                if k in merged and merged[k]!=v:
                    context.pop("pending",None)
                    return dict(answer=f"Conflicting values: {k} was {merged[k]} earlier and {v} now. I did not compute a result.",steps=["Saved skill lookup"]),context
                merged[k]=v
            values=merged
            triggered=True
            context.pop("pending",None)
    if pending and not values and pending.get("kind")=="choose":
        names=pending.get("names",[])
        picked=next((n for n in names if mentioned(text,n)),None)
        index=ordinal(text,len(names)) if not picked else None
        if index is not None:
            picked=names[index]
        if picked:
            entry=next((e for e in entries if e["name"]==picked and not e["error"]),None)
            if entry:
                reply,new_context=result_reply(entry,dict(pending.get("inputs",{})))
                new_context.pop("pending",None)
                if "csv" in context:
                    new_context["csv"]=context["csv"]
                return reply,new_context
    named_workflows=[w for w in workflows if mentioned(text,w["name"])]
    if named_workflows:
        if conflicts:
            details="; ".join(f"{k} was given as {', '.join(map(str,vs))}" for k,vs in conflicts)
            context.pop("pending",None)
            return dict(answer="Conflicting values: "+details+". I did not compute a result.",steps=["Saved workflow lookup"]),context
        valid_wf=[w for w in named_workflows if not w["error"]]
        bad_wf=[w for w in named_workflows if w["error"]]
        if bad_wf and not valid_wf:
            context.pop("pending",None)
            return dict(answer="Rejected damaged workflow(s): "+", ".join(f"{w['name']} ({w['error']})" for w in bad_wf)+". No result was computed.",steps=["Saved workflow lookup","Rejected stored workflow"]),context
        if len(valid_wf)>1:
            options="\n".join(f"{i}. {w['name']}: {' -> '.join(w['plan']['order'])}" for i,w in enumerate(valid_wf,1))
            context.pop("pending",None)
            return dict(answer="More than one workflow was named:\n"+options+"\nUse one workflow name at a time.",steps=["Saved workflow lookup"]),context
        return workflow_input_reply(valid_wf[0],values,context)
    followup=assistant.try_followup(c,text,values,conflicts,context,entries)
    if followup:
        return followup
    if not triggered:
        return None
    if conflicts:
        details="; ".join(f"{k} was given as {', '.join(map(str,vs))}" for k,vs in conflicts)
        context.pop("pending",None)
        return dict(answer="Conflicting values: "+details+". I did not compute a result.",steps=["Saved skill lookup"]),context

    provided=set(values)
    valid=[e for e in entries if not e["error"]]
    damaged=[e for e in entries if e["error"]]
    exact=[e for e in valid if e["keys"]==provided]
    relevant_damaged=[e for e in damaged if e["keys"]==provided or (provided and bool(e["keys"]&provided))]

    if exact:
        spoiled=[e for e in relevant_damaged if e["keys"]==provided]
        if spoiled:
            context.pop("pending",None)
            return dict(answer="Rejected damaged saved formula(s): "+", ".join(e["name"] for e in spoiled)+". No result was computed.",steps=["Saved skill lookup","Rejected stored formula"]),context
        named=[e for e in exact if mentioned(text,e["name"])]
        chosen=named if len(named)==1 else exact
        if len(chosen)==1:
            reply,new_context=result_reply(chosen[0],values)
            if "csv" in context:new_context["csv"]=context["csv"]
            return reply,new_context
        if named:
            chosen=[named[0]]
        options="\n".join(f"{i}. {describe(e)}" for i,e in enumerate(chosen,1))
        names=[e["name"] for e in chosen]
        new_context={k:v for k,v in context.items() if k not in ("pending",)}
        if "csv" in new_context:new_context=dict(new_context)
        new_context["pending"]=dict(kind="choose",names=names,inputs=dict(values))
        warning=""
        if relevant_damaged:
            warning="Rejected damaged saved formula(s): "+", ".join(e["name"] for e in relevant_damaged)+".\n"
        return dict(answer=warning+f"More than one saved formula accepts these inputs:\n{options}\nWhich one should I use? Reply with its name or first/second.",steps=["Saved skill lookup","Offer choices"]),new_context

    if wants and values:
        spoiled=[e for e in relevant_damaged if e["keys"]==provided]
        if spoiled:
            context.pop("pending",None)
            return dict(answer="Rejected damaged saved formula(s): "+", ".join(e["name"] for e in spoiled)+". No result was computed.",steps=["Saved skill lookup","Rejected stored formula"]),context
        reply=capabilities.gap_reply(c,text,values,entries,workflows,propose=True)
        new_context={k:v for k,v in context.items() if k!="pending"}
        return reply,new_context

    missing=[(e,sorted(e["keys"]-provided)) for e in valid if e["keys"]>provided]
    extra=[(e,sorted(provided-e["keys"])) for e in valid if e["keys"]<provided]
    lines=[]
    if relevant_damaged:
        lines.append("Rejected damaged saved formula(s): "+", ".join(f"{e['name']} ({e['error']})" for e in relevant_damaged)+".")
    if missing:
        details="\n".join(f"{describe(e)} needs: {', '.join(fields)}" for e,fields in missing)
        lines.append("I need more inputs before using a saved formula:\n"+details)
        lines.append("Please provide integer values for: "+", ".join(sorted(set(f for _,fs in missing for f in fs)))+".")
        needed=sorted(set(f for _,fs in missing for f in fs))
        new_context=dict(context)
        new_context["pending"]=dict(kind="missing",inputs=dict(values),needed=needed,names=[e["name"] for e,_ in missing])
        return dict(answer="\n".join(lines),steps=["Saved skill lookup","Missing inputs"]),new_context
    if extra:
        details="\n".join(f"{describe(e)} uses {', '.join(sorted(e['keys']))}; extra input(s): {', '.join(fields)}" for e,fields in extra)
        lines.append("I did not discard extra inputs, so no result was computed:\n"+details)
        lines.append("Remove the extra input(s) or choose a saved formula that uses them.")
        new_context={k:v for k,v in context.items() if k!="pending"}
        return dict(answer="\n".join(lines),steps=["Saved skill lookup","Extra inputs rejected"]),new_context
    if relevant_damaged:
        new_context={k:v for k,v in context.items() if k!="pending"}
        return dict(answer="\n".join(lines)+"\nNo valid saved formula matched these inputs. No result was computed.",steps=["Saved skill lookup","Rejected stored formula"]),new_context
    if not (provided & all_keys) and not name_mention:
        return None
    new_context={k:v for k,v in context.items() if k!="pending"}
    reply=capabilities.gap_reply(c,text,values,entries,workflows,propose=False)
    return reply,new_context

def workflow_summary(wf):
    plan=wf["plan"]
    out=f"{wf['name']}: {' -> '.join(plan['order'])}"
    out+="\nInputs needed: "+", ".join(plan["external"])
    label="Final output" if len(plan["final"])==1 else "Final outputs"
    out+=f"\n{label}: "+", ".join(plan["final"])
    if plan["suggested"]:
        out+="\nAvailable saved skills not included for: "+", ".join(plan["suggested"])
    return out

def workflow_command(c,words,context):
    ensure(c)
    if len(words)<2:
        raise ValueError("Use /workflow save name skill1 skill2, /workflow list, /workflow show name, /workflow run name key=value or /workflow delete name")
    action=words[1]
    if action=="list":
        entries=load_all(c);workflows=load_workflows(c,entries)
        if not workflows:return "No saved workflows. Use /workflow save name skill1 skill2."
        lines=[]
        for wf in workflows:
            if wf["error"]:lines.append(wf["name"]+" = [invalid workflow: "+wf["error"]+"]")
            else:lines.append(workflow_summary(wf).replace("\n"," | "))
        return "\n".join(lines)
    if action=="save":
        if len(words)<5:raise ValueError("Use /workflow save name skill1 skill2 (two or more saved skills).")
        name=syn.check(words[2]);members=words[3:]
        if len(members)<2:raise ValueError("A workflow needs two or more saved skills.")
        if len(set(members))!=len(members):raise ValueError("Choose distinct saved skills.")
        entries=load_all(c)
        if name in {e["name"] for e in entries}:
            raise ValueError("Name already used by a saved tool. Choose another.")
        if c.execute("SELECT 1 FROM workflows WHERE name=?",(name,)).fetchone():
            raise ValueError("Workflow name already saved. Choose another.")
        try:
            if c.execute("SELECT 1 FROM proposals WHERE name=?",(name,)).fetchone():
                raise ValueError("Name is already reserved by a proposal. Drop it with /proposals drop "+name+" first.")
        except sqlite3.OperationalError:
            pass
        plan=workflow_plan(entries,members)
        steps=plan["order"]
        try:c.execute("INSERT INTO workflows VALUES(?,?)",(name,json.dumps(steps)))
        except sqlite3.IntegrityError:raise ValueError("Workflow name already saved. Choose another.")
        out="Saved workflow "+name+": "+" -> ".join(steps)
        out+="\nInputs needed: "+", ".join(plan["external"])
        label="Final output" if len(plan["final"])==1 else "Final outputs"
        out+=f"\n{label}: "+", ".join(plan["final"])
        if plan["suggested"]:
            out+="\nExternal input(s) also match saved skills not included: "+", ".join(plan["suggested"])+"."
        return out
    if action=="show":
        if len(words)!=3:raise ValueError("Use /workflow show name")
        name=syn.check(words[2]);entries=load_all(c)
        wf=next((w for w in load_workflows(c,entries) if w["name"]==name),None)
        if not wf:raise ValueError("Unknown workflow. Try /workflow list")
        if wf["error"]:raise ValueError("Stored workflow failed its checks: "+wf["error"])
        plan=wf["plan"]
        lines=[f"Workflow {name}","Dependency order: "+" -> ".join(plan["order"])]
        for m in plan["order"]:
            entry=plan["by_name"][m]
            lines.append(f"  {m} = {entry['formula']} (needs {', '.join(sorted(entry['keys']))})")
        lines.append("Inputs needed: "+", ".join(plan["external"]))
        lines.append("Final output(s): "+", ".join(plan["final"]))
        if plan["suggested"]:
            lines.append("Available saved skills not included: "+", ".join(plan["suggested"]))
        return "\n".join(lines)
    if action=="run":
        if len(words)<4:raise ValueError("Use /workflow run name key=value ...")
        name=syn.check(words[2]);entries=load_all(c)
        wf=next((w for w in load_workflows(c,entries) if w["name"]==name),None)
        if not wf:raise ValueError("Unknown workflow. Try /workflow list")
        if wf["error"]:raise ValueError("Stored workflow failed its checks: "+wf["error"])
        values=parse_assignments(words[3:])
        plan=wf["plan"];external=set(plan["external"]);provided=set(values)
        if provided!=external:
            problems=[]
            missing=sorted(external-provided);extra=sorted(provided-external)
            if missing:problems.append("missing "+", ".join(missing))
            if extra:problems.append("extra "+", ".join(extra))
            raise ValueError("Expected inputs: "+", ".join(sorted(external))+" ("+"; ".join(problems)+")")
        reply,_=workflow_reply(name,plan,values)
        return reply["answer"]
    if action=="delete":
        if len(words)!=3:raise ValueError("Use /workflow delete name")
        name=syn.check(words[2])
        removed=c.execute("DELETE FROM workflows WHERE name=?",(name,)).rowcount
        if not removed:raise ValueError("Unknown workflow. Try /workflow list")
        return "Deleted workflow "+name+". Saved skills are unchanged."
    raise ValueError("Use /workflow save name skill1 skill2, /workflow list, /workflow show name, /workflow run name key=value or /workflow delete name")

def command(c,q,context,infer):
    ensure(c)
    words=q.split()
    op=words[0]
    if op=="/help":
        if len(words)!=1:
            raise ValueError("Use /help")
        import assistant
        return assistant.HELP_TEXT
    if op in ("/alias","/aliases"):
        import assistant
        return assistant.alias_command(c,words)
    if op in ("/history","/versions","/tests","/verify","/repair","/approve","/rollback"):
        import versions
        return versions.command(c,words,context,infer)
    if op in ("/propose","/proposals","/diagnose"):
        import capabilities
        return capabilities.command(c,words)
    if op in ("/workflow","/workflows"):
        return workflow_command(c,words,context)
    if op=="/tools":
        lines=[]
        for name,raw in c.execute("SELECT name,tree FROM skills ORDER BY name"):
            try:lines.append(name+" = "+syn.show(json.loads(raw)))
            except Exception:lines.append(name+" = [unreadable stored formula]")
        return "\n".join(lines) or "Learn a formula, then use /save name."
    if len(words)<2:raise ValueError("Supply a tool name.")
    name=syn.check(words[1])
    if op=="/save" and len(words)==2:
        if c.execute("SELECT 1 FROM workflows WHERE name=?",(name,)).fetchone():
            raise ValueError("Name already used by a workflow. Choose another.")
        if "csv" not in context:raise ValueError("Learn a formula in this chat first.")
        rows=transfer.read(context["csv"])
        proposal_inputs=None
        try:raw=c.execute("SELECT contract FROM proposals WHERE name=?",(name,)).fetchone()
        except sqlite3.OperationalError:raw=None
        if raw:
            import capabilities
            try:contract=capabilities.validate_contract(json.loads(raw[0]),name)
            except Exception as exc:
                raise ValueError("Stored proposal "+name+" failed its checks. Drop it with /proposals drop "+name+" before saving.") from exc
            proposal_inputs=set(contract["inputs"])
            actual=set(rows[0])-{"target"}
            if actual!=proposal_inputs:
                raise ValueError("Proposal "+name+" expects inputs: "+", ".join(sorted(proposal_inputs))+
                                 "; supplied: "+", ".join(sorted(actual))+". Nothing was saved and the proposal remains.")
        tree=infer(rows)
        validate(tree,rows)
        try:c.execute("INSERT INTO skills VALUES(?,?,?)",(name,json.dumps(tree),json.dumps(rows)))
        except sqlite3.IntegrityError:raise ValueError("Name already saved. Choose another.")
        import versions
        versions.record_initial(c,name,tree,rows)
        retired=0
        if proposal_inputs is not None:
            retired=c.execute("DELETE FROM proposals WHERE name=?",(name,)).rowcount
        answer="Saved "+name+" = "+syn.show(tree)+" · checked against "+str(len(rows))+" supplied examples."
        if retired:
            answer+=" Proposal "+name+" retired because the tool is now saved."
        return answer
    if op!="/run":raise ValueError("Use /save name, /tools or /run name x=2")
    tree,rows=load_skill(c,name)
    keys=set(NAME_RE.findall(syn.show(tree)))
    values=parse_assignments(words[2:])
    if set(values)!=keys:raise ValueError("Expected: "+", ".join(sorted(keys)))
    return name+" = "+str(syn.value(tree,values))
