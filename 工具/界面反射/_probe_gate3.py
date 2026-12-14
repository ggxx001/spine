import io, tokenize, os
GATE = ("gate_before_motor","gate_decision","elevation_gate_hwnd","elevation_gate","for_point","for_fg","for_hwnd","guard_common","GateRefused")
RAW = ("SendInput","mouse_event","SetCursorPos","LEFTDOWN","LEFTUP","RIGHTDOWN","_run_motor_raw")
files = ["输入归属.py","测试_假红判据.py",os.path.join("hud","_验收_hud.py"),os.path.join("hud","_验收_hud_v3.py"),"_测_点并验_改前后_20261213.py","_before_20261213_点并验.py","脊髓统_argvbaseline.py"]
for f in files:
    if not os.path.exists(f):
        print("MISSING", f); continue
    raw = open(f,"rb").read()
    toks=[]
    try:
        for t in tokenize.tokenize(io.BytesIO(raw).readline):
            if t.type in (tokenize.COMMENT,tokenize.STRING,tokenize.NL,tokenize.NEWLINE,tokenize.INDENT,tokenize.DEDENT,tokenize.ENCODING): continue
            toks.append((t.start[0],t.string))
    except Exception as e:
        print(f,"TOKFAIL",e); continue
    g=[(l,s) for l,s in toks if s in GATE or s.startswith("_闸门") or "闸" in s]
    r=[(l,s) for l,s in toks if s in RAW]
    print("%-42s size=%d gate=%s raw=%s" % (f, len(raw), g[:6], r[:6]))
