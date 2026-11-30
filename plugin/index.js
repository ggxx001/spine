// 薄插件：只做转调，不含任何坐标/业务逻辑（内核在 工具\界面反射\ + 8811/8814 服务）
// 2026-11-28（25.45）：spine 门面改走 8814 长连接（reflex 服务常驻），连不上才退化到起 CLI 进程。
// 目的：让「用脊髓」不再比绕路慢——CLI 每次起 python 约 1–3s，8814 常驻后一个动词只付本身耗时。
export const name = "dsh-reflex";
export const inject = ["tools"];

import { readFileSync } from "node:fs";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import net from "node:net";

const execFileP = promisify(execFile);
const BASE = "http://127.0.0.1:8811";
const SPINE_DIR = "D:\\DSH\\工具\\界面反射";
const EXPECT_VERSION_DATE = "2026-11-25";   // 只要服务端版本日期 >= 这个值（ISO 日期可直接字符串比）
const PY = process.env.SPINE_PYTHON || "python";
const SPINE = "D:\\DSH\\工具\\界面反射\\脊髓统.py";
const JL_HOST = "127.0.0.1";
const JL_PORT = Number(process.env.SPINE_JSONLINE_PORT || 8814);

function readToken() {
  for (const f of [SPINE_DIR + "\\spine-token.txt", SPINE_DIR + "\\服务token.txt"]) {
    try { const t = readFileSync(f, "utf-8").trim(); if (t) return t; } catch {}
  }
  return "";
}

// 只比日期段：2026-11-25.44 ≥ 2026-11-25 → 通过；25.x 的补丁号不再让门面误报 version_mismatch
function versionOk(ver) {
  const m = String(ver || "").match(/^(\d{4}-\d{2}-\d{2})/);
  if (!m) return true;
  return m[1] >= EXPECT_VERSION_DATE;
}

// 8811（HTTP）：reflex_status / reflex_run 用
async function call(path, body) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  const tk = readToken();
  if (tk) headers["Authorization"] = "Bearer " + tk;
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 8000);
  let r;
  try {
    r = await fetch(BASE + path, {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined,
      signal: ac.signal
    });
  } catch (e) {
    clearTimeout(timer);
    const aborted = e && (e.name === "AbortError" || String(e).includes("aborted"));
    return { ok: false, code: aborted ? "timeout" : "unreachable", error: "反射服务" + (aborted ? " 8s 无响应" : "连不上") + "：" + String(e) };
  }
  clearTimeout(timer);
  const ver = String(r.headers.get("x-spine-version") || "");
  if (r.status === 401) return { ok: false, code: "unauthorized", error: "反射服务要 token：读不到 " + SPINE_DIR + "\\spine-token.txt，或服务端 SPINE_AUTH=on 而 token 不匹配" };
  const t = await r.text();
  let v;
  try { v = JSON.parse(t); } catch { return { ok: false, raw: t.slice(0, 800), version: ver }; }
  if (ver && !versionOk(ver)) {
    return { ok: false, code: "version_mismatch", expect: ">=" + EXPECT_VERSION_DATE, got: ver, data: v };
  }
  if (ver) v._version = ver;
  return v;
}

// 8814（JSON-lines）：一个连接一次调用。服务端每条请求进同一个 worker 队列，语义与 /task 一致。
function jlCall(req, timeoutMs) {
  return new Promise((resolve, reject) => {
    const sock = net.connect({ host: JL_HOST, port: JL_PORT });
    let buf = "";
    let done = false;
    const timer = setTimeout(() => { if (!done) { done = true; try { sock.destroy(); } catch {} reject(new Error("8814 " + Math.round(timeoutMs / 1000) + "s 无响应")); } }, timeoutMs);
    const finish = (fn, v) => { if (done) return; done = true; clearTimeout(timer); try { sock.destroy(); } catch {} fn(v); };
    sock.setEncoding("utf-8");
    sock.on("connect", () => {
      const body = { owner: "dsh-plugin", token: readToken(), ...req };
      sock.write(JSON.stringify(body) + "\n");
    });
    sock.on("data", (chunk) => {
      buf += chunk;
      const i = buf.indexOf("\n");
      if (i >= 0) {
        const line = buf.slice(0, i);
        try { finish(resolve, JSON.parse(line)); } catch (e) { finish(reject, new Error("8814 回的不是 JSON：" + line.slice(0, 200))); }
      }
    });
    sock.on("error", (e) => finish(reject, e));
    sock.on("close", () => { if (!done) finish(reject, new Error("8814 连接被关闭（无回执）")); });
  });
}

// 动词 → 脊髓统.py 的参数（8814 与 CLI 共用这一份，避免两套参数拼法打架）
function spineArgs(a) {
  const v = a.verb;
  const out = [v];
  const push = (...xs) => xs.forEach((x) => out.push(String(x)));
  if (v === "see") {
    if (a.kind) push("--kind", a.kind);
    if (a.tpl) push("--tpl", a.tpl);
    if (a.window) push("--window", a.window);
    if (a.click) out.push("--click");
  } else if (v === "icons") {
    push("--want", a.want || 20);
    if (a.window) push("--window", a.window);
  } else if (v === "learn") {
    push("--tag", a.tag || "", "--index", a.index || 1, "--name", a.name || "");
    if (a.dry) out.push("--dry");
  } else if (v === "observe") {
    push("--seconds", a.seconds || 3);
  } else if (v === "click" || v === "hover" || v === "rclick" || v === "dbl" || v === "drag") {
    if (a.handle) push("--handle", a.handle);
    if (a.rel) {
      const nums = String(a.rel).trim().split(/[\s,]+/).filter(Boolean);
      if (nums.length) push("--rel", ...nums);
    }
    if (a.x !== undefined && a.x !== null && String(a.x) !== "") push("--x", a.x);
    if (a.y !== undefined && a.y !== null && String(a.y) !== "") push("--y", a.y);
    if (a.name) push("--name", a.name);
    if (a.window) push("--window", a.window);
    if (a.expect) push("--expect", a.expect);
    if (a.by) push("--by", a.by);
    if (a.refind) out.push("--refind", "1");
    if (a.force) out.push("--force");
    if (a.guardSame) out.push("--guard-same");
    if (a.elemState) out.push("--elem-state");
    if (a.dry) out.push("--dry");
  } else if (v === "type") {
    push("--text", a.text || "");
    if (a.window) push("--window", a.window);
    if (a.expect) push("--expect", a.expect);
    if (a.dry) out.push("--dry");
  } else if (v === "verify") {
    push("--text", a.text || "");
    if (a.window) push("--window", a.window);
    if (a.exact) out.push("--exact");
  } else if (v === "key") {
    push("--keys", a.keys || "");
    if (a.window) push("--window", a.window);
  } else if (v === "scroll") {
    push("--dir", a.dir || "down", "--amount", a.amount || 3);
    if (a.window) push("--window", a.window);
    if (a.dry) out.push("--dry");
  } else if (v === "find") {
    push("--name", a.name || "");
    if (a.window) push("--window", a.window);
    if (a.by) push("--by", a.by);
    if (a.type) push("--type", a.type);
    if (a.cls) push("--cls", a.cls);
    if (a.nth) push("--nth", a.nth);
    if (a.dry) out.push("--dry");
  } else if (v === "focus") {
    // 2026-11-28.45：把窗口带到前台（过让位闸）——前台守卫拒绝后给的下一步就是它
    if (a.window) push("--window", a.window);
    else if (a.name) push("--name", a.name);
  } else if (v === "macro") {
    // 2026-11-28：宏库统一入口（宏\*.chain.json）：name=模板 id/标题片段
    if (a.macro) push("--name", a.macro);
    else if (a.name) push("--name", a.name);
    if (a.dry) out.push("--dry");
    if (a.allowWrite) out.push("--allow-write");
  } else if (v === "msg") {
    if (a.handle) push("--handle", a.handle);
    if (a.hwnd) push("--hwnd", a.hwnd);
    if (a.act) push("--act", a.act);
    if (a.text) push("--text", a.text);
    if (a.keys) push("--keys", a.keys);
    if (a.dry) out.push("--dry");
  } else if (v === "selfcheck") {
    if (a.window) push("--window", a.window);
    if (a.name) push("--name", a.name);
    if (a.text) push("--text", a.text);
    if (a.chain) push("--chain", a.chain);
    if (a.full) out.push("--full");
  } else if (v === "wait") {
    if (a.stable) out.push("--stable"); else push("--seconds", a.seconds || 1);
  } else if (v === "elements") {
    if (a.window) push("--window", a.window);
  } else if (v === "macro") {
    // verb=macro 时用 macro 字段透传：run|list|show|bake，参数照原样
    push("run");
    if (a.macro) push("--name", a.macro);
    if (a.window) push("--window", a.window);
    if (a.dry) out.push("--dry");
  }
  return out;
}

function parseOut(out) {
  const t = String(out || "").trim();
  const s0 = t.indexOf("{"), e0 = t.lastIndexOf("}");
  if (s0 >= 0 && e0 > s0) {
    try { return JSON.parse(t.slice(s0, e0 + 1)); } catch {}
  }
  for (const line of t.split("\n").reverse()) {
    const l = line.trim();
    if (!l.startsWith("{")) continue;
    try { return JSON.parse(l); } catch {}
  }
  return null;
}

export function apply(ctx) {
  ctx.tools.register({
    name: "spine",
    description: "操作本机软件界面（本地窗口/网页/桌面）：找元素、点、打字、按键、滚动、拖拽、验证是否落地。**只要要动手碰界面，先用它，不要临时写 pyautogui/python/mjs 脚本**；网页（DSH/Edge/Electron）会自动走 CDP，本地窗口走 UIA/名字层，桌面走 ListView。verb：status 状态 / see 看屏 / find 按名字找 / click 点（--name 或 --handle，dry 只校验）/ type 打字（--expect 回读自证）/ verify 校验文字 / key 按键 / scroll 滚动 / ops 一次跑一串 / selfcheck 开工自检 / elements 控件树 / macro 跑宏库。所有真动作自动过 STOP、让位闸、窗口归属锁。",
    parameters: {
      type: "object",
      properties: {
        verb: { type: "string", description: "status/see/find/click/hover/rclick/dbl/drag/type/verify/key/scroll/ops/selfcheck/elements/macro/msg/wait/icons/learn/observe/window/popups/gate" },
        name: { type: "string", description: "find/click/type 用：控件或元素的名字（优先走名字层，不用坐标）" },
        window: { type: "string", description: "目标窗口标题片段（不给=当前前台；从 DSH 里调时必须给，否则会落到 DSH 自己）" },
        handle: { type: "string", description: "click 等用：之前回执里的句柄 H1.…（最快路径；挪窗时配 refind）" },
        refind: { type: "boolean", description: "句柄失效时按名字重定位（rehandle=refind）" },
        x: { type: "string", description: "屏幕 X（物理像素，传字符串）" },
        y: { type: "string", description: "屏幕 Y（物理像素，传字符串）" },
        rel: { type: "string", description: "按客户区比例定位：\"0.5 0.5\" 或 \"0.5\"（两轴同比例）" },
        text: { type: "string", description: "type/verify 要输入或要比对的文字" },
        expect: { type: "string", description: "type 打完立刻回读校验的期望串（对不上就判没落地）" },
        keys: { type: "string", description: "key 要按的键，如 ENTER、^s、{F5}" },
        dir: { type: "string", description: "scroll 方向：up/down" },
        amount: { type: "string", description: "scroll 格数（传字符串）" },
        by: { type: "string", description: "find/click 用：auto|uia|web|text|vision|tpl（不给=自动判层）" },
        type: { type: "string", description: "find 用：控件类型过滤（EditControl 等）" },
        cls: { type: "string", description: "find 用：窗口类名过滤" },
        nth: { type: "string", description: "find 用：多个同名时取第几个（不猜时留空）" },
        dry: { type: "boolean", description: "只校验不真动手（默认 false；不确定时先 true）" },
        guardSame: { type: "boolean", description: "click 用：点前比对元素上次的位置比例，变了就拒点（同名换控件）" },
        elemState: { type: "boolean", description: "click 用：点前点后读控件状态（选中/展开/开关/值），变了就算 state（+约 1 秒）" },
        force: { type: "boolean", description: "click 用：明知 OCR 认字没把握也照点（默认 false，会拒并交人）" },
        full: { type: "boolean", description: "selfcheck 用：输出每步原始回执（默认摘要）" },
        chain: { type: "string", description: "selfcheck 用：宏库里的 chain 名（--chain）" },
        macro: { type: "string", description: "verb=macro 时：宏库里的宏名" },
        ops: { type: "array", description: "verb=ops 时：步骤数组，如 [{\"do\":\"status\"},{\"do\":\"click\",\"name\":\"7\",\"window\":\"计算器\",\"dry\":true}]", items: { type: "object" } },
        kw: { type: "string", description: "保留" },
        kind: { type: "string", description: "see 用：input_box | overlay | icon" },
        tpl: { type: "string", description: "see 用：模板图片路径" },
        click: { type: "boolean", description: "see 找到就点" },
        seconds: { type: "string", description: "observe/wait 的秒数（传字符串）" },
        stable: { type: "boolean", description: "wait 改为等界面稳定" },
        tag: { type: "string", description: "learn 用：界面名" },
        index: { type: "string", description: "learn 用：第几个候选（传字符串）" },
        want: { type: "string", description: "icons 返回几个候选（传字符串）" },
        hwnd: { type: "string", description: "msg 用：目标窗口句柄（十进制）" },
        act: { type: "string", description: "msg 用：click|key|settext|gettext" }
      },
      required: ["verb"],
      additionalProperties: false
    },
    output: {
      schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean" }, out: { type: "string" }, path: { type: "string" }, error: { type: "string" } } },
      render(_args, v) {
        const txt = String((v && v.out) || (v && v.error) || JSON.stringify(v || {}, null, 2));
        return [{ type: "text", text: txt.slice(0, 8000) }];
      }
    },
    async execute(args) {
      const verb = String(args.verb || "").trim();
      if (!verb) return { ok: false, error: "需要 verb" };
      // 坐标类动词：允许 name/handle/rel 三种定位，只有显式给了 x/y 才校验数值
      if (["click", "hover", "rclick", "dbl", "drag"].includes(verb) && (args.x !== undefined || args.y !== undefined)) {
        const x = Number(args.x), y = Number(args.y);
        if (!Number.isFinite(x) || !Number.isFinite(y)) {
          return { ok: false, error: verb + " 的 x、y 必须是数字（屏幕物理像素）；缺参数不执行" };
        }
        if (x < 0 || y < 0 || x > 8000 || y > 5000) {
          return { ok: false, error: verb + " 坐标越界：(" + x + "," + y + ") 不在可用屏幕范围内，已拒绝，未移动鼠标" };
        }
      }
      const slow = ["ops", "selfcheck", "macro"].includes(verb);
      const timeoutMs = slow ? 300000 : 120000;

      // 主路：8814 常驻服务（省掉每次起 python 的 1–3 秒）
      let jl = null;
      try {
        const req = verb === "ops"
          ? { ops: Array.isArray(args.ops) ? args.ops : [] }
          : { verb, args: spineArgs(args).slice(1), window: args.window || "" };
        jl = await jlCall(req, timeoutMs);
      } catch (e) {
        jl = null;
      }
      if (jl && jl.rc === 401) {
        return { ok: false, path: "8814", error: "反射服务要 token：读不到 " + SPINE_DIR + "\\spine-token.txt，或 token 不匹配" };
      }
      if (jl) {
        const inner = jl.result && typeof jl.result === "object" ? jl.result : null;
        const outObj = inner || jl;
        const payload = {
          ok: !!jl.ok,
          path: "8814",
          ms: jl.ms,
          rc: jl.rc,
          state: outObj.state,
          out: JSON.stringify(outObj, null, 1),
          error: jl.ok ? undefined : String(outObj.why || jl.why || "内部判据未通过（见 out）").slice(0, 800)
        };
        // DSH 要求工具返回值可无损 JSON 序列化：undefined 字段会被判 invalid output
        return JSON.parse(JSON.stringify(payload));
      }

      // 退化路：服务没起/连不上 → 起 CLI 进程（旧行为，慢但能跑）
      try {
        const argv = verb === "ops"
          ? [SPINE, "ops", "--ops", JSON.stringify(Array.isArray(args.ops) ? args.ops : [])]
          : [SPINE, ...spineArgs(args)];
        const r = await execFileP(PY, argv, { timeout: timeoutMs, windowsHide: true, encoding: "utf-8" });
        const out = (r.stdout || "").trim();
        const inner = parseOut(out);
        if (inner && inner.ok === false) {
          return { ok: false, path: "cli", out, state: inner.state, error: String(inner.why || inner.error || "内部判据未通过（见 out）").slice(0, 800) };
        }
        return { ok: true, path: "cli", out };
      } catch (e) {
        return { ok: false, path: "cli", error: String((e && (e.stdout || e.message)) || e).slice(0, 1200) };
      }
    }
  });

  ctx.tools.register({
    name: "reflex_status",
    description: "反射层状态：界面列表、脚本是否就绪、服务是否在跑（本机 127.0.0.1:8811）。",
    parameters: { type: "object", properties: {}, additionalProperties: false },
    output: {
      schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean" }, count: { type: "number" }, interfaces: { type: "object" }, error: { type: "string" } } },
      render(_args, v) { return [{ type: "text", text: JSON.stringify(v ?? {}, null, 2) }] }
    },
    async execute() {
      try { return await call("/status"); }
      catch (e) { return { ok: false, error: "反射服务没在跑：" + String(e) }; }
    }
  });

  ctx.tools.register({
    name: "reflex_run",
    description: "跑一套界面动作（钉钉/B站/抖音/Edge）。默认 dry=true 只检查不动手。",
    parameters: {
      type: "object",
      properties: {
        interface: { type: "string", description: "钉钉 / B站 / 抖音 / Edge" },
        action: { type: "string", description: "发文件 / 投稿 / 启动" },
        params: { type: "object", description: "path/title/cover 等" },
        dry: { type: "boolean", description: "true=只检查（默认）" }
      },
      required: ["interface", "action"],
      additionalProperties: false
    },
    output: {
      schema: { type: "object", additionalProperties: true, properties: { ok: { type: "boolean" }, rc: { type: "number" }, out: { type: "string" }, error: { type: "string" } } },
      render(_args, v) { return [{ type: "text", text: JSON.stringify(v ?? {}, null, 2) }] }
    },
    async execute(args) {
      const body = { interface: args.interface, action: args.action, params: args.params || {}, dry: args.dry !== false };
      try { return await call("/run", body); }
      catch (e) { return { ok: false, error: "反射服务没在跑：" + String(e) }; }
    }
  });
}

