/**
 * 屏幕之眼 · 驱动层
 *
 * 用的是 DSH 自带 Computer Use 的同一套原生驱动（@trycua/cua-driver），不自己啃截图和 SendInput。
 * 三条硬规矩：
 *  1. 驱动只创建一次；失败要留住真实原因，不能吞掉（页面会原样显示）。
 *  2. 截图落盘是临时文件，读进内存立刻删，不留垃圾。
 *  3. 有 JPEG 编码器就用，没有就退回 PNG，并把「用的哪一种」报出去，不装作很快。
 */
import fs from 'node:fs'
import path from 'node:path'
import { getFrameDir, msg } from './state.js'

let driver = null
let pending = null
let lastError = ''

let sharpModule
let sharpTried = false

/** 编码器是可选件：缺了就退回 PNG，绝不因此让整个插件起不来。 */
export async function getSharp() {
  if (sharpTried) return sharpModule
  sharpTried = true
  try {
    const mod = await import('sharp')
    sharpModule = mod && (mod.default || mod)
  } catch {
    sharpModule = null
  }
  return sharpModule
}

export async function ensureDriver() {
  if (driver) return driver
  if (!pending) {
    pending = (async () => {
      const mod = await import('@trycua/cua-driver')
      const Cua = mod && (mod.CuaDriver || (mod.default && mod.default.CuaDriver))
      if (!Cua || typeof Cua.create !== 'function') {
        throw new Error('驱动模块里没有 CuaDriver.create，可能是版本被换了')
      }
      return Cua.create(undefined)
    })()
  }
  try {
    driver = await pending
    lastError = ''
    return driver
  } catch (error) {
    pending = null
    lastError = msg(error)
    throw error
  }
}

export async function driverStatus() {
  if (driver) return { ok: true, error: '' }
  try {
    await ensureDriver()
    return { ok: true, error: '' }
  } catch (error) {
    return { ok: false, error: lastError || msg(error) }
  }
}

export async function disposeDriver() {
  const current = driver
  driver = null
  pending = null
  if (!current) return
  try {
    await current.shutdown()
  } catch {
    // 关不掉就算了，宿主退出时进程会带走它
  }
}

/* ── 一次工具调用 ─────────────────────────────────────────────── */

function pickText(result, raw) {
  if (result && typeof result.text === 'string' && result.text) return result.text
  if (!raw) return ''
  try {
    const parsed = JSON.parse(raw)
    const items = Array.isArray(parsed.content) ? parsed.content : []
    const texts = items.filter((item) => item && item.type === 'text').map((item) => String(item.text || ''))
    if (texts.length) return texts.join('\n')
  } catch {
    // raw 不是 JSON 就原样给出去
  }
  return raw.slice(0, 2000)
}

export async function callDriver(name, args = {}, timeoutMs = 20000) {
  const instance = await ensureDriver()
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const started = Date.now()
  try {
    const result = await instance.callTool(name, JSON.stringify(args), { signal: controller.signal })
    let structured = result && result.structuredJson
    const raw = result && result.rawJson ? String(result.rawJson) : ''
    if (typeof structured === 'string') {
      try {
        structured = JSON.parse(structured)
      } catch {
        structured = null
      }
    }
    if (!structured && raw) {
      try {
        structured = JSON.parse(raw).structuredContent || null
      } catch {
        structured = null
      }
    }
    return {
      ok: !(result && result.isError),
      text: pickText(result, raw),
      structured: structured || null,
      errorCode: (result && result.errorCode) || '',
      verification: (result && result.verification) || null,
      degraded: !!(result && result.degraded),
      ms: Date.now() - started,
    }
  } finally {
    clearTimeout(timer)
  }
}

/* ── 屏幕信息 / 截图 ──────────────────────────────────────────── */

let screenCache = { at: 0, value: null }

export async function getScreen(force = false) {
  if (!force && screenCache.value && Date.now() - screenCache.at < 30000) return screenCache.value
  const result = await callDriver('get_screen_size', {}, 10000)
  if (!result.ok) throw new Error(result.text || '读不到屏幕尺寸')
  const s = result.structured || {}
  const value = {
    width: Number(s.width) || 0,
    height: Number(s.height) || 0,
    scale: Number(s.scale_factor) || 1,
  }
  if (!value.width || !value.height) throw new Error('驱动返回的屏幕尺寸是 0，不能用来换算坐标')
  screenCache = { at: Date.now(), value }
  return value
}

let shotSeq = 0
let capturing = null

/** 截一张 PNG 到临时文件，读进内存后立刻删。并发调用会复用同一次采集。 */
export async function capturePng() {
  if (capturing) return capturing
  capturing = (async () => {
    fs.mkdirSync(getFrameDir(), { recursive: true })
    const file = path.join(getFrameDir(), 'shot-' + process.pid + '-' + (shotSeq++ % 3) + '.png')
    try {
      const result = await callDriver('get_desktop_state', { screenshot_out_file: file }, 30000)
      if (!result.ok) throw new Error(result.text || '截图失败')
      const buf = fs.readFileSync(file)
      const s = result.structured || {}
      return {
        buf,
        width: Number(s.screenshot_width) || 0,
        height: Number(s.screenshot_height) || 0,
        captureMs: result.ms,
      }
    } finally {
      try {
        fs.unlinkSync(file)
      } catch {
        // 已经被删掉就无所谓
      }
    }
  })().finally(() => {
    capturing = null
  })
  return capturing
}

/** 一张可以直接塞给浏览器的帧（有 sharp 出 JPEG，没有就原样给 PNG）。 */
export async function captureFrame(quality) {
  const png = await capturePng()
  const sharp = await getSharp()
  if (sharp) {
    const started = Date.now()
    try {
      const buf = await sharp(png.buf).jpeg({ quality: Math.max(35, Math.min(90, Number(quality) || 60)) }).toBuffer()
      return { buf, mime: 'image/jpeg', width: png.width || 0, height: png.height || 0, captureMs: png.captureMs, encodeMs: Date.now() - started, encoder: 'jpeg' }
    } catch {
      // 编码失败就退回 PNG，别让预览整块黑掉
    }
  }
  return { buf: png.buf, mime: 'image/png', width: png.width || 0, height: png.height || 0, captureMs: png.captureMs, encodeMs: 0, encoder: 'png' }
}

/* ── 窗口列表 ────────────────────────────────────────────────── */

export async function listWindows() {
  const result = await callDriver('list_windows', { on_screen_only: true }, 15000)
  if (!result.ok) throw new Error(result.text || '列窗口失败')
  const s = result.structured || {}
  const raw = Array.isArray(s.windows) ? s.windows : Array.isArray(s._legacy_windows) ? s._legacy_windows : []
  return raw.map((item) => ({
    pid: Number(item.pid) || 0,
    windowId: item.window_id === undefined ? (item.windowId || 0) : Number(item.window_id),
    title: String(item.title || ''),
    app: String(item.app_name || item.appName || ''),
    minimized: !!item.minimized,
    bounds: item.bounds
      ? { x: item.bounds.x, y: item.bounds.y, w: item.bounds.width, h: item.bounds.height }
      : { x: item.x, y: item.y, w: item.width, h: item.height },
  }))
}

export async function getCursor() {
  const result = await callDriver('get_cursor_position', {}, 8000)
  if (!result.ok) return null
  const s = result.structured || {}
  const x = Number(s.x)
  const y = Number(s.y)
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null
  return { x, y }
}

