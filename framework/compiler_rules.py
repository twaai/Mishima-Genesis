"""Compile a declarative routing policy into a Python package."""
import json
import re
from pathlib import Path

def compile_policy(spec):
    if set(spec) != {"name","template","fields","default","rules"} or spec["template"]!="routing":
        raise ValueError("Expected routing template, name, fields, default and rules")
    fields = spec["fields"]
    if not isinstance(fields,list) or not fields or not all(isinstance(x,str) and re.fullmatch("[a-z][a-z_]*",x) and x not in {"id","queue","rule"} for x in fields) or len(set(fields))!=len(fields):
        raise ValueError("Invalid fields")
    rules = spec["rules"]
    if not isinstance(rules,list) or not rules:
        raise ValueError("Supply at least one rule")
    def label(value):
        return isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9][ A-Za-z0-9_-]*",value)
    if not label(spec["default"]):
        raise ValueError("Invalid default")
    for i,r in enumerate(rules):
        if not isinstance(r,dict) or set(r)!={"when","queue","priority"} or type(r["priority"])!=int or not label(r["queue"]):
            raise ValueError(f"Invalid rule {i+1}")
        cond=r["when"]
        if not isinstance(cond,dict) or not cond or not all(k in fields and isinstance(v,str) and v.strip() for k,v in cond.items()):
            raise ValueError(f"Invalid conditions in rule {i+1}")
        for j,other in enumerate(rules[:i]):
            b=other["when"]
            if other["priority"]==r["priority"] and other["queue"]!=r["queue"] and all(cond[k].strip().casefold()==b[k].strip().casefold() for k in cond.keys() & b.keys()):
                raise ValueError(f"Conflicting rules {j+1} and {i+1}: choose distinct priorities")
    files=json.loads(Path(__file__).with_name("routing_template.json").read_text())["files"]
    files["routing/policy.py"]="POLICY = "+repr(spec)+"\n"
    return {"name":spec["name"],"files":files}
