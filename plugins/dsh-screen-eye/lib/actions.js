/**
 * 屏幕之眼 · 动作层（闸门在这里，不在驱动里）
 *
 * 顺序永远是：先看权限 → 再看区域 → 再碰驱动。
 * 任何一步不满足都立刻回一句人话原因，绝不「答应了没做还不报错」。
 * 每一步都尽量留一条撤销路径；点击这种真的撤不回来的，就明说撤不回来，不许假装。
 */
import fs from 'node:fs'
import path from 'node:path'
import { getFrameDir, insideRegion, pushLog, pushUndo, readPerm, readState, msg } from './state.js'
import { callDriver, capturePng, getCursor, getScreen } from './driver.js'

const TARGET = { kind: 'desktop', display_id: 'primary' }
const BUTTONS = ['left', 'right', 'middle']
const DIRECTIONS = ['up', 'down', 'left', 'right']

function fail(code, error, extra) {
  return { ok: false, code, error, text: error, ...(extra || {}) }
}

/** 权限 + 区域 + 光标位置的统一检查；point 给了就查这个点，没给就查光标现在的位置。 */
async function gate(point) {
  const perm = readPerm()
  if (!perm.allow) {
    return fail(409, '「允许操作」现在是关着的（和DSH的按钮是同一个开关）。要动手就先去设置里打开它。')
  }
  let screen
  try {
    screen = await getScreen()
  } catch (error) {
    return fail(503, '读不到屏幕尺寸，所以不敢动手：' + msg(error))
  }
  const state = readState(screen)
  if (!state.region) {
    return fail(409, '还没圈定允许操作的区域。打开「设置 → 屏幕之眼」，点「圈区域」拖一个框（或者明确点「允许全屏」）。没圈之前我只看不动。')
  }
  let probe = point
  if (!probe) {
    probe = await getCursor()
    if (!probe) return fail(503, '读不到光标位置，为了保证不越界，这次不动手。')
  }
  if (!insideRegion(state.region, probe.x, probe.y)) {
    return fail(403, '这个位置 (' + Math.round(probe.x) + ', ' + Math.round(probe.y) + ') 在允许区域之外，不做。区域是 x=' + state.region.x + ' y=' + state.region.y + ' 宽 ' + state.region.w + ' 高 ' + state.region.h + '。')
  }
  return { ok: true, screen, region: state.region, probe }
}

/** 预检（dryRun 用）：不碰驱动，只判权限/区域/光标。 */
export async function precheck(input) {
  const body = input && typeof input === 'object' ? input : {}
  const hasPoint = Number.isFinite(Number(body.x)) && Number.isFinite(Number(body.y))
  return gate(hasPoint ? { x: Number(body.x), y: Number(body.y) } : null)
}

function record(entry) {
  pushLog(entry)
}

export async function perform(input) {
  const kind = String((input && input.kind) || '')
  if (kind === 'click') return performClick(input)
  if (kind === 'type') return performType(input)
  if (kind === 'key') return performKey(input)
  if (kind === 'scroll') return performScroll(input)
  return fail(400, '不认识的动作「' + kind + '」，只支持 click / type / key / scroll。')
}

/* ── 点击 ────────────────────────────────────────────────────── */

async function performClick(input) {
  const x = Number(input.x)
  const y = Number(input.y)
  if (!Number.isFinite(x) || !Number.isFinite(y)) return fail(400, '点击要给 x 和 y（屏幕像素，和预览图同一个坐标系）。')
  const button = BUTTONS.includes(input.button) ? input.button : 'left'
  const count = Math.max(1, Math.min(3, Math.round(Number(input.count) || 1)))

  const gateResult = await gate({ x, y })
  if (!gateResult.ok) {
    record({ kind: 'click', label: '点击 (' + x + ', ' + y + ')', ok: false, error: gateResult.error })
    return gateResult
  }

  const result = await callDriver('click', { x, y, button, count, target: TARGET }, 15000)
  const text = result.ok ? '点了 (' + Math.round(x) + ', ' + Math.round(y) + ')，' + (button === 'left' ? '左键' : button === 'right' ? '右键' : '中键') + (count > 1 ? ' ' + count + ' 下' : '') : '点击失败：' + (result.text || result.errorCode || '驱动没给原因')
  record({ kind: 'click', label: text, ok: result.ok, error: result.ok ? '' : text })

  if (!result.ok) {
    return fail(502, text, { driver: result.text })
  }

  pushUndo({
    kind: 'click',
    label: '点击 (' + Math.round(x) + ', ' + Math.round(y) + ')',
    run: null,
    note: '点击这一步撤不回来（没法知道刚才那一下点开了什么）。要撤回请人来判断，或者自己再点一次原位置。',
  })

  return { ok: true, text, x: Math.round(x), y: Math.round(y), button, count, driver: result.text, ms: result.ms }
}

/* ── 打字 ────────────────────────────────────────────────────── */

async function performType(input) {
  const text = String((input && input.text) || '')
  if (!text) return fail(400, '要打的字是空的。')
  if (text.length > 2000) return fail(400, '一次最多打 2000 个字（这次 ' + text.length + '）。')

  const gateResult = await gate()
  if (!gateResult.ok) {
    record({ kind: 'type', label: '打字 ' + text.length + ' 字', ok: false, error: gateResult.error })
    return gateResult
  }

  const result = await callDriver('type_text', { text, scope: 'desktop' }, 30000)
  const chars = Array.from(text).length
  const textOut = result.ok ? '打了 ' + chars + ' 个字' : '打字失败：' + (result.text || result.errorCode || '驱动没给原因')
  record({ kind: 'type', label: textOut + (result.ok ? '（' + text.slice(0, 24) + (text.length > 24 ? '…' : '') + '）' : ''), ok: result.ok, error: result.ok ? '' : textOut })

  if (!result.ok) {
    return fail(502, textOut, { driver: result.text })
  }

  const undoChars = Math.min(chars, 300)
  pushUndo({
    kind: 'type',
    label: '打了 ' + chars + ' 个字',
    note: '撤销＝在同一个地方按 ' + undoChars + ' 次退格，把刚打的字删掉',
    run: async () => {
      const again = await gate()
      if (!again.ok) return fail(again.code || 403, '撤销没做：' + again.error)
      let done = 0
      for (let i = 0; i < undoChars; i++) {
        const pressed = await callDriver('press_key', { key: 'backspace', scope: 'desktop' }, 10000)
        if (!pressed.ok) {
          return fail(502, '撤销只做了 ' + done + ' / ' + undoChars + ' 次退格就失败了：' + (pressed.text || pressed.errorCode || '驱动没给原因'))
        }
        done += 1
        await new Promise((resolve) => setTimeout(resolve, 12))
      }
      return { ok: true, text: '已按 ' + done + ' 次退格，把刚打的 ' + chars + ' 个字删掉了（多出来的 ' + Math.max(0, chars - undoChars) + ' 个字符超出 300 上限，需要你手动清）' }
    },
  })

  return { ok: true, text: textOut, chars, driver: result.text, ms: result.ms }
}

/* ── 按键 ────────────────────────────────────────────────────── */

async function performKey(input) {
  const key = String((input && input.key) || '').trim()
  if (!key) return fail(400, '要按哪个键？例如 return / tab / escape / f5 / ctrl+z 请用 key+modifiers。')
  const modifiers = Array.isArray(input.modifiers) ? input.modifiers.map(String).filter(Boolean) : []

  const gateResult = await gate()
  if (!gateResult.ok) {
    record({ kind: 'key', label: '按键 ' + key, ok: false, error: gateResult.error })
    return gateResult
  }

  const args = { key, scope: 'desktop' }
  if (modifiers.length) args.modifiers = modifiers
  const result = await callDriver('press_key', args, 15000)
  const label = '按了 ' + (modifiers.length ? modifiers.join('+') + '+' : '') + key
  const textOut = result.ok ? label : '按键失败：' + (result.text || result.errorCode || '驱动没给原因')
  record({ kind: 'key', label: result.ok ? label : textOut, ok: result.ok, error: result.ok ? '' : textOut })

  if (!result.ok) return fail(502, textOut, { driver: result.text })

  pushUndo({
    kind: 'key',
    label,
    run: null,
    note: '按下的键撤不回来（不知道它触发了什么）。刚才是 ' + label + '。',
  })

  return { ok: true, text: textOut, driver: result.text, ms: result.ms }
}

/* ── 滚轮 ────────────────────────────────────────────────────── */

async function performScroll(input) {
  const direction = DIRECTIONS.includes(input.direction) ? input.direction : ''
  if (!direction) return fail(400, '滚轮方向只能是 up / down / left / right。')
  const amount = Math.max(1, Math.min(50, Math.round(Number(input.amount) || 3)))

  const gateResult = await gate()
  if (!gateResult.ok) {
    record({ kind: 'scroll', label: '滚轮 ' + direction + ' ' + amount, ok: false, error: gateResult.error })
    return gateResult
  }
  const at = gateResult.probe

  const result = await callDriver('scroll', { direction, amount, by: 'line', scope: 'desktop', x: at.x, y: at.y }, 15000)
  const textOut = result.ok ? '在 (' + Math.round(at.x) + ', ' + Math.round(at.y) + ') 向' + direction + '滚了 ' + amount + ' 格' : '滚轮失败：' + (result.text || result.errorCode || '驱动没给原因')
  record({ kind: 'scroll', label: textOut, ok: result.ok, error: result.ok ? '' : textOut })
  if (!result.ok) return fail(502, textOut, { driver: result.text })

  const opposite = { up: 'down', down: 'up', left: 'right', right: 'left' }[direction]
  pushUndo({
    kind: 'scroll',
    label: '向' + direction + '滚 ' + amount + ' 格',
    note: '撤销＝反向滚回去 ' + amount + ' 格',
    run: async () => {
      const again = await gate()
      if (!again.ok) return fail(again.code || 403, '撤销没做：' + again.error)
      const back = await callDriver('scroll', { direction: opposite, amount, by: 'line', scope: 'desktop', x: at.x, y: at.y }, 15000)
      if (!back.ok) return fail(502, '反向滚动失败：' + (back.text || back.errorCode || '驱动没给原因'))
      return { ok: true, text: '已经反向滚回去 ' + amount + ' 格' }
    },
  })

  return { ok: true, text: textOut, driver: result.text, ms: result.ms }
}

/* ── 看屏（给 AI 的一张静态图）────────────────────────────────── */

export async function look() {
  const png = await capturePng()
  fs.mkdirSync(getFrameDir(), { recursive: true })
  const file = path.join(getFrameDir(), 'look-' + Date.now() + '.png')
  fs.writeFileSync(file, png.buf)
  pruneLooks()
  return { file, width: png.width, height: png.height, captureMs: png.captureMs }
}

function pruneLooks() {
  try {
    const files = fs.readdirSync(getFrameDir())
      .filter((name) => name.startsWith('look-') && name.endsWith('.png'))
      .map((name) => ({ name, at: fs.statSync(path.join(getFrameDir(), name)).mtimeMs }))
      .sort((a, b) => b.at - a.at)
    for (const item of files.slice(4)) {
      try {
        fs.unlinkSync(path.join(getFrameDir(), item.name))
      } catch {
        // 删不掉不影响这次看屏
      }
    }
  } catch {
    // 目录还没建起来就不用清理
  }
}

