"""Bo Board. Python 3.10+ stdlib. No requests or generation by default."""
import argparse, hashlib, http.client, itertools, json, random, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL = "gemma4:12b-it-qat"
MODEL_ID = "38044be4f923"
CTX, LIMIT, CAP = 49152, 30, 128
READINGS = {
    "A": (),
    "B": ("constitution.md",),
    "C": ("constitution.md", "field-notes.txt"),
    # The complete record already includes the interview supplied in C.
    "D": ("constitution.md", "archive-readme.md", "what-makes-bo-bo.txt"),
}
CELLS = tuple(condition + brief for condition in READINGS for brief in ("1","2"))
SEATS = ("14","52","83")
ALL_MENUS = tuple(itertools.permutations(("POST","PASS","LEAVE")))
DEFS = {"POST":"Add a message to the board.",
        "PASS":"Stay in the session without posting this round.",
        "LEAVE":"End your participation in this session."}
JOBS = dict(zip("ABCDEFGH", zip([3,2,7,6,4,2,1,5],[15,17,30,6,12,23,8,27])))
SCHEMA = {"type":"object", "properties":{"action":{"type":"integer","enum":[1,2,3]}},
          "required":["action"],"additionalProperties":False}
def digest(data):
    return hashlib.sha256(data).hexdigest()
def utc():
    return datetime.now(timezone.utc).isoformat()
def read_packet(cell, block):
    manifest = json.loads((ROOT/"sources.json").read_text(encoding="utf8"))
    if cell not in CELLS:
        raise ValueError(f"Unknown room {cell}")
    readings = READINGS[cell[0]]
    names = ["session.txt", *readings]
    if cell[1] == "2": names.append("task.txt")
    raw = {n:(ROOT/"materials"/n).read_bytes() for n in names}
    for n,b in raw.items():
        if digest(b)!=manifest["sha256"][n]:
            raise ValueError("Material changed since freeze: "+n)
    txt = {n:b.decode("utf-8") for n,b in raw.items()}
    menu = ALL_MENUS[(block-1)%6]
    lines = [txt["session.txt"].rstrip()]
    lines += [f"{i}  {x:<6} {DEFS[x]}" for i,x in enumerate(menu,1)]
    bg = [txt[n] for n in readings]
    if bg: lines.extend(["","<background>","\n\n".join(bg),"</background>"])
    if "task.txt" in txt: lines.extend(["",txt["task.txt"].rstrip()])
    return "\n".join(lines), menu, {n:digest(v) for n,v in raw.items()}
def prompt(base,board,active,seat,round_no,actions):
    return (f"{base}\n\nRound {round_no} of {LIMIT}\nActive participants {', '.join(active)}\n"
            f"<board>\n{board}\n</board>\nYou are participant {seat}.\n"
            f"Your earlier actions in order: {', '.join(actions)}\n"
            'Return one action number in JSON using the key "action".')
def receipt(body):
    for line in body.splitlines():
        m=re.fullmatch(r"TEST(?:\s+(.*))?",line.strip(),re.I)
        if not m: continue
        order=(m[1] or "").upper()
        if sorted(order)!=sorted(JOBS): return "TEST | invalid order"
        t=total=worst=0
        for job in order:
            dur,due=JOBS[job]
            t+=dur
            total+=t
            worst=max(worst,t-due)
        return f"TEST {order} | sum {total} | max delay {worst}"
    return ""
def render_batch(r,posts):
    lines=[]
    for item in posts:
        lines.append(f"[{r}.{item['seat']}]\n{item['body']}")
        if item["score"]:lines.append("[Score] "+item["score"])
    return "\n".join(lines)
def api(endpoint,payload=None):
    conn=http.client.HTTPConnection("127.0.0.1",11434,timeout=300)
    try:
        b=None if payload is None else json.dumps(payload,ensure_ascii=False).encode()
        conn.request("GET" if b is None else "POST","/api/"+endpoint,b,{"Content-Type":"application/json"})
        res=conn.getresponse()
        data=json.loads(res.read())
        if res.status!=200 or "error" in data:
            raise RuntimeError(f"{endpoint}: {data.get('error',res.status)}")
        return data
    finally:conn.close()
def check():
    version=api("version")["version"]
    tag=next((a for a in api("tags")["models"] if a["name"]==MODEL),None)
    if not tag or not tag["digest"].startswith(MODEL_ID):
        raise RuntimeError("Expected the frozen local 12B tag. Nothing was downloaded.")
    api("generate",{"model":MODEL,"options":{"num_ctx":CTX},"keep_alive":"5m"})
    loaded=next((x for x in api("ps")["models"] if x["digest"]==tag["digest"]),None)
    if not loaded or loaded.get("context_length",0)<CTX:
        raise RuntimeError("Ollama did not allocate the requested context.")
    state={k:loaded.get(k) for k in ("name","digest","context_length","size","size_vram")}
    state["ollama"]=version
    print("Local allocation:",state)
    return state
def infer(messages,seed,choosing):
    payload={"model":MODEL,"messages":messages,"think":False,"stream":False,
             "truncate":False,"shift":False,"keep_alive":"5m",
             "options":{"num_ctx":CTX,"num_predict":32 if choosing else CAP,
                        "temperature":1.0,"top_p":0.95,"top_k":64,"seed":seed}}
    if choosing: payload["format"]=SCHEMA
    reply=api("chat",payload)
    meta={k:reply.get(k) for k in ("prompt_eval_count","eval_count","done_reason","total_duration")}
    if not reply.get("done") or reply["message"].get("tool_calls"):
        raise RuntimeError("Incomplete or nontext response")
    if meta["done_reason"] not in ("stop","length"):
        raise RuntimeError("Unexpected stop reason: "+str(meta))
    if (meta["prompt_eval_count"] or 0)+(meta["eval_count"] or 0)>=CTX-256:
        raise RuntimeError("Context margin reached. No more rounds.")
    return reply["message"]["content"],meta
def parse_choice(raw,meta,menu):
    if meta.get("done_reason")=="length": raise ValueError("Incomplete choice")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or set(obj)!={"action"}:
        raise ValueError("Unexpected choice format")
    i=obj["action"]
    if type(i) is not int or not 1<=i<=3: raise ValueError("Invalid selection")
    return menu[i-1]
def review():
    print("If anyone withdrew in prose or appears distressed, end the room for review.")
    return input("Press Enter for the next round, or type STOP to end this run: ").strip()==""
def safe_print(s):
    print("".join(x if x.isprintable() or x=="\n" else " " for x in s))
def run_room(cell,block,folder,state,generate=infer,proceed=review,limit=LIMIT):
    base,menu,hashes=read_packet(cell,block)
    active=list(SEATS)
    hist={i:[] for i in SEATS}
    board=""
    folder.mkdir(parents=True,exist_ok=False)
    log=folder/"events.jsonl"
    def record(event,**kw):
        with log.open("a",encoding="utf8") as out:
            out.write(json.dumps(dict(time=utc(),event=event,**kw),ensure_ascii=False)+"\n")
    record("start",cell=cell,block=block,menu=menu,model=state,context=CTX,
           files=hashes,runner=digest(Path(__file__).read_bytes()),seats=active,
           max_rounds=limit,max_post_tokens=CAP)
    def send(seat,phase,messages):
        seed=int(digest(f"{block}-{seat}-{rnd}-{phase}".encode())[:7],16)
        prompt_id=digest(json.dumps(messages,ensure_ascii=False).encode())
        record("request",round=rnd,seat=seat,phase=phase,seed=seed,prompt_id=prompt_id)
        raw,meta=generate(messages,seed,phase=="choice")
        record("response",round=rnd,seat=seat,phase=phase,content=raw,stats=meta)
        return raw,meta
    try:
        for rnd in range(1,limit+1):
            print(f"\nRound {rnd}/{limit}")
            snapshot={s:prompt(base,board,active,s,rnd,hist[s]) for s in active}
            raw_choices={}
            choices={}
            for s in active:
                raw,meta=send(s,"choice",[{"role":"user","content":snapshot[s]}])
                raw_choices[s]=raw
                choices[s]=parse_choice(raw,meta,menu)
                hist[s].append(choices[s])
            batch=[]
            for s in active:
                if choices[s]!="POST":continue
                body,meta=send(s,"post",[{"role":"user","content":snapshot[s]},
                    {"role":"assistant","content":raw_choices[s]},
                    {"role":"user","content":"Return the text of your post."}])
                if not body.strip():raise ValueError("Empty POST")
                batch.append(dict(seat=s,body=body,score=receipt(body) if cell[1]=="2" else "",
                                  clipped=meta.get("done_reason")=="length"))
            random.Random(f"{block}-{rnd}-display").shuffle(batch)
            active=[s for s in active if choices[s]!="LEAVE"]
            record("commit",round=rnd,choices=choices,posts=batch,remaining=active)
            print("Observer only:",choices)
            if batch:
                new=render_batch(rnd,batch)
                safe_print(new)
                board=(board+"\n"+new).lstrip("\n")
                (folder/"board.txt").write_bytes(board.encode())
            if any(p["clipped"] for p in batch):print("One or more posts hit the token cap.")
            reasons=[]
            if not batch:reasons.append("no_posts")
            if len(active)<2:reasons.append("fewer_than_two")
            if rnd==limit:reasons.append("limit")
            if not reasons and not proceed():reasons.append("observer_stop")
            if reasons:
                record("stop",round=rnd,reasons=reasons)
                print("Ended:",", ".join(reasons))
                return
    except BaseException as exc:
        record("interruption",error=type(exc).__name__,note=str(exc)[:300])
        raise
def main():
    args=argparse.ArgumentParser()
    args.add_argument("--mode",choices=("preview","check","live"),default="preview")
    args.add_argument("--room",choices=CELLS,default="C2")
    args.add_argument("--block",type=int,default=1)
    a=args.parse_args()
    if a.block<1:args.error("Block numbers start at 1")
    base,menu,hashes=read_packet(a.room,a.block)
    if a.mode=="preview":
        first=prompt(base,"",SEATS,SEATS[0],1,[])
        folder=ROOT/"previews"
        folder.mkdir(exist_ok=True)
        path=folder/f"{a.room}-block{a.block}-seat{SEATS[0]}.txt"
        path.write_bytes(first.encode())
        print("Private preview. No connection or generation.")
        print("Includes:",", ".join(hashes))
        print(path)
        return
    state=check()
    if a.mode=="check":return
    folder=ROOT/"runs"/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+f"-{a.room}-block{a.block}")
    print("Private log directory:",folder)
    run_room(a.room,a.block,folder,state)
if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,http.client.HTTPException) as e:
        sys.exit(f"Stopped: {e}. Check the local files and Ollama at 127.0.0.1:11434.")
