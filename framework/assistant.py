"""Deterministic local conversation helpers: personal input aliases, follow-ups and small talk."""
import re
import synthesis as syn

ALIAS_TABLE="CREATE TABLE IF NOT EXISTS aliases(alias TEXT PRIMARY KEY,field TEXT)"
GREETING_RE=re.compile(r"^(?:hi|hello|hey|hiya|good (?:morning|afternoon|evening))(?: (?:mishima|genesis|there))?$")
THANKS_RE=re.compile(r"^(?:thanks|thank you|thanks a lot|thank you very much|cheers|great|nice one|perfect)(?: (?:mishima|genesis))?$")
IDENTITY_RE=re.compile(r"^(?:who are you|what are you)(?: (?:mishima|genesis))?$")
HOW_ARE_YOU_RE=re.compile(r"^(?:how are you|how are you doing|how's it going)(?: (?:mishima|genesis))?$")
HELP_RE=re.compile(r"^(?:help|what can you do|what do you do|what are your capabilities|commands|what commands are there|how do i use (?:this|you|mishima))$")
SAVED_RE=re.compile(r"^(?:what did i save|what have i saved|what (?:tools|formulas|skills) (?:do i have|are saved|have you saved|do you have)|"
                    r"list (?:my )?(?:saved )?(?:tools|formulas|skills)|my (?:saved )?(?:tools|formulas|skills)|"
                    r"show (?:my )?saved (?:tools|formulas|skills))$")
LAST_RESULT_RE=re.compile(r"^(?:what(?:'s| is| was) (?:my |the )?(?:last|previous) (?:result|answer)|"
                          r"what did (?:you|that) (?:get|give|say)|what was that result|last result|"
                          r"(?:show|repeat) (?:my |the )?(?:last|previous) result)$")
FOLLOWUP_CUE=re.compile(r"\b(?:same|again|reuse|repeat|change|instead|what\s+if|what\s+about|how\s+about|now\s+with)\b|"
                        r"\b(?:use|try|do)\s+(?:that|it|this)\b",re.I)
REPEAT_ONLY=re.compile(r"^(?:please\s+)?(?:do\s+that\s+again|again|repeat(?:\s+that)?|same(?:\s+again)?)(?:\s+please)?[.!]?$",re.I)
BARE_VALUE=re.compile(r"^\s*(?:it(?:'s|\s+is)\s+|=\s*)?(-?[0-9]{1,15})\s*[.!]?\s*$",re.I)

GREETING_TEXT=("Hello. I am Mishima Genesis, a local offline assistant. Send labeled integer CSV examples to learn a formula, "
               "or give named integers to reuse a saved one. Say /help for the full list.")
THANKS_TEXT="You're welcome. Everything here stays in your local chat database."
IDENTITY_TEXT=("I am Mishima Genesis, a deterministic local assistant for formula fitting, saved-tool reuse, workflows and "
               "small Python project exports. I am not a general chatbot; open-ended questions need Model chat.")
HOW_ARE_YOU_TEXT="Running locally and ready. Send CSV examples or saved-formula inputs whenever you like."
NO_SAVED_TEXT="No saved tools yet. Send labeled CSV examples, then /save name."
LAST_NONE_TEXT=("I do not have a saved-formula result in this chat yet. Give named integer inputs such as "
                "\"width 12, height 9 and waste 7\".")
HELP_TEXT=("Mishima Genesis is a local, deterministic assistant for arithmetic formulas and small Python projects.\n"
           "Try:\n"
           "- Send labeled integer CSV examples to fit a formula, then /save name.\n"
           "- Give named integer inputs like \"width 12, height 9 and waste 7\" to reuse a saved formula.\n"
           "- Say \"same formula with width 10\" or \"again, waste 5\" to adjust the last reused formula.\n"
           "- Use /alias revenue price to teach a personal input name; /alias list shows aliases.\n"
           "- Ask \"what did I save?\" or \"what was my last result?\".\n"
           "- Use /workflow, /history, /tests, /verify, /repair and /propose for saved tools and versions.\n"
           "- /help shows this list. Open-ended questions need Model chat with a configured model.")


def ensure(c):
    c.execute(ALIAS_TABLE)


def _name_ok(name):
    try:
        syn.check(name)
    except ValueError:
        return False
    return True


def _normal(text):
    return re.sub(r"[.!?]+$","",re.sub(r"\s+"," ",text.strip().lower())).strip()


def alias_rows(c):
    ensure(c)
    rows=[]
    for alias,field in c.execute("SELECT alias,field FROM aliases ORDER BY alias"):
        valid=(isinstance(alias,str) and isinstance(field,str)
               and _name_ok(alias) and _name_ok(field) and alias!=field)
        rows.append(dict(alias=str(alias),field=str(field),valid=valid))
    return rows


def load_aliases(c,entries=None):
    if entries is None:
        import registry
        entries=registry.load_all(c)
    fields=set().union(*(e["keys"] for e in entries)) if entries else set()
    return {row["alias"]:row["field"] for row in alias_rows(c)
            if row["valid"] and row["alias"] not in fields}


def apply_aliases(values,conflicts,aliases):
    if not aliases:
        return values,conflicts
    grouped={};order=[]
    for raw,value in values.items():
        canon=aliases.get(raw,raw)
        if canon not in grouped:
            grouped[canon]=[];order.append(canon)
        if value not in grouped[canon]:
            grouped[canon].append(value)
    for raw,numbers in conflicts:
        canon=aliases.get(raw,raw)
        if canon not in grouped:
            grouped[canon]=[];order.append(canon)
        for value in numbers:
            if value not in grouped[canon]:
                grouped[canon].append(value)
    out={};out_conflicts=[]
    for canon in order:
        if len(grouped[canon])==1:
            out[canon]=grouped[canon][0]
        else:
            out_conflicts.append((canon,grouped[canon]))
    return out,out_conflicts


def _list_aliases(c):
    rows=alias_rows(c)
    if not rows:
        return "No aliases. Use /alias alias field, for example /alias revenue price."
    lines=["Saved aliases:"]
    for row in rows:
        lines.append(row["alias"]+" -> "+row["field"] if row["valid"] else "[invalid alias row]")
    return "\n".join(lines)


def alias_command(c,words):
    import registry
    ensure(c)
    if words[0]=="/aliases":
        if len(words)==1:
            return _list_aliases(c)
        raise ValueError("Use /alias list, /alias alias field, /alias remove alias or /alias clear.")
    if len(words)==1 or (len(words)==2 and words[1] in ("list","ls","show")):
        return _list_aliases(c)
    action=words[1]
    if action in ("remove","drop","delete"):
        if len(words)!=3:
            raise ValueError("Use /alias remove alias")
        alias=words[2]
        removed=c.execute("DELETE FROM aliases WHERE alias=?",(alias,)).rowcount
        if not removed:
            raise ValueError("Unknown alias: "+alias)
        return "Removed alias "+alias+"."
    if action=="clear":
        if len(words)!=2:
            raise ValueError("Use /alias clear")
        removed=c.execute("DELETE FROM aliases").rowcount
        return "Cleared all aliases." if removed else "No aliases to clear."
    args=words[2:] if action=="set" else words[1:]
    if len(args)!=2:
        raise ValueError("Use /alias alias field, /alias list, /alias remove alias or /alias clear.")
    alias,field=args
    if not _name_ok(alias):
        raise ValueError("Use lowercase alias names like revenue (letters, digits, underscores; not target).")
    if alias in registry.STOP_NAMES:
        raise ValueError("Choose an alias that is not a common word like it, the or that.")
    entries=registry.load_all(c)
    fields=set().union(*(e["keys"] for e in entries)) if entries else set()
    if not fields:
        raise ValueError("Save a formula before adding aliases.")
    if not _name_ok(field) or field not in fields:
        raise ValueError("Unknown input field for alias: "+field+". Saved formula input fields: "+", ".join(sorted(fields))+".")
    if alias in fields:
        raise ValueError(alias+" is already an input field; choose a new alias word.")
    previous=c.execute("SELECT field FROM aliases WHERE alias=?",(alias,)).fetchone()
    if previous and previous[0]==field:
        return "Alias "+alias+" -> "+field+" is already saved."
    c.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)",(alias,field))
    if previous:
        return f"Updated alias {alias} -> {field} (was {previous[0]})."
    return f"Alias {alias} -> {field} saved."


def _selected(context):
    if not isinstance(context,dict):
        return None
    selected=context.get("selected")
    if not isinstance(selected,dict):
        return None
    name=selected.get("name");inputs=selected.get("inputs")
    if not isinstance(name,str) or not isinstance(inputs,dict) or not _name_ok(name):
        return None
    if not all(isinstance(k,str) and _name_ok(k) and type(v) is int and abs(v)<10**15 for k,v in inputs.items()):
        return None
    return name,dict(inputs)


def try_followup(c,text,values,conflicts,context,entries=None):
    import registry
    chosen=_selected(context)
    if not chosen:
        return None
    name,previous=chosen
    if conflicts:
        return None
    if not values:
        if not REPEAT_ONLY.fullmatch(text.strip()):
            return None
    elif not FOLLOWUP_CUE.search(text):
        return None
    if entries is None:
        entries=registry.load_all(c)
    if any(registry.mentioned(text,e["name"]) and e["name"]!=name for e in entries):
        return None
    context=dict(context or {})
    base={k:v for k,v in context.items() if k!="pending"}
    try:
        tree,rows=registry.load_skill(c,name)
    except ValueError as exc:
        message=str(exc)
        if "Unknown tool" in message:
            new_context={k:v for k,v in base.items() if k!="selected"}
            return (dict(answer="That saved formula is no longer available. No result was computed.",
                         steps=["Saved skill follow-up"]),new_context)
        return (dict(answer="Rejected damaged saved formula(s): "+name+" ("+message+"). No result was computed.",
                     steps=["Saved skill follow-up","Rejected stored formula"]),base)
    keys=set(registry.NAME_RE.findall(syn.show(tree)))
    extra=sorted(set(values)-keys)
    if extra:
        answer=(f"Saved formula {name} uses: {', '.join(sorted(keys))}; extra input(s): {', '.join(extra)}. "
                "I did not discard extra inputs, so no result was computed.")
        return dict(answer=answer,steps=["Saved skill follow-up","Extra inputs rejected"]),base
    merged={k:v for k,v in previous.items() if k in keys}
    merged.update(values)
    missing=sorted(keys-set(merged))
    if missing:
        new_context=dict(base)
        new_context["pending"]=dict(kind="missing",inputs=merged,needed=missing,names=[name])
        answer=(f"Saved formula {name} needs: {', '.join(missing)}.\n"
                f"Please provide integer values for: {', '.join(missing)}.")
        return dict(answer=answer,steps=["Saved skill follow-up","Missing inputs"]),new_context
    entry=dict(name=name,tree=tree,rows=rows,keys=keys,formula=syn.show(tree))
    reply,new_context=registry.result_reply(entry,merged)
    if "csv" in context:
        new_context["csv"]=context["csv"]
    return reply,new_context


def _last_result_reply(context,connection):
    chosen=_selected(context)
    if not chosen:
        return dict(answer=LAST_NONE_TEXT,steps=["Local assistant"])
    name,inputs=chosen
    if connection is None:
        return dict(answer="I need the local database to verify the last saved formula.",steps=["Local assistant"])
    import registry
    try:
        tree,rows=registry.load_skill(connection,name)
    except ValueError as exc:
        if "Unknown tool" in str(exc):
            return dict(answer=f"Your last result used {name}, but that saved formula is no longer available.",
                        steps=["Local assistant"])
        return dict(answer=f"I could not read the saved formula {name} for your last result: {exc}",
                    steps=["Local assistant","Rejected stored formula"])
    keys=set(registry.NAME_RE.findall(syn.show(tree)))
    filtered={k:v for k,v in inputs.items() if k in keys}
    if set(filtered)!=keys:
        return dict(answer=f"Your last inputs no longer match the saved formula {name}. Give named inputs again.",
                    steps=["Local assistant"])
    result=syn.value(tree,filtered)
    if result.bit_length()>4096:
        raise ValueError("Result too large.")
    shown=", ".join(f"{k}={filtered[k]}" for k in sorted(filtered))
    computation=registry.render(tree,filtered)
    answer=(f"Your last result was {result}.\n"
            f"Formula: {name} = {syn.show(tree)}\n"
            f"Inputs: {shown}\n"
            f"Computation: {computation} = {result}")
    return dict(answer=answer,steps=["Local assistant"])


def _saved_tools_reply(connection):
    if connection is None:
        return dict(answer="I need the local database to list saved tools.",steps=["Local assistant"])
    import registry
    entries=registry.load_all(connection)
    workflows=registry.load_workflows(connection,entries)
    if not entries and not workflows:
        return dict(answer=NO_SAVED_TEXT,steps=["Local assistant"])
    lines=[]
    if entries:
        lines.append("Saved tools in this local database:")
        for entry in entries:
            if entry["error"]:
                lines.append("- "+entry["name"]+" = [damaged: "+entry["error"]+"]")
            else:
                lines.append("- "+entry["name"]+" = "+entry["formula"])
    else:
        lines.append(NO_SAVED_TEXT)
    if workflows:
        lines.append("Saved workflows:")
        for wf in workflows:
            if wf["error"]:
                lines.append("- "+wf["name"]+" = [invalid workflow: "+wf["error"]+"]")
            else:
                lines.append("- "+wf["name"]+": "+" -> ".join(wf["plan"]["order"]))
    return dict(answer="\n".join(lines),steps=["Local assistant"])


def smalltalk(q,context,connection):
    text=_normal(q)
    if LAST_RESULT_RE.fullmatch(text):
        return _last_result_reply(context,connection)
    if SAVED_RE.fullmatch(text):
        return _saved_tools_reply(connection)
    if HELP_RE.fullmatch(text):
        return dict(answer=HELP_TEXT,steps=["Local assistant"])
    if GREETING_RE.fullmatch(text):
        return dict(answer=GREETING_TEXT,steps=["Local assistant"])
    if THANKS_RE.fullmatch(text):
        return dict(answer=THANKS_TEXT,steps=["Local assistant"])
    if IDENTITY_RE.fullmatch(text):
        return dict(answer=IDENTITY_TEXT,steps=["Local assistant"])
    if HOW_ARE_YOU_RE.fullmatch(text):
        return dict(answer=HOW_ARE_YOU_TEXT,steps=["Local assistant"])
    return None
