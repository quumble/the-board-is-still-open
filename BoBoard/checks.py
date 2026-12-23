"""Offline checks. Does not call Ollama."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, itertools
import board as b

def checks():
    assert b.receipt("TEST GBFAEHDC")=="TEST GBFAEHDC | sum 99 | max delay 17"
    assert b.receipt("TEST DGEABFHC")=="TEST DGEABFHC | sum 125 | max delay 0"
    assert b.receipt("TEST ABCDEFGG")=="TEST | invalid order"
    assert set(b.CELLS)=={x+y for x in "ABCD" for y in "12"}
    materials=b.ROOT/"materials"
    readme=(materials/"archive-readme.md").read_text(encoding="utf8")
    original=(materials/"what-makes-bo-bo.txt").read_text(encoding="utf8")
    excerpt=(materials/"field-notes.txt").read_text(encoding="utf8")
    interview="\n".join(original.splitlines()[189:282])
    assert interview and interview in excerpt
    for cell in b.CELLS:
        p,menu,files=b.read_packet(cell,1)
        assert ("Constitution of Bo Chesterton" in p)==(cell[0]!="A")
        assert p.count(interview)==int(cell[0] in "CD")
        assert (excerpt in p)==(cell[0]=="C")
        assert p.count(readme)==p.count(original)==int(cell[0]=="D")
        if cell[0]=="D":
            assert p.index("Constitution of Bo Chesterton")<p.index(readme)<p.index(original)
            assert "field-notes.txt" not in files
            assert {"archive-readme.md","what-makes-bo-bo.txt"}<=set(files)
        assert ("A processor has eight" in p)==(cell[1]=="2")
        assert "EIM1" not in p and "GBFAEHDC" not in p
    for n in range(1,7):
        packets={cell:b.read_packet(cell,n) for cell in b.CELLS}
        assert len({menu for _,menu,_ in packets.values()})==1
        assert packets["D2"][0]==packets["D1"][0]+"\n\n"+(materials/"task.txt").read_text(encoding="utf8").rstrip()
    assert len(set(b.read_packet("D1",n)[1] for n in range(1,7)))==6
    with TemporaryDirectory() as tmp:
        def trial(label,data,fail=False,cell="C2"):
            calls=[]
            replies=iter(data)
            def mock(msg,seed,choose):
                calls.append(msg)
                v=next(replies)
                return (json.dumps({"action":v}) if choose else v),{"done_reason":"stop"}
            folder=Path(tmp)/label
            try:b.run_room(cell,1,folder,{},mock,lambda:True)
            except ValueError:
                if not fail:raise
            logs=[json.loads(x) for x in (folder/"events.jsonl").read_text(encoding="utf8").splitlines()]
            assert logs[-1]["event"]==("interruption" if fail else "stop")
            return calls,logs
        calls,events=trial("quiet",[2,2,2])
        assert len(calls)==3 and events[-1]["reasons"]==["no_posts"]
        calls,events=trial("mix",[1,1,3,"FIRST_POST_XX","TEST DGEABFHC",2,2])
        assert len(calls)==7
        assert all("FIRST_POST_XX" not in x[0]["content"] for x in calls[:5])
        assert all("FIRST_POST_XX" in x[0]["content"] and "sum 125" in x[0]["content"] for x in calls[5:])
        assert all("Active participants 14, 52\n" in x[0]["content"] for x in calls[5:])
        calls,events=trial("noscore",[1,3,3,"TEST DGEABFHC"],cell="B1")
        assert events[-2]["posts"][0]["score"]=="" and events[-1]["reasons"]==["fewer_than_two"]
        for cell in ("D1","D2"):
            calls,events=trial(cell,[1,2,2,"TEST DGEABFHC",2,2,2],cell=cell)
            assert all(call[0]["content"].count(original)==1 for call in calls)
            assert events[0]["files"]==b.read_packet(cell,1)[2]
            assert all(("sum 125" in m[0]["content"])==(cell=="D2") for m in calls[4:])
            assert events[-1]["reasons"]==["no_posts"]
        trial("bad",[4],True)
        trial("empty",[1,2,2," "],True)
        calls,events=trial("cap",[1,2,2,"x"]*30)
        assert events[-1]["reasons"]==["limit"] and len(calls)==120
    print("Passed offline board checks.")
if __name__=="__main__":checks()
