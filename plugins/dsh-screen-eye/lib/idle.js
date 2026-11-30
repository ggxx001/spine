/**
 * 让位闸：主人在用键鼠的时候，让屏幕之眼先让开。
 *
 * dsh-gaga-hands 那套 python 手眼用 GetLastInputInfo 做到这件事，这里用两条路：
 *   1. Electron 的 powerMonitor.getSystemIdleTime()：宿主就是 Electron，最省事；
 *   2. 拿不到就退回 FFI（DSH 自带 koffi）读 user32.GetLastInputInfo。
 * 两条都不通时**不假装有闸**：probe 里写明原因，页面上标「让位闸不可用」，
 * 第一次因此放行的动作也会在「最近动作」里留一条，绝不静默。
 */
import path from 'node:path'
import { createRequire } from 'node:module'
import { msg } from './state.js'

let source = ''
let electronPowerMonitor = null
let ffiReadIdleMs = null
let tried = false
let probe = { ok: false, source: '', error: '还没试过' }
let warned = false

function setProbe(ok, src, error) {
  probe = { ok, source: src, error: error || '' }
  source = src
  return ok
}

async function tryElectron() {
  try {
    const mod = await import('electron')
    const pm = (mod && mod.powerMonitor) || (mod && mod.default && mod.default.powerMonitor)
    if (pm && typeof pm.getSystemIdleTime === 'function') {
      electronPowerMonitor = pm
      return setProbe(true, 'electron.powerMonitor', '')
    }
    return setProbe(false, '', 'electron 模块里没有 powerMonitor')
  } catch (error) {
    return setProbe(false, '', 'import electron 失败：' + msg(error))
  }
}

function tryFfi() {
  try {
    const root = process.resourcesPath ? path.join(String(process.resourcesPath), 'app.asar.unpacked') : ''
    if (!root) return setProbe(false, '', '不在 Electron 里，没有 resourcesPath')
    const req = createRequire(path.join(root, 'package.json'))
    const koffi = req('koffi')
    const lib = koffi.load('user32.dll')
    const LASTINPUTINFO = koffi.struct('LASTINPUTINFO', { cbSize: 'uint32', dwTime: 'uint32' })
    const GetLastInputInfo = lib.func('bool __stdcall GetLastInputInfo(LASTINPUTINFO *plii)')
    const GetTickCount64 = lib.func('uint64 __stdcall GetTickCount64()')
    ffiReadIdleMs = () => {
      const info = { cbSize: 8, dwTime: 0 }
      if (!GetLastInputInfo(info)) throw new Error('GetLastInputInfo 返回 false')
      const now = Number(GetTickCount64())
      return Math.max(0, now - Number(info.dwTime))
    }
    ffiReadIdleMs()
    return setProbe(true, 'koffi.GetLastInputInfo', '')
  } catch (error) {
    return setProbe(false, '', 'FFI 读取失败：' + msg(error))
  }
}

/** 距上次真实键鼠输入多少秒；读不到返回 null。 */
export async function getIdleSeconds() {
  if (!tried) {
    tried = true
    if (!(await tryElectron())) tryFfi()
  }
  if (electronPowerMonitor) {
    try {
      const seconds = Number(electronPowerMonitor.getSystemIdleTime())
      if (Number.isFinite(seconds) && seconds >= 0) return seconds
      return null
    } catch (error) {
      probe = { ok: false, source: '', error: 'powerMonitor 读失败：' + msg(error) }
      electronPowerMonitor = null
      return null
    }
  }
  if (ffiReadIdleMs) {
    try {
      return ffiReadIdleMs() / 1000
    } catch (error) {
      probe = { ok: false, source: '', error: 'FFI 读失败：' + msg(error) }
      ffiReadIdleMs = null
      return null
    }
  }
  return null
}

export function idleGateStatus() {
  return { ok: probe.ok, source: probe.source || source, error: probe.error || '' }
}

/** 只用来「第一次放行时提醒一次」，避免每次都刷屏。 */
export function takeIdleWarnOnce() {
  if (warned || probe.ok) return ''
  warned = true
  return '让位闸不可用（' + (probe.error || '原因未知') + '）：这次只能在「允许操作」和区域上把关，没法判断你是不是正在用键鼠。'
}
