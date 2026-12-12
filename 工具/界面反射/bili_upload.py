# bili_upload.py —— B站投稿反射（只做画面与填表，发布要显式 --publish）
import argparse, os, sys, time, json
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from _cdp import CDP, pick_page, targets

UPLOAD = "https://member.bilibili.com/platform/upload/video/frame"
SHOTS = r"D:\嘎嘎大鱼\训练\ui-detect\shots\B站"

def log(m):
    print(m, flush=True)

PROBE_JS = r'''
(() => {
  const q = (s) => document.querySelector(s);
  const txt = (e) => (e ? (e.innerText || e.value || '').trim().slice(0, 40) : null);
  const inputs = [...document.querySelectorAll('input,textarea')].map(e => ({
    tag: e.tagName, type: e.type, ph: e.placeholder || '', name: e.name || '', id: e.id || '', cls: (e.className||'').toString().slice(0,60)
  })).filter(x => x.ph || x.name || x.id).slice(0, 25);
  return {
    url: location.href,
    title: document.title,
    fileInputs: document.querySelectorAll('input[type=file]').length,
    inputs,
    buttons: [...document.querySelectorAll('button,span,div')].map(txt).filter(t => t && /发布|投稿|上传|封面|分区|声明|标题/.test(t)).slice(0, 15)
  };
})()
'''

def shot(c, tag):
    d = os.path.join(SHOTS, time.strftime("%Y%m%d"))
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, time.strftime("%H%M%S") + "-" + tag + ".png")
    try:
        c.shot(p); log("  shot " + p)
    except Exception as e:
        log("  shot FAIL " + str(e))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video"); ap.add_argument("--title"); ap.add_argument("--desc", default="")
    ap.add_argument("--cover"); ap.add_argument("--check", action="store_true")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()
    port = 9222
    p = pick_page(port, "member.bilibili.com") or pick_page(port)
    if not p: log("FAIL 没有可用的页面 target"); return 2
    c = CDP(p["webSocketDebuggerUrl"])
    try:
        if "member.bilibili.com" not in (p.get("url") or ""):
            log("navigate " + UPLOAD); c.goto(UPLOAD, wait=5)
        if a.probe:
            info = c.eval(PROBE_JS)
            print(json.dumps(info, ensure_ascii=False, indent=2), flush=True)
            shot(c, "probe")
            return 0
        logged = c.eval("!!document.cookie.match(/DedeUserID=/)")
        log("登录态：" + ("已登录" if logged else "未登录"))
        shot(c, "open")
        has_input = c.eval("!!document.querySelector(\"input[type=file]\")")
        log("文件输入框：" + ("找到" if has_input else "没找到"))
        if a.check or not a.video:
            log("== check 模式结束（没上传、没发布）")
            return 0 if (logged and has_input) else 1
        if not os.path.exists(a.video): log("FAIL 视频不存在 " + a.video); return 2
        log("上传 " + a.video)
        c.set_file("input[type=file]", a.video)
        ok = c.wait_for("document.body.innerText.includes(\"上传完成\")", timeout=300)
        log("等待上传完成：" + ("完成" if ok else "超时（可能还在传或失败）"))
        shot(c, "after-upload")
        if not ok: return 1
        if a.title:
            js = "(()=>{const i=document.querySelector(\"input[placeholder*=\\\"标题\\\"]\");i.value=%s;i.dispatchEvent(new Event(\"input\",{bubbles:true}));return i.value})()"
            got = c.eval(js % json.dumps(a.title, ensure_ascii=False))
            log("标题写入：" + str(got))
            shot(c, "title")
        if a.cover:
            if os.path.exists(a.cover):
                try:
                    c.set_file("input[type=file][accept*=image]", a.cover)
                    time.sleep(3); shot(c, "cover")
                except Exception as e: log("封面失败（画布编辑器可能卡死）：" + str(e))
            else: log("封面文件不存在：" + a.cover)
        if not a.publish:
            log("== 到「待发布」为止，没点发布（要发加 --publish）")
            return 0
        log("点发布前先截图留证")
        shot(c, "before-publish")
        log("FAIL 发布这一步还没实现——按规矩要先人工核一遍分区/封面")
        return 3
    finally:
        c.close()

if __name__ == "__main__":
    sys.exit(main())