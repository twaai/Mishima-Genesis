from text_rules import infer,apply,rows
from pathlib import Path
import json
rule=infer(list(rows(Path("support.jsonl"))))
samples=[
("Please resend the invoice","Billing"),
("Parcel is late","Delivery"),
("I cannot sign in","Accounts"),
("The bill is wrong","Billing"),
("My shipment never arrived","Delivery"),
("Not an invoice issue. I cannot sign in","Accounts"),
("The login works fine. My shipment is missing","Delivery"),
("Login works, please resend the invoice","Billing"),
("login stopped working","Accounts"),
("My parcel was delivered but the bill is wrong","Billing")]
totals=dict(correct=0,review=0,wrong=0)
for i,(note,label) in enumerate(samples):
    text=f"Ref ab-{900+i} | A{i}@Example.org | {note}"
    out=apply(rule,text).get("record",{}).get("queue")
    key="review" if not out else "correct" if out==label else "wrong"
    totals[key]+=1
    print(key,note,"| expected:",label,"| predicted:",out)
print(totals)
