# douyin_upload.py —— 抖音投稿反射（画面与填表；发布要显式 --publish，默认停在待发布）
import argparse, os, sys, time, json
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from _cdp import CDP, pick_page

UPLOAD = "https://creator.douyin.com/creator-micro/content/upload"
SHOTS = r"D:\嘎嘎大鱼\训练\ui-detect\shots\抖音"

PROBE_JS = r'''
(() => {
  const txt = (e) => (e ? (e.innerText || e.value || '').trim().slice(0, 40) : null);
  const inputs = [...document.querySelectorAll('input,textarea')].map(e => ({
    tag: e.tagName, type: e.type, ph: e.placeholder || '', name: e.name || '', cls: (e.className||'').toString().slice(0,60)
  })).filter(x => x.ph || x.name).slice(0, 25);
  return { url: location.href, title: document.title,
    fileInputs: document.querySelectorAll('input[type=file]').length, inputs,
    buttons: [...document.querySelectorAll('button,span,div')].map(txt).filter(t => t && /发布|上传|封面|标题|作品|保存/.test(t)).slice(0, 12) };
})()
'''

def shot(c, tag):
    d = os.path.join(SHOTS, time.strftime("%Y%m%d"))
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, time.strftime("%H%M%S") + "-" + tag + ".png")
    try: c.shot(p); print("  shot " + p, flush=True)
    except Exception as e: print("  shot FAIL " + str(e), flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video"); ap.add_argument("--title"); ap.add_argument("--cover")
    ap.add_argument("--check", action="store_true"); ap.add_argument("--publish", action="store_true")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()
    p = pick_page(9222, "creator.douyin.com") or pick_page(9222)
    if not p: print("FAIL 没有可用的页面 target"); return 2
    c = CDP(p["webSocketDebuggerUrl"])
    try:
        if "creator.douyin.com" not in (p.get("url") or ""):
            print("navigate " + UPLOAD, flush=True); c.goto(UPLOAD, wait=6)
        if a.probe:
            print(json.dumps(c.eval(PROBE_JS), ensure_ascii=False, indent=2), flush=True)
            shot(c, "probe")
            return 0
        logged = c.eval("!!document.cookie.match(/passport_csrf_token|sessionid/)")
        print("登录态：" + ("已登录" if logged else "未登录（要她扫码）"), flush=True)
        shot(c, "open")
        has_input = c.eval("!!document.querySelector(\"input[type=file]\")")
        print("文件输入框：" + ("找到" if has_input else "没找到"), flush=True)
        if a.check or not a.video:
            print("== check 模式结束", flush=True)
            return 0 if (logged and has_input) else 1
        if not os.path.exists(a.video): print("FAIL 视频不存在"); return 2
        print("上传 " + a.video, flush=True)
        c.set_file("input[type=file]", a.video)
        ok = c.wait_for("(document.body.innerText.includes(\"上传成功\") || document.body.innerText.includes(\"发布视频\"))", timeout=300)
        print("等待填写框：" + ("出现" if ok else "超时"), flush=True)
        shot(c, "after-upload")
        if not ok: return 1
        if a.title:
            js = "(()=>{const i=[...document.querySelectorAll('input,textarea')].find(e=>(e.placeholder||'').includes('标题'));if(!i)return null;const p=i.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(p,'value').set.call(i,%s);i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new Event('change',{bubbles:true}));return i.value})()"
            print("标题写入：" + str(c.eval(js % json.dumps(a.title, ensure_ascii=False))), flush=True)
            shot(c, "title")
        if a.cover and os.path.exists(a.cover):
            try:
                js2 = "(()=>{const b=[...document.querySelectorAll(\"div,span,button\")].find(e=>e.innerText&&e.innerText.trim()===\"设置封面\");if(b){b.click();return true}return false})()"
                print("打开封面面板：" + str(c.eval(js2)), flush=True)
                time.sleep(2); shot(c, "cover-panel")
            except Exception as e: print("封面面板失败：" + str(e), flush=True)
        if not a.publish:
            print("== 到「待发布」为止，没点发布", flush=True); return 0
        shot(c, "before-publish")
        print("FAIL 发布未实现（封面/竖版要人工核）", flush=True); return 3
    finally:
        c.close()

if __name__ == "__main__":
    sys.exit(main())