# -*- coding: utf-8 -*-
"""验投稿页.py —— 投稿环的「数据层」回读（与 DOM 操作不同源：走 B站服务端接口）
做两件事：
  1) 从浏览器取 .bilibili.com 的 cookie，调 /x/web-interface/nav 让**服务端**确认登录身份（不是读页面文字）
  2) 顺便读一下页面上有没有文件输入框（辅助证据）
输出 JSON：{"ok":bool,"is_login":bool,"uname":..,"mid":..,"dom_upload_input":bool}
退出码 0=已登录 1=未登录/取不到
"""
import sys, json, urllib.request, urllib.parse, ctypes
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from _cdp import CDP, pick_page

def main():
    try:
        pg = pick_page(9222, "bilibili.com")
    except Exception as e:
        print(json.dumps({"ok": False, "err": "连不上 9222: " + str(e)[:80]}, ensure_ascii=False))
        return 1
    if not pg:
        print(json.dumps({"ok": False, "err": "9222 上没有 bilibili 页面"}, ensure_ascii=False))
        return 1
    c = CDP(pg["webSocketDebuggerUrl"])
    try:
        raw = c.send("Storage.getCookies") or c.send("Network.getAllCookies")
    except Exception:
        raw = c.send("Network.getAllCookies")
    cookies = [x for x in raw.get("cookies", []) if "bilibili.com" in (x.get("domain") or "")]
    jar = "; ".join("%s=%s" % (x["name"], x["value"]) for x in cookies)
    dom_input = None
    try:
        dom_input = bool(c.eval("!!document.querySelector('input[type=file]')") or
                         c.eval("!!document.querySelector('.bcc-upload-wrapper, .upload-btn, [class*=upload]')"))
    except Exception:
        pass
    req = urllib.request.Request("https://api.bilibili.com/x/web-interface/nav",
                                 headers={"Cookie": jar, "User-Agent": "Mozilla/5.0",
                                          "Referer": "https://www.bilibili.com/"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            body = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "err": "接口失败: " + str(e)[:80], "cookie_count": len(cookies)}, ensure_ascii=False))
        return 1
    d = body.get("data") or {}
    is_login = bool(d.get("isLogin"))
    out = {"ok": is_login, "is_login": is_login, "uname": d.get("uname"), "mid": d.get("mid"),
           "vip": (d.get("vipStatus") == 1), "dom_upload_input": dom_input, "cookie_count": len(cookies)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if is_login else 1

if __name__ == "__main__":
    sys.exit(main())
