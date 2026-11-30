/**
 * 屏幕之眼 · 状态层
 *
 * 所有会变的东西都落成磁盘上两个小 JSON，和DSH的手眼共用同一个目录：
 *   perm.json        允许不允许动手（dsh-gaga-hands 读的是同一个文件，两边天然同步）
 *   screen-eye.json  允许操作的区域、预览帧率、画质
 *
 * 为什么不用内存：重启 DSH 之后「我刚圈好的区域」不能丢，丢了 AI 就会来问一遍。
 * 为什么不写进 DSH 配置目录：那两个开关属于这台机器的「手」，和手眼脚本放在一起更好找。
 * 目录可在 cordis 配置里用 baseDir 覆盖（默认 <WORKSPACE>\eye-test）。
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const DEFAULT_BASE = '<WORKSPACE>\\eye-test'

let baseDir = DEFAULT_BASE
let frameDir = ''

/** 由宿主 apply() 调用，允许配置换目录（换目录主要给自检/多份安装用）。 */
export function configure(options) {
  const nextBase = options && typeof options.baseDir === 'string' && options.baseDir.trim() ? options.baseDir.trim() : ''
  if (nextBase) baseDir = path.resolve(nextBase)
  const nextFrames = options && typeof options.frameDir === 'string' && options.frameDir.trim() ? options.frameDir.trim() : ''
  frameDir = nextFrames ? path.resolve(nextFrames) : path.join(os.tmpdir(), 'dsh-screen-eye-' + process.pid)
  return { baseDir, frameDir }
}

export function getBaseDir() {
  return baseDir
}

export function getPermFile() {
  return path.join(baseDir, 'perm.json')
}

export function getStateFile() {
  return path.join(baseDir, 'screen-eye.json')
}

export function getFrameDir() {
  if (!frameDir) frameDir = path.join(os.tmpdir(), 'dsh-screen-eye-' + process.pid)
  return frameDir
}

const DEFAULTS = {
  // region = null 表示「还没圈」，此时所有动手的动作都会被拒绝（只看不受限）
  region: null,
  fps: 8,
  quality: 60,
}

/** 读 JSON，坏文件当没有，绝不因为一个空文件把整个插件拖崩。 */
export function readJson(file, fallback) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'))
  } catch {
    return fallback
  }
}

function writeJson(file, value) {
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true })
    const tmp = file + '.tmp-' + process.pid
    fs.writeFileSync(tmp, JSON.stringify(value), 'utf8')
    fs.renameSync(tmp, file)
  } catch (error) {
    throw new Error('写不进 ' + file + '：' + msg(error) + '（检查这个目录存不存在、有没有被占用）')
  }
}

export function msg(error) {
  if (!error) return '未知错误'
  return String(error.message || error.code || error)
}

/* ── 权限闸门（与 dsh-gaga-hands 共用 perm.json）──────────────────── */

export function readPerm() {
  const file = getPermFile()
  const raw = readJson(file, null)
  if (!raw || typeof raw !== 'object') {
    // 文件不存在时按「允许」处理，和 dsh-gaga-hands 的判断保持一致；但没圈区域照样动不了手。
    const exists = fs.existsSync(file)
    return { allow: true, missing: !exists }
  }
  return { allow: raw.allow !== false, missing: false }
}

export function writePerm(allow) {
  writeJson(getPermFile(), { allow: !!allow })
  return readPerm()
}

/* ── 区域 / 帧率 / 画质 ──────────────────────────────────────────── */

function clampRegion(region, screen) {
  if (!region || typeof region !== 'object') return null
  const x = Math.round(Number(region.x))
  const y = Math.round(Number(region.y))
  const w = Math.round(Number(region.w))
  const h = Math.round(Number(region.h))
  if (![x, y, w, h].every((n) => Number.isFinite(n))) return null
  const maxW = screen && screen.width ? screen.width : Infinity
  const maxH = screen && screen.height ? screen.height : Infinity
  const left = Math.max(0, Math.min(x, maxW - 40))
  const top = Math.max(0, Math.min(y, maxH - 40))
  const width = Math.max(40, Math.min(w, maxW - left))
  const height = Math.max(40, Math.min(h, maxH - top))
  return { x: left, y: top, w: width, h: height, full: !!region.full }
}

export function readState(screen) {
  const raw = readJson(getStateFile(), {}) || {}
  const fps = Math.max(1, Math.min(15, Math.round(Number(raw.fps) || DEFAULTS.fps)))
  const quality = Math.max(35, Math.min(90, Math.round(Number(raw.quality) || DEFAULTS.quality)))
  return { region: clampRegion(raw.region, screen), fps, quality }
}

export function writeState(patch, screen) {
  const cur = readState(screen)
  const next = { ...cur }
  if (patch && 'region' in patch) next.region = patch.region ? clampRegion(patch.region, screen) : null
  if (patch && patch.fps !== undefined) next.fps = Math.max(1, Math.min(15, Math.round(Number(patch.fps) || cur.fps)))
  if (patch && patch.quality !== undefined) next.quality = Math.max(35, Math.min(90, Math.round(Number(patch.quality) || cur.quality)))
  writeJson(getStateFile(), next)
  return next
}

/** 点是否落在允许区域里。region 为空 → 一律不算（调用方应先提示没圈区域）。 */
export function insideRegion(region, x, y) {
  if (!region) return false
  return x >= region.x && x < region.x + region.w && y >= region.y && y < region.y + region.h
}

/* ── 动作回显（页面那块「最近动作」）────────────────────────────── */

const LOG_MAX = 20
const actionLog = []

export function pushLog(entry) {
  actionLog.unshift({ at: new Date().toISOString(), ...entry })
  if (actionLog.length > LOG_MAX) actionLog.length = LOG_MAX
}

export function listLog(limit = 8) {
  return actionLog.slice(0, Math.max(1, Math.min(LOG_MAX, limit)))
}

/* ── 撤销栈 ─────────────────────────────────────────────────────── */

const undoStack = []

/** entry.run 为 null 表示这一步撤不回来（比如点击），但仍然占位，好让人知道上一步是什么。 */
export function pushUndo(entry) {
  undoStack.push({ id: undoStack.length + 1, at: Date.now(), ...entry })
  if (undoStack.length > 20) undoStack.shift()
}

export function undoCount() {
  return undoStack.filter((item) => typeof item.run === 'function').length
}

export function peekUndo() {
  return undoStack.length ? undoStack[undoStack.length - 1] : null
}

export function popUndo() {
  return undoStack.pop() || null
}

export function clearUndo() {
  undoStack.length = 0
}

// 2026-11-07 兼容层：index.js 还在用旧版常量导出
export const BASE_DIR = DEFAULT_BASE
export const PERM_FILE = path.join(DEFAULT_BASE, 'perm.json')
export const STATE_FILE = path.join(DEFAULT_BASE, 'screen-eye.json')
export const FRAME_DIR = path.join(os.tmpdir(), 'dsh-screen-eye-' + process.pid)

