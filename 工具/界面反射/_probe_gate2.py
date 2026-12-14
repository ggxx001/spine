import ast, io, tokenize, os
SPINE = "脊髓统.py"
src = open(SPINE, encoding="utf-8").read()
tree = ast.parse(src)
tbl = None
for n in ast.walk(tree):
    if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "_VERB_TABLE":
        try:
            tbl = ast.literal_eval(n.value)
            print("VERB_TABLE literal_eval OK, count=", len(tbl))
        except Exception as e:
            print("VERB_TABLE literal_eval FAIL:", type(e).__name__, e)
        break
if tbl:
    for k in ("MOTOR_MOVING","_GATE_ACTIONS","_GATE_KEY_ACTIONS","_MOTOR_NO_GATE"):
        pass
    mv = tuple(v for v,s in tbl.items() if s.get("motor"))
    cl = tuple(v for v,s in tbl.items() if s.get("gate")=="click")
    ky = tuple(v for v,s in tbl.items() if s.get("gate")=="key")
    print("derived motor=", len(mv), "click=", len(cl), "key=", len(ky))
    print("gate values:", sorted(set(str(s.get("gate")) for s in tbl.values())))
GATE = ("gate_before_motor","gate_decision","elevation_gate_hwnd","elevation_gate","for_point","for_fg","for_hwnd")
for f in ("点并验.py", os.path.join("适配器","纸牌.py")):
    raw = open(f, "rb").read()
    toks = []
    for t in tokenize.tokenize(io.BytesIO(raw).readline):
        if t.type in (tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING):
            continue
        toks.append((t.start[0], t.string))
    hits = [(ln,s) for ln,s in toks if s in GATE]
    raw_in = [(ln,s) for ln,s in toks if s in ("SendInput","mouse_event","SetCursorPos","LEFTDOWN","LEFTUP","RIGHTDOWN")]
    print("--", f, "gate_tokens=", hits[:12], "raw_tokens=", raw_in[:8])
    srcf = raw.decode("utf-8","replace").splitlines()
    for ln,s in toks:
        if s.lower() in ("elevation","gated","gate","提权闸","for_point","refusal"):
            print("   ", ln, srcf[ln-1].strip()[:100])
