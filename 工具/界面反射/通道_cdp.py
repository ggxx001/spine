# -*- coding: utf-8 -*-
"""通道_cdp.py —— 脊髓的 CDP 快通道：问页面 DOM「这个元素在屏幕哪儿」。

坐标换算优先复用 目标.py 的现成实现（_web_viewport / _web_screen_rect，用 Win32
客户区反推渲染视口）；取不到窗口退回 window.screenX 估算。目标.py 只读不写。

自测：
    python 通道_cdp.py --text "新会话" --port 9223
    python 通道_cdp.py --text "新会话" --port 9222 --shot
"""

import argparse
import ctypes
import importlib.util
import json
import os
import socket
import sys
import tempfile
import time
import urllib.request

try:
    from websockets.sync.client import connect as _ws_connect
except Exception:
    _ws_connect = None

try:
    _HERE0 = os.path.dirname(os.path.abspath(__file__))
    if _HERE0 not in sys.path:
        sys.path.insert(0, _HERE0)
    import 坐标 as _XY  # 2026-12-06：CSS→屏幕与 DPI 感知的唯一入口
except Exception:
    _XY = None

# 不设 DPI 感知时，屏幕坐标是逻辑像素而 ImageGrab 给物理像素，两边对不上
# 2026-12-06：改走 坐标.ensure_aware（pmv2）。原来的 shcore v1 会先把档位锁在 per-monitor v1，
# 之后 脊髓统 再设 pmv2 会失败——同一条 CSS→屏幕路径就跨在两档感知上了。
try:
    if _XY is not None:
        _XY.ensure_aware("pmv2")
    else:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))


def _css_to_screen(css_rect, vp, dpr):
    """CSS 矩形 → 屏幕物理矩形，统一走 坐标.css_to_screen。

    vp 给 目标._WebVP（原点=屏幕物理、scale=css→物理）或 (ox, oy) 二元组（scale 退 dpr）。
    坐标.py 不可用时返回 None，调用方自己走逐字等价的旧算式——容差语义不变。
    """
    if _XY is None:
        return None
    try:
        return _XY.css_to_screen(css_rect, vp, dpr)
    except Exception:
        return None
_SPINE = [None, False]


def _spine():
    """加载同目录 目标.py（只读复用，不 import 成包）。失败返回 None。"""
    if _SPINE[1]:
        return _SPINE[0]
    _SPINE[1] = True
    try:
        path = os.path.join(HERE, "目标.py")
        spec = importlib.util.spec_from_file_location("_spine_goal", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SPINE[0] = mod
    except Exception:
        _SPINE[0] = None
    return _SPINE[0]


# ---------------------------------------------------------------- 传输层

def _port_open(port, timeout=0.15):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", int(port)))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def _http_json(port, path, timeout):
    sp = _spine()
    if sp is not None and hasattr(sp, "_web_http"):
        return sp._web_http(int(port), path, timeout=timeout)
    url = "http://127.0.0.1:%d%s" % (int(port), path)
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class _WS:
    def __init__(self, url, timeout):
        self.ws = _ws_connect(url, max_size=64 * 1024 * 1024, open_timeout=timeout)
        self.i = 0

    def call(self, method, params=None, timeout=2.0):
        self.i += 1
        mid = self.i
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while True:
            left = end - time.time()
            if left <= 0:
                raise RuntimeError("等待 %s 超时" % method)
            msg = json.loads(self.ws.recv(timeout=left))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s 出错: %s" % (method, msg["error"]))
                return msg.get("result", {})

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def _pick_target(targets, window_title):
    pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not pages:
        return None, "没有 page target"
    if window_title:
        w = window_title.lower()
        hit = [t for t in pages
               if w in (t.get("title") or "").lower() or w in (t.get("url") or "").lower()]
        if hit:
            return hit[0], None
        if len(pages) > 1:
            names = " | ".join((t.get("title") or t.get("url") or "?") for t in pages)
            return None, "没有标题含「%s」的 target；现有: %s" % (window_title, names)
    return pages[0], None


def _window_for(sp, target, window_title):
    """target → Win32 窗口字典（给 _web_viewport 用）。找不到返回 None。"""
    if sp is None:
        return None
    try:
        if window_title:
            win, _why = sp.pick_window(window_title)
            return win
        ttl = (target.get("title") or "").strip()
        if not ttl:
            return None
        for w in sp.enum_windows():
            if sp._win_page_title(w.get("title")) == ttl:
                return w
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- 页面内的 JS

_JS = r"""
(() => {
  const WANT = __WANT__;
  const EXACT = __EXACT__;
  const norm = s => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  const wantS = norm(WANT);
  const wantL = wantS.toLowerCase();
  if (!wantL) return {notfound: 'empty'};

  const seen = new Set();
  const cands = [];
  const SKIP = {SCRIPT:1, STYLE:1, NOSCRIPT:1, LINK:1, META:1, HEAD:1, TITLE:1};

  function consider(el, raw) {
    if (!el || seen.has(el)) return;
    const s = norm(raw);
    if (!s) return;
    const sl = s.toLowerCase();
    let q;
    if (sl === wantL) q = 0;
    else if (EXACT) return;
    else if (sl.indexOf(wantL) >= 0) q = 1 + Math.min(0.9, (s.length - wantS.length) / 1000);
    else return;
    seen.add(el);
    cands.push({el, q, s});
  }

  function walk(root) {
    const all = root.querySelectorAll('*');
    for (let i = 0; i < all.length; i++) {
      const el = all[i];
      const tag = el.tagName;
      if (SKIP[tag]) continue;
      const g = el.getAttribute ? el.getAttribute.bind(el) : null;
      if (!g) continue;
      const al = g('aria-label'); if (al) consider(el, al);
      const tt = g('title'); if (tt) consider(el, tt);
      const ph = g('placeholder'); if (ph) consider(el, ph);
      if (tag === 'INPUT' || tag === 'TEXTAREA') {
        const vl = g('value'); if (vl) consider(el, vl);
        const alt = g('alt'); if (alt) consider(el, alt);
      }
      let own = '';
      for (let n = el.firstChild; n; n = n.nextSibling) {
        if (n.nodeType === 3) own += n.nodeValue;
      }
      if (own.trim()) consider(el, own);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  }

  function rectOf(el) {
    const r = el.getBoundingClientRect();
    if (!r || r.width < 1 || r.height < 1) return null;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') return null;
    if (parseFloat(cs.opacity || '1') === 0) return null;
    if (el.checkVisibility) {
      try {
        if (!el.checkVisibility({checkVisibilityCSS: true, checkOpacity: true})) return null;
      } catch (e) {}
    }
    return r;
  }

  walk(document);

  const scored = [];
  for (let i = 0; i < cands.length; i++) {
    const c = cands[i];
    const r = rectOf(c.el);
    if (!r) continue;
    const inView = r.left >= -1 && r.top >= -1 &&
                   r.right <= window.innerWidth + 1 && r.bottom <= window.innerHeight + 1;
    scored.push({c: c, r: r, inView: inView, area: r.width * r.height});
  }
  if (!scored.length) return {notfound: 'no-visible-match'};

  scored.sort((a, b) => (a.c.q - b.c.q) ||
                        ((a.inView ? 0 : 1) - (b.inView ? 0 : 1)) ||
                        (a.area - b.area));

  const best = scored[0];
  let el = best.c.el;
  let r = best.r;
  const SEL = 'button, a[href], [role="button"], [role="tab"], [role="menuitem"], ' +
              '[role="switch"], [role="checkbox"], input, textarea, select';
  try {
    const anc = el.closest && el.closest(SEL);
    if (anc) {
      const ar = rectOf(anc);
      if (ar) { el = anc; r = ar; }
    }
  } catch (e) {}

  const vv = window.visualViewport;
  return {
    r: [r.left, r.top, r.width, r.height],
    dpr: window.devicePixelRatio || 1,
    sx: window.screenX, sy: window.screenY,
    ow: window.outerWidth, oh: window.outerHeight,
    iw: window.innerWidth, ih: window.innerHeight,
    vx: vv ? vv.offsetLeft : 0, vy: vv ? vv.offsetTop : 0,
    hit: best.c.s.slice(0, 120),
    tag: el.tagName,
    id: el.id || '',
    cls: (typeof el.className === 'string' ? el.className : '').slice(0, 80),
    count: cands.length
  };
})()
"""


# ---------------------------------------------------------------- 主接口

def find(text, port=9223, window_title=None, exact=False, timeout_ms=3000):
    """按可见文字 / aria-label / title 找元素，返回屏幕物理像素坐标。"""
    t0 = time.perf_counter()
    deadline = t0 + max(0.05, timeout_ms / 1000.0)

    def ms():
        return int((time.perf_counter() - t0) * 1000)

    def left(cap=2.0):
        return max(0.02, min(cap, deadline - time.perf_counter()))

    def bad(err):
        return {"ok": False, "rect": None, "screen": None,
                "ms": ms(), "how": "err", "err": err, "text_hit": None}

    text = "" if text is None else str(text)
    if not text.strip():
        return bad("text 为空")
    if _ws_connect is None:
        return bad("缺 websockets 库")

    if not _port_open(port, min(0.15, left())):
        return bad("端口 %d 未开放（CDP 没开）" % int(port))

    try:
        targets = _http_json(port, "/json/list", left(0.8))
    except Exception as e:
        return bad("取 /json/list 失败: %s" % e)

    target, terr = _pick_target(targets if isinstance(targets, list) else [], window_title)
    if target is None:
        return bad(terr or "没有可用的 page target")

    js = _JS.replace("__WANT__", json.dumps(text, ensure_ascii=False)) \
            .replace("__EXACT__", "true" if exact else "false")

    ws = None
    try:
        ws = _WS(target["webSocketDebuggerUrl"], timeout=left())
        res = ws.call("Runtime.evaluate",
                      {"expression": js, "returnByValue": True, "awaitPromise": False},
                      timeout=left(2.5))
    except Exception as e:
        return bad("CDP 调用失败: %s" % e)
    finally:
        if ws is not None:
            ws.close()

    r = res.get("result", {}) if isinstance(res, dict) else {}
    if "exceptionDetails" in r:
        msg = r["exceptionDetails"].get("text") or "页面内 JS 异常"
        try:
            msg += ": " + r["exceptionDetails"]["exception"]["description"].split("\n")[0]
        except Exception:
            pass
        return bad(msg)

    v = r.get("value")
    if not isinstance(v, dict):
        return bad("页面返回空值")
    if "r" not in v:
        return bad("找不到「%s」（%s）" % (text, v.get("notfound") or "no-match"))

    dpr = float(v.get("dpr") or 1.0)
    css_rect = [float(x) for x in v["r"]]

    # ① 首选：目标.py 的视口换算（Win32 客户区反推，已在脊髓里实战校准过）
    sp = _spine()
    rect = None
    if sp is not None and hasattr(sp, "_web_viewport"):
        win = _window_for(sp, target, window_title)
        if win:
            try:
                vp = sp._web_viewport(win, v.get("iw") or 0, v.get("ih") or 0, dpr)
                if vp:
                    rect = _css_to_screen(css_rect, vp, dpr) or sp._web_screen_rect(css_rect, vp, dpr)
            except Exception:
                rect = None

    # ② 退路：window.screenX 估算（无边框窗口时 outer==inner，偏移为 0，不需假设标题栏）
    # 2026-12-06：两条路统一交给 坐标.css_to_screen——退路只是换算出「视口原点的屏幕物理坐标」，
    # 换算规则（先乘后取整、每轴独立 scale）与首选完全同源，不再各写一份乘 dpr。
    if rect is None:
        off_x = max(0.0, (float(v["ow"]) - float(v["iw"])) / 2.0)
        off_y = max(0.0, float(v["oh"]) - float(v["ih"]))
        org = ((float(v["sx"]) + off_x + float(v.get("vx") or 0)) * dpr,
               (float(v["sy"]) + off_y + float(v.get("vy") or 0)) * dpr)
        rect = _css_to_screen(css_rect, org, dpr)
        if rect is None:
            # 连 坐标.py 都没有时的最后退路：与旧算式逐字一致（容差语义不变）
            px = float(v["sx"]) + off_x + float(v.get("vx") or 0) + css_rect[0]
            py = float(v["sy"]) + off_y + float(v.get("vy") or 0) + css_rect[1]
            rect = [int(round(px * dpr)), int(round(py * dpr)),
                    int(round(css_rect[2] * dpr)), int(round(css_rect[3] * dpr))]

    x, y, w, h = rect
    return {
        "ok": True,
        "rect": [x, y, w, h],
        "screen": [x + w // 2, y + h // 2],
        "ms": ms(),
        "how": "cdp",
        "err": None,
        "text_hit": v.get("hit"),
    }


# ---------------------------------------------------------------- 自测

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="脊髓 CDP 快通道自测")
    ap.add_argument("--text", required=True, help="要找的可见文字 / aria-label / title")
    ap.add_argument("--port", type=int, default=9223)
    ap.add_argument("--title", default=None, help="限制窗口/target 标题（子串匹配）")
    ap.add_argument("--exact", action="store_true")
    ap.add_argument("--timeout", type=int, default=3000)
    ap.add_argument("--shot", action="store_true", help="截屏并按结果裁剪到 %%TEMP%%")
    a = ap.parse_args()

    out = find(a.text, port=a.port, window_title=a.title,
               exact=a.exact, timeout_ms=a.timeout)
    print(json.dumps(out, ensure_ascii=False, indent=2))

    if a.shot and out.get("ok"):
        try:
            from PIL import ImageGrab
            x, y, w, h = out["rect"]
            img = ImageGrab.grab()
            pad = 8
            box = (max(0, x - pad), max(0, y - pad),
                   min(img.width, x + w + pad), min(img.height, y + h + pad))
            p = os.path.join(tempfile.gettempdir(), "cdp_hit_%d.png" % int(time.time()))
            img.crop(box).save(p)
            print("crop:", p, "screen:", img.width, "x", img.height)
        except Exception as e:
            print("crop failed:", e)
