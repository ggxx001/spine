// dsh-spine-console Host half (2026-11-22)
// 只做三件事：同源代理 8813、必要时拉起 8813、把错误原因原样交回页面。
// 不动手、不存业务状态；所有动作仍由 脊髓统.py 的三层刹车（STOP / 让位闸 / 判据）决定。
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';

export const name = 'dsh-spine-console';
export const inject = ['webServer'];

const SPINE_ROOT = process.env.SPINE_ROOT || '<SPINE_HOME>';
const SERVICE = SPINE_ROOT + '\\面板\\服务.py';
const PY = process.env.SPINE_PY || '<USER_HOME>\\AppData\\Local\\Programs\\Python\\Python311\\python.exe';
const TARGET = 'http://127.0.0.1:8813';
const PREFIX = '/dsh-spine';
// ==== 2026-11-24 加固③（客户端跟上服务端）：只有这一段是新增的常量 ====
// 服务端 8811/8813 起服务时生成随机 token 写到 SPINE_DIR/spine-token.txt；
// 这个代理以前只转发 content-type，服务端一开强校验就 401。现在每次转发现读 token 带 Bearer。
const SPINE_DIR = process.env.SPINE_DIR || SPINE_ROOT;
const TOKEN_FILES = [SPINE_DIR + '\\spine-token.txt', SPINE_ROOT + '\\服务token.txt'];
const EXPECT_FILE = SPINE_DIR + '\\VERSION';
const CALL_TIMEOUT_MS = 8000;

function readTrim(path) {
  try {
    const v = readFileSync(path, 'utf8').trim();
    return v || '';
  } catch {
    return '';
  }
}

function spineToken() {
  for (const p of TOKEN_FILES) {
    const v = readTrim(p);
    if (v) return v;
  }
  return '';
}

function expectVersion() {
  return readTrim(EXPECT_FILE);
}

// 主版本 = 日期段（2026-11-24.1 → 2026-11-24）：.1/.2 这种小改不算不一致
function majorOf(v) {
  const m = /^(\d{4}-\d{2}-\d{2})/.exec(String(v || '').trim());
  return m ? m[1] : String(v || '').trim();
}

let starting = null;

function json(res, code, obj) {
  const b = Buffer.from(JSON.stringify(obj), 'utf8');
  res.writeHead(code, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': b.length,
    'cache-control': 'no-store',
  });
  res.end(b);
}

async function probe(timeoutMs = 700) {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(TARGET + '/api/health', { signal: ac.signal });
    const d = await r.json();
    return Boolean(d && d.ok);
  } catch {
    return false;
  } finally {
    clearTimeout(t);
  }
}

function startService() {
  return new Promise((resolve) => {
    if (!existsSync(SERVICE)) {
      resolve({ ok: false, why: '找不到 8813 服务脚本：' + SERVICE });
      return;
    }
    let child;
    try {
      child = spawn(PY, [SERVICE], {
        detached: true,
        stdio: 'ignore',
        windowsHide: true,
        env: { ...process.env, SPINE_PANEL_PORT: '8813', PYTHONIOENCODING: 'utf-8' },
        cwd: SPINE_ROOT,
      });
      child.unref();
    } catch (e) {
      resolve({ ok: false, why: '启动 8813 失败：' + String(e && e.message || e) });
      return;
    }
    const t0 = Date.now();
    const timer = setInterval(async () => {
      if (await probe(500)) {
        clearInterval(timer);
        resolve({ ok: true, started: true, pid: child.pid });
        return;
      }
      if (Date.now() - t0 > 5000) {
        clearInterval(timer);
        resolve({ ok: false, why: '8813 在 5 秒内没起来（看 面板/服务.py 的报错；也可能是端口被占）' });
      }
    }, 400);
  });
}

let startFailedAt = 0;
async function ensureService() {
  if (await probe(600)) return { ok: true, started: false };
  // 拉起失败后 6 秒内不再 spawn：否则每次 900ms 轮询都会再拉一个 Python，越拉越乱
  const wait = 6000 - (Date.now() - startFailedAt);
  if (startFailedAt && wait > 0) {
    return { ok: false, why: '上次拉起 8813 失败，' + Math.ceil(wait / 1000) + 's 后重试（期间不重复 spawn）' };
  }
  if (!starting) {
    starting = startService().finally(() => { starting = null; });
  }
  const r = await starting;
  if (!r || !r.ok) startFailedAt = Date.now();
  return r;
}

async function readBody(req) {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  return chunks.length ? Buffer.concat(chunks) : null;
}

export function apply(ctx) {
  const handler = async (req, res) => {
    const origin = req.headers.origin;
    // 只接受本机页面（DSH 自己）；跨源一律拒，避免任意网页借同源路由动手。
    if (origin && !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/i.test(String(origin))) {
      json(res, 403, { ok: false, why: '跨源请求被拒绝：' + origin });
      return;
    }
    let u;
    try {
      u = new URL(req.url || '/', 'http://127.0.0.1');
    } catch {
      json(res, 400, { ok: false, why: '请求路径不合法' });
      return;
    }
    if (!u.pathname.startsWith(PREFIX)) {
      json(res, 404, { ok: false, why: '未知路由' });
      return;
    }
    const path = u.pathname.slice(PREFIX.length) || '/';
    // 8813 不常驻：任何路由都先确认它在跑再转发。只对 /api/health 做这件事时，
    // 页面首屏并发请求（/api/model）会直接撞成 502——这正是「刷新一下又能进」的来源。
    const st = await ensureService();
    if (!st.ok) {
      if (path === '/api/health') {
        json(res, 200, { ok: false, why: st.why, started: false });
        return;
      }
      json(res, 502, { ok: false, why: '8813 没在跑，自动拉起也失败：' + st.why });
      return;
    }
    const body = (req.method === 'GET' || req.method === 'HEAD') ? null : await readBody(req);
    let r;
    const ac = new AbortController();
    const to = setTimeout(() => ac.abort(), CALL_TIMEOUT_MS);
    let cs;
    try {
      const h = { 'content-type': req.headers['content-type'] || 'application/json' };
      cs = spineToken();
      if (cs) h.authorization = 'Bearer ' + cs;
      r = await fetch(TARGET + path + u.search, { method: req.method, headers: h, body, signal: ac.signal });
    } catch (e) {
      const aborted = String((e && e.name) || '') === 'AbortError';
      json(res, aborted ? 504 : 502, {
        ok: false,
        why: aborted
          ? '8813 在 ' + CALL_TIMEOUT_MS + 'ms 内没回（超时中止；可能卡在等闸/等锁）'
          : '8813 没在跑：' + String((e && e.message) || e),
        timeout_ms: CALL_TIMEOUT_MS,
      });
      return;
    } finally {
      clearTimeout(to);
    }
    // 版本头比对：对面跑的不是这份代码时说清楚，别让调用方猜
    const sv = r.headers.get('x-spine-version') || '';
    const exp = expectVersion();
    if (exp && sv && majorOf(sv) !== majorOf(exp)) {
      const bad = Buffer.from(await r.arrayBuffer()).toString('utf8').slice(0, 400);
      json(res, 502, {
        ok: false,
        version_mismatch: true,
        why: '版本不一致：对面 X-Spine-Version=' + sv + '，本地 ' + EXPECT_FILE + '=' + exp +
             '（服务跑的不是这份代码：重启 8811/8813 或核对 VERSION 文件）',
        spine_version: sv,
        expect: exp,
        upstream_status: r.status,
        upstream_body: bad,
      });
      return;
    }
    const ct = r.headers.get('content-type') || 'application/json';
    const buf = Buffer.from(await r.arrayBuffer());
    res.writeHead(r.status, {
      'content-type': ct,
      'content-length': buf.length,
      'cache-control': 'no-store',
    });
    res.end(buf);
  };

  ctx.effect(() => ctx.webServer.register({ kind: 'prefix', path: PREFIX, handler }));
}
