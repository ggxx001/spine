# 读页.py —— 用 CDP 打开一个页面并取正文纯文本（GitHub 在网络受阻时走浏览器）
import os, sys, json, time
from websockets.sync.client import connect

def main():
    url = sys.argv[1]
    import urllib.request
    d = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=10).read().decode())
    page = [p for p in d if p.get("type") == "page"][0]
    ws = connect("ws://127.0.0.1:9222/devtools/page/" + page["id"], max_size=None, open_timeout=15, legacy=True)
    st = [0]
    def call(method, params=None):
        st[0] += 1; myid = st[0]
        ws.send(json.dumps({"id": myid, "method": method, "params": params or {}}))
        t0 = time.time()
        while time.time() - t0 < 30:
            m = json.loads(ws.recv())
            if m.get("id") == myid: return m
        return {}
    call("Page.enable")
    call("Page.navigate", {"url": url})
    time.sleep(6)
    r = call("Runtime.evaluate", {"expression": "document.body ? document.body.innerText.slice(0, 4000) : 'NO BODY'", "returnByValue": True})
    txt = (r.get("result") or {}).get("result", {}).get("value")
    ws.close()
    print(txt or "(空)")
    return 0

if __name__ == "__main__": sys.exit(main())