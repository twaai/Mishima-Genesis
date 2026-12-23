import sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path

AREA="width,height,target\n2,3,6\n4,5,20\n6,7,42\n3,8,24"
USABLE="width,height,waste,target\n7,8,3,53\n2,10,1,19\n5,3,6,9\n4,12,2,46\n8,3,5,19"
USABLE_AREA="area,waste,target\n56,3,53\n20,1,19\n15,6,9\n48,2,46\n24,5,19"
NET="price,units,refund,target\n5,3,2,13\n4,6,5,19\n10,2,7,13\n3,7,1,20\n6,4,3,21"
REV_TOOL="revenue,other,target\n1,2,3\n2,3,5\n3,4,7\n4,5,9"

def send(db,prompt,sid=""):
    import workspace
    return workspace.session(db,dict(action="send",prompt=prompt,id=sid))

class ConversationTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"conversation.sqlite"

    def answer(self,prompt,sid=""):
        return send(self.db,prompt,sid)["history"][-1]["answer"]

    def save(self,csv,name):
        chat=send(self.db,csv)
        self.assertIn("Saved "+name,self.answer("/save "+name,chat["id"]))
        return chat["id"]

    def test_alias_commands_and_validation(self):
        fresh=Path(self.db.parent)/"fresh.sqlite"
        with self.assertRaisesRegex(ValueError,"Save a formula before adding aliases"):
            send(fresh,"/alias revenue price")
        self.save(NET,"net_price")
        self.assertIn("No aliases",self.answer("/alias"))
        self.assertIn("No aliases",self.answer("/alias list"))
        self.assertIn("Alias revenue -> price saved.",self.answer("/alias revenue price"))
        self.assertIn("already saved",self.answer("/alias revenue price"))
        listed=self.answer("/alias list")
        self.assertIn("Saved aliases:",listed)
        self.assertIn("revenue -> price",listed)
        self.assertIn("revenue -> price",self.answer("/aliases"))
        self.assertIn("Updated alias revenue -> units (was price).",self.answer("/alias revenue units"))
        self.assertIn("revenue -> units",self.answer("/alias list"))
        self.assertIn("Removed alias revenue.",self.answer("/alias remove revenue"))
        with self.assertRaisesRegex(ValueError,"Unknown alias: revenue"):
            self.answer("/alias remove revenue")
        with self.assertRaisesRegex(ValueError,"common word"):
            self.answer("/alias the price")
        with self.assertRaisesRegex(ValueError,"already an input field"):
            self.answer("/alias price units")
        with self.assertRaisesRegex(ValueError,"Unknown input field for alias: nope"):
            self.answer("/alias revenue nope")
        with self.assertRaisesRegex(ValueError,"Use lowercase alias names"):
            self.answer("/alias Revenue price")
        with self.assertRaisesRegex(ValueError,"Use /alias alias field"):
            self.answer("/alias bad")
        self.assertIn("No aliases to clear.",self.answer("/alias clear"))
        self.answer("/alias revenue price")
        self.answer("/alias qty units")
        self.assertEqual(self.answer("/alias clear"),"Cleared all aliases.")
        self.assertIn("No aliases",self.answer("/alias list"))

    def test_alias_routing_conflicts_and_shadowing(self):
        self.save(NET,"net_price")
        self.answer("/alias revenue price")
        first=self.answer("revenue 8, units 3, refund 2")
        self.assertIn("Used saved formula net_price = ((price * units) - refund)",first)
        self.assertIn("Matched inputs from your message: price=8, refund=2, units=3",first)
        self.assertIn("Result: 22",first)
        self.assertIn("Result: 19",self.answer("revenue=4, units=5, refund=1"))
        conflict=self.answer("revenue 5, price 6, units 3, refund 2")
        self.assertIn("Conflicting values",conflict)
        self.assertIn("price",conflict)
        self.assertNotIn("Result:",conflict)
        merged=self.answer("revenue 5, price 5, units 3, refund 2")
        self.assertIn("Matched inputs from your message: price=5, refund=2, units=3",merged)
        self.assertIn("Result: 13",merged)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("INSERT INTO aliases VALUES('Bad Name','price')")
        repaired=self.answer("/alias list")
        self.assertIn("revenue -> price",repaired)
        self.assertIn("[invalid alias row]",repaired)
        self.assertIn("Result: 13",self.answer("revenue 5, units 3, refund 2"))
        self.save(REV_TOOL,"rev_tool")
        shadowed=self.answer("revenue 7, other 2")
        self.assertIn("Used saved formula rev_tool = (other + revenue)",shadowed)
        self.assertIn("Result: 9",shadowed)

    def test_followups_recall_and_memory_guards(self):
        self.save(USABLE,"usable_area")
        started=send(self.db,"width 12, height 9 and waste 7")
        sid=started["id"]
        self.assertIn("Result: 101",started["history"][-1]["answer"])
        same=send(self.db,"same formula with width 10",sid)["history"][-1]["answer"]
        self.assertIn("Used saved formula usable_area = ((height * width) - waste)",same)
        self.assertIn("Matched inputs from your message: height=9, waste=7, width=10",same)
        self.assertIn("Result: 83",same)
        self.assertIn("No new formula was fitted",same)
        self.assertIn("Result: 85",self.answer("again, waste 5",sid))
        self.assertIn("Result: 35",self.answer("what if height is 4?",sid))
        self.assertIn("Result: 19",self.answer("change width to 6",sid))
        self.assertIn("Result: 23",self.answer("same formula with width 7",sid))
        self.assertIn("Result: 23",self.answer("again",sid))
        recalled=self.answer("what was my last result?",sid)
        self.assertIn("Your last result was 23.",recalled)
        self.assertIn("Formula: usable_area = ((height * width) - waste)",recalled)
        self.assertIn("Inputs: height=4, waste=5, width=7",recalled)
        self.assertIn("Computation: ((4 * 7) - 5) = 23",recalled)
        self.assertIn("Your last result was 23.",self.answer("what did you get?",sid))
        extra=self.answer("reuse that with width 10 depth 4",sid)
        self.assertIn("extra input(s): depth",extra)
        self.assertNotIn("Result:",extra)
        self.assertIn("Your last result was 23.",self.answer("what was my last result?",sid))
        self.assertIn("In offline mode",self.answer("explain gravity",sid))
        fresh=send(self.db,"same formula with width 10")["history"][-1]["answer"]
        self.assertNotIn("Result:",fresh)
        self.assertIn("needs",fresh)
        self.assertIn("offline mode",self.answer("again"))
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("UPDATE skills SET tree=? WHERE name='usable_area'",('["+","height","width"]',))
        damaged=self.answer("same formula with width 10",sid)
        self.assertIn("Rejected damaged saved formula(s): usable_area",damaged)
        self.assertNotIn("Result:",damaged)
        recall_damaged=self.answer("what was my last result?",sid)
        self.assertIn("could not read the saved formula usable_area",recall_damaged)
        self.assertNotIn("Result:",recall_damaged)

    def test_bare_value_clarification_saved_and_workflow(self):
        self.save(USABLE,"usable_area")
        first=send(self.db,"I have width 12 and height 9.")
        self.assertIn("needs: waste",first["history"][-1]["answer"])
        reply=send(self.db,"7",first["id"])["history"][-1]["answer"]
        self.assertIn("Result: 101",reply)
        self.assertIn("Matched inputs from your message: height=9, waste=7, width=12",reply)
        second=send(self.db,"I have width 10 and height 4.")
        self.assertNotIn("Result:",second["history"][-1]["answer"])
        self.assertIn("Result: 34",send(self.db,"it's 6",second["id"])["history"][-1]["answer"])
        self.save(AREA,"area")
        self.save(USABLE_AREA,"usable_area_chain")
        self.answer("/workflow save build_area area usable_area_chain")
        flow=send(self.db,"Use build_area with width 12 and height 9.")
        self.assertIn("needs inputs",flow["history"][-1]["answer"])
        done=send(self.db,"7",flow["id"])["history"][-1]["answer"]
        self.assertIn("1. area = (height * width)",done)
        self.assertIn("2. usable_area_chain = (area - waste)",done)
        self.assertIn("Result: usable_area_chain = 101",done)

    def test_bare_value_when_two_fields_missing_asks_for_names(self):
        self.save(USABLE,"usable_area")
        first=send(self.db,"width 12")
        self.assertIn("needs: height, waste",first["history"][-1]["answer"])
        again=send(self.db,"5",first["id"])["history"][-1]["answer"]
        self.assertIn("I still need integer values for: height, waste.",again)
        self.assertIn("Please reply with names and values",again)
        self.assertNotIn("Result:",again)
        done=send(self.db,"height 9, waste 7",first["id"])["history"][-1]["answer"]
        self.assertIn("Result: 101",done)
        self.assertIn("offline mode",self.answer("7"))

    def test_smalltalk_help_saved_tools_and_offline_guard(self):
        hello=self.answer("Hello")
        self.assertIn("Hello. I am Mishima Genesis",hello)
        self.assertIn("local offline assistant",hello)
        self.assertIn("local offline assistant",self.answer("hi there"))
        self.assertIn("You're welcome",self.answer("Thank you!"))
        self.assertIn("You're welcome",self.answer("Thanks a lot"))
        help_reply=self.answer("What can you do?")
        self.assertIn("local, deterministic assistant",help_reply)
        self.assertIn("/alias revenue price",help_reply)
        self.assertIn("same formula with width 10",self.answer("/help"))
        self.assertIn("not a general chatbot",self.answer("who are you?"))
        self.assertIn("Running locally and ready",self.answer("How are you?"))
        self.assertIn("No saved tools yet",self.answer("what did I save?"))
        self.assertIn("do not have a saved-formula result",self.answer("what was my last result?"))
        self.assertIn("In offline mode",self.answer("How does gravity work?"))
        self.save(AREA,"area")
        self.save(USABLE_AREA,"usable_area")
        self.answer("/workflow save build_area area usable_area")
        listed=self.answer("what did I save?")
        self.assertIn("Saved tools in this local database:",listed)
        self.assertIn("- area = (height * width)",listed)
        self.assertIn("- usable_area = (area - waste)",listed)
        self.assertIn("Saved workflows:",listed)
        self.assertIn("- build_area: area -> usable_area",listed)
        self.assertIn("- area = (height * width)",self.answer("list my saved tools"))
        self.assertIn("Result: usable_area = 101",self.answer("Use build_area with width 12, height 9 and waste 7."))
        self.assertIn("In offline mode",self.answer("In offline mode can you plan a birthday party?"))

    def test_package_and_prior_chat_still_work(self):
        self.save(USABLE,"usable_area")
        reply=send(self.db,"I have width 12, height 9 and waste 7.")
        exported=send(self.db,"Turn that into a Python module.",reply["id"])["history"][-1]
        self.assertTrue(exported["archive"])
        steps=exported["steps"]
        self.assertIn("Saved skill: usable_area",steps)
