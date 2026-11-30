# 扫软件.py —— 把桌面/开始菜单的快捷方式变成可训练的软件表（0 token）
import os, json, sys, glob
BASE = r"<WORKSPACE>"
OUT = os.path.join(BASE, "训练", "ui-detect", "软件表.json")
DIRS = [os.path.join(os.environ["USERPROFILE"], "Desktop"),
        os.path.join(os.environ["PUBLIC"], "Desktop"),
        os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")]

def resolve(lnk):
    ps = r"""$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s'); if($s.TargetPath){$s.TargetPath + '|' + $s.Arguments}else{'NONE'}""" % lnk
    import subprocess
    out = subprocess.run(["pwsh", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", creationflags=0x08000000, timeout=30)
    t = (out.stdout or "").strip()
    if "|" in t:
        target, args = t.split("|", 1)
        return target.strip(), args.strip()
    return None, ""

def main():
    seen = {}
    for d in DIRS:
        if not os.path.isdir(d): continue
        for lnk in glob.glob(os.path.join(d, "**", "*.lnk"), recursive=True):
            name = os.path.splitext(os.path.basename(lnk))[0]
            target, args = resolve(lnk)
            if not target or not os.path.exists(target): continue
            low = target.lower()
            if low.endswith(("unins000.exe", "uninstall.exe")): continue
            key = low
            if key in seen: continue
            seen[key] = {"name": name, "exe": target, "args": args, "lnk": lnk}
    items = list(seen.values())
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"count": len(items), "items": items}, f, ensure_ascii=False, indent=1)
    print(json.dumps({"count": len(items), "sample": [i["name"] for i in items[:8]]}, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())