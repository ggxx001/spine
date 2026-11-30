/**
 * 屏幕之眼（dsh-screen-eye）· 宿主半
 *
 * 一个插件，两个出口：
 *   人  → 设置里的控制台（client.js）：实时预览、点一下就是真点、打字/快捷键/滚轮、圈区域
 *   AI  → screen_eye_* 工具：看一张、点、打字、按键、滚动、列窗口、撤销
 *
 * 三条底线（写在代码里，不靠自觉）：
 *   1. 出错能退：能撤的动作都进撤销栈；点击撤不回来就明说。
 *   2. 不静默失败：任何拒绝/失败都带中文原因，页面和工具都能看到。
 *   3. 权限可控：默认没有区域＝只看不动；区域外的点一律拒绝；全屏必须人显式开。
 *
 * 与 dsh-gaga-hands 的关系：共用 <WORKSPACE>\eye-test\perm.json。它关，这里也动不了。
 */
import { createHash } from 'node:crypto'
import {
  BASE_DIR,
  FRAME_DIR,
  PERM_FILE,
  STATE_FILE,
  insideRegion,
  listLog,
  msg,
  peekUndo,
  popUndo,
  pushLog,
  readPerm,
  readState,
  undoCount,
  writePerm,
  writeState,
} from './lib/state.js'
import {
  captureFrame,
  disposeDriver,
  driverStatus,
  getCursor,
  getScreen,
  getSharp,
  listWindows,
} from './lib/driver.js'
import { look, perform, precheck } from './lib/actions.js'

export const inject = ['tools']

/* ── 小工具 ───────────────────────────────────────────────────── */

function jsonSafe(value) {
  try {
    return JSON.parse(JSON.stringify(value))
  } catch {
    return { ok: false, error: '结果无法序列化成 JSON（插件内部错误）' }
  }
}

function send(res, code, obj) {
  try {
    res.statusCode = code
    res.setHeader('content-type', 'application/json; charset=utf-8')
    res.setHeader('cache-control', 'no-store')
    res.end(JSON.stringify(obj))
  } catch {
    // 连接已经断了
  }
}

function readBody(req, limit = 64 * 1024) {
  return new Promise((resolve) => {
    let size = 0
    const chunks = []
    req.on('data', (chunk) => {
      size += chunk.length
      if (size > limit) {
        req.destroy()
        resolve('')
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')))
    req.on('error', () => resolve(''))
  })
}

async function readJsonBody(req) {
  const text = await readBody(req)
  if (!text) return {}
  try {
    return JSON.parse(text) || {}
  } catch {
    return {}
  }
}

function localOnly(req) {
  const host = String((req.headers && req.headers.host) || '').toLowerCase()
  const name = host.startsWith('[') ? host.slice(0, host.indexOf(']') + 1) : host.split(':')[0]
  return name === '127.0.0.1' || name === 'localhost' || name === '[::1]' || name === '::1' || name === ''
}

/* ── 预览循环 ─────────────────────────────────────────────────── */

function createPreview() {
  const state = {
    on: false,
    fps: 8,
    timer: null,
    busy: false,
    frame: null,
    at: 0,
    lastRequest: 0,
    error: '',
  }

  function stop(reason) {
    state.on = false
    if (state.timer) {
      clearTimeout(state.timer)
      state.timer = null
    }
    if (reason) pushLog({ kind: 'preview', label: '预览停了：' + reason, ok: true })
  }

  async function tick() {
    state.timer = null
    if (!state.on) return
    if (Date.now() - state.lastRequest > 20000) {
      stop('二十秒没人看，自动停，省 CPU')
      return
    }
    if (!state.busy) {
      state.busy = true
      try {
        if (readPerm().allow) {
          const runtime = readState(await getScreen())
          const frame = await captureFrame(runtime.quality)
          state.frame = frame
          state.at = Date.now()
          state.error = ''
        }
      } catch (error) {
        state.error = msg(error)
        stop('截图出错：' + state.error)
        return
      } finally {
        state.busy = false
      }
    }
    if (!state.on) return
    const gap = Math.max(60, Math.round(1000 / Math.max(1, state.fps)))
    state.timer = setTimeout(tick, Math.max(20, gap - (Date.now() - state.at)))
    if (state.timer.unref) state.timer.unref()
  }

  function start() {
    if (state.on) return
    state.on = true
    state.lastRequest = Date.now()
    if (state.timer) clearTimeout(state.timer)
    state.timer = setTimeout(tick, 0)
    if (state.timer.unref) state.timer.unref()
  }

  return { state, start, stop }
}

/* ── 工具定义 ─────────────────────────────────────────────────── */

const TOOL_DEFS = [
  {
    name: 'screen_eye_look',
    description: [
      '看屏幕：截一张当前整屏图，存成 PNG，返回文件路径。',
      '拿到路径后用 read_image 看内容——这张图就是真实的屏幕，和你能点到的坐标是同一个坐标系。',
      '每次只截一张，看完再决定下一步；连着截会因为每张约 1.5MB 把上下文吃光。',
      '返回里还带权限状态：allow=false（用户关了「允许操作」）或 region=null（还没圈允许区域）时，后面所有动手工具都会被拒绝。',
    ].join(''),
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    async run() {
      const shot = await look()
      const perm = readPerm()
      let screen = null
      try {
        screen = await getScreen()
      } catch {
        screen = null
      }
      return {
        ok: true,
        path: shot.file,
        width: shot.width,
        height: shot.height,
        captureMs: shot.captureMs,
        allow: perm.allow,
        region: screen ? readState(screen).region : null,
        hint: '用 read_image 打开 path 看内容。坐标＝图片像素坐标。',
      }
    },
    render(args, value) {
      if (!value || value.ok === false) return [{ type: 'text', text: '❌ 截图失败：' + ((value && value.error) || '未知原因') }]
      const lines = ['✅ 屏幕已截好：' + value.path + '（' + value.width + '×' + value.height + '，' + value.captureMs + 'ms）']
      lines.push('用 read_image 打开它就能看到内容；图片像素坐标＝点击坐标。')
      if (value.allow === false) lines.push('⚠️ 但用户关掉了「允许操作」，现在只能看不能动。')
      else if (!value.region) lines.push('⚠️ 还没圈允许操作的区域，动手前需要人在设置页里圈一块。')
      else lines.push('允许区域：x=' + value.region.x + ' y=' + value.region.y + ' 宽=' + value.region.w + ' 高=' + value.region.h)
      return [{ type: 'text', text: lines.join('\n') }]
    },
  },
  {
    name: 'screen_eye_windows',
    description: '列当前屏幕上的窗口（标题、进程、窗口 ID、位置尺寸）。用来确认「要点的东西在哪个窗口」，不要用它代替看屏。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    async run() {
      const windows = await listWindows()
      return { ok: true, count: windows.length, windows }
    },
    render(args, value) {
      if (!value || value.ok === false) return [{ type: 'text', text: '❌ 列窗口失败：' + ((value && value.error) || '未知原因') }]
      const lines = ['✅ 屏幕上 ' + value.count + ' 个窗口：']
      for (const w of value.windows.slice(0, 15)) {
        lines.push('- ' + (w.title || '(无标题)') + ' ｜ pid ' + w.pid + ' ｜ 窗口 ' + w.windowId + ' ｜ ' + w.bounds.w + '×' + w.bounds.h + ' @(' + w.bounds.x + ',' + w.bounds.y + ')')
      }
      return [{ type: 'text', text: lines.join('\n') }]
    },
  },
  {
    name: 'screen_eye_click',
    description: [
      '按坐标点一下屏幕（真实鼠标点击）。x/y 是屏幕像素坐标，先用 screen_eye_look 的图量好。',
      '点了就撤不回来——所以点之前最好先用 screen_eye_look 确认那个位置是什么。',
      '落在「允许区域」之外的点击会被直接拒绝；用户关了「允许操作」时也会被拒绝，两种都会返回中文原因。',
    ].join(''),
    parameters: {
      type: 'object',
      properties: {
        x: { type: 'number', description: '屏幕像素 X（和 screen_eye_look 的图同一坐标系）' },
        y: { type: 'number', description: '屏幕像素 Y' },
        button: { type: 'string', enum: ['left', 'right', 'middle'], description: '鼠标键，默认 left' },
        count: { type: 'number', description: '点几下，1–3，默认 1（2＝双击）' },
      },
      required: ['x', 'y'],
      additionalProperties: false,
    },
    async run(args) {
      return perform({ kind: 'click', x: args.x, y: args.y, button: args.button, count: args.count })
    },
    render(args, value) {
      return [{ type: 'text', text: (value && value.ok ? '✅ ' : '❌ ') + ((value && value.text) || (value && value.error) || '没有结果') }]
    },
  },
  {
    name: 'screen_eye_type',
    description: [
      '往当前前台窗口的焦点处打字（真实键盘输入）。先把光标点到输入框——打字没有坐标参数，打给谁由焦点决定。',
      '打字是可撤销的：撤销时会按退格把刚打的字删掉。',
      '光标不在允许区域内时会被拒绝；这一步是为了防止手跑到区域外打字。',
    ].join(''),
    parameters: {
      type: 'object',
      properties: { text: { type: 'string', description: '要输入的文字（最多 2000 字）' } },
      required: ['text'],
      additionalProperties: false,
    },
    async run(args) {
      return perform({ kind: 'type', text: args.text })
    },
    render(args, value) {
      return [{ type: 'text', text: (value && value.ok ? '✅ ' : '❌ ') + ((value && value.text) || (value && value.error) || '没有结果') }]
    },
  },
  {
    name: 'screen_eye_key',
    description: [
      '按一个键（真实键盘）。key 用驱动认识的键名：return / tab / escape / space / backspace / delete / up / down / left / right / home / end / pageup / pagedown / f1–f12 / 单个字母和数字。组合键用 modifiers 传 ctrl / shift / alt / win。',
      '快捷键撤不回来，按之前确认前台窗口对。',
      '光标不在允许区域内时会被拒绝。',
    ].join(''),
    parameters: {
      type: 'object',
      properties: {
        key: { type: 'string', description: '键名，例如 return / escape / f5 / a' },
        modifiers: { type: 'array', items: { type: 'string' }, description: '同时按住的修饰键：ctrl / shift / alt / win' },
      },
      required: ['key'],
      additionalProperties: false,
    },
    async run(args) {
      return perform({ kind: 'key', key: args.key, modifiers: args.modifiers })
    },
    render(args, value) {
      return [{ type: 'text', text: (value && value.ok ? '✅ ' : '❌ ') + ((value && value.text) || (value && value.error) || '没有结果') }]
    },
  },
  {
    name: 'screen_eye_scroll',
    description: '在光标位置滚动滚轮。direction 是 up/down/left/right，amount 是格数（1–50，默认 3）。可撤销：撤销＝反向滚回去。',
    parameters: {
      type: 'object',
      properties: {
        direction: { type: 'string', enum: ['up', 'down', 'left', 'right'] },
        amount: { type: 'number', description: '滚几格，默认 3' },
      },
      required: ['direction'],
      additionalProperties: false,
    },
    async run(args) {
      return perform({ kind: 'scroll', direction: args.direction, amount: args.amount })
    },
    render(args, value) {
      return [{ type: 'text', text: (value && value.ok ? '✅ ' : '❌ ') + ((value && value.text) || (value && value.error) || '没有结果') }]
    },
  },
  {
    name: 'screen_eye_undo',
    description: [
      '撤销上一步动手的动作。只有「打字」和「滚轮」能真的撤回（退格删掉 / 反着滚回去）。',
      '点击和快捷键撤不回来，会明确告诉你上一步是什么，需要人来决定怎么办。',
      '撤销本身也要过权限闸门：用户关了「允许操作」或光标跑到区域外时，撤销同样会被拒绝。',
    ].join(''),
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    async run() {
      return undoLast()
    },
    render(args, value) {
      if (!value || value.ok === false) return [{ type: 'text', text: '❌ ' + ((value && value.error) || '撤销没做成') }]
      return [{ type: 'text', text: '✅ ' + (value.text || '已撤销') }]
    },
  },
  {
    name: 'screen_eye_region',
    description: '看「允许操作」的区域和开关状态。区域只能由人在「设置 → 屏幕之眼」里圈，AI 不能自己改——这是故意设计的。',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    async run() {
      const perm = readPerm()
      const screen = await getScreen()
      const runtime = readState(screen)
      return { ok: true, allow: perm.allow, region: runtime.region, screen, fps: runtime.fps, quality: runtime.quality }
    },
    render(args, value) {
      if (!value || value.ok === false) return [{ type: 'text', text: '❌ ' + ((value && value.error) || '读不到状态') }]
      const lines = ['屏幕 ' + value.screen.width + '×' + value.screen.height + '（缩放 ' + value.screen.scale + '）']
      lines.push(value.allow ? '动手开关：开着' : '动手开关：关着（用户不允许动）')
      lines.push(value.region ? '允许区域：x=' + value.region.x + ' y=' + value.region.y + ' 宽=' + value.region.w + ' 高=' + value.region.h : '允许区域：还没圈（只看不动）')
      return [{ type: 'text', text: lines.join('\n') }]
    },
  },
]

/* ── 撤销 ─────────────────────────────────────────────────────── */

async function undoLast() {
  const entry = peekUndo()
  if (!entry) return { ok: false, error: '还没有可撤销的动作。' }
  if (typeof entry.run !== 'function') {
    return {
      ok: false,
      error: '上一步是「' + entry.label + '」，这一步撤不回来。' + (entry.note || ''),
      undoable: false,
      last: { kind: entry.kind, label: entry.label, note: entry.note || '' },
    }
  }
  let result
  try {
    result = await entry.run()
  } catch (error) {
    return { ok: false, error: '撤销时出错：' + msg(error) }
  }
  if (!result || result.ok === false) {
    pushLog({ kind: 'undo', label: '撤销没成功：' + ((result && (result.error || result.text)) || '未知原因'), ok: false })
    return { ok: false, error: (result && (result.error || result.text)) || '撤销失败' }
  }
  popUndo()
  pushLog({ kind: 'undo', label: '撤销了「' + entry.label + '」：' + (result.text || ''), ok: true })
  return { ok: true, text: '撤销了「' + entry.label + '」：' + (result.text || '完成'), remaining: undoCount() }
}

/* ── 插件本体 ─────────────────────────────────────────────────── */

export function apply(ctx, config) {
  const preview = createPreview()

  // ── AI 的工具 ───────────────────────────────────────────────
  ctx.effect(() => {
    const disposers = []
    for (const def of TOOL_DEFS) {
      const dispose = ctx.tools.register({
        name: def.name,
        description: def.description,
        parameters: def.parameters,
        output: {
          schema: { type: 'object', additionalProperties: true },
          render: (args, value) => def.render(args, value),
        },
        async execute(args) {
          try {
            return jsonSafe(await def.run(args || {}))
          } catch (error) {
            return { ok: false, error: msg(error), text: msg(error) }
          }
        },
      })
      if (typeof dispose === 'function') disposers.push(dispose)
    }
    return () => {
      for (const dispose of disposers) {
        try {
          dispose()
        } catch {
          // 卸载失败不阻塞
        }
      }
    }
  })

  // ── 给人用的 HTTP ───────────────────────────────────────────
  ctx.inject(['webServer'], (scoped) => {
    scoped.effect(() => {
      const disposers = []

      function route(pathname, handler) {
        disposers.push(
          scoped.webServer.register({
            kind: 'exact',
            path: pathname,
            handler: async (req, res) => {
              if (!localOnly(req)) {
                send(res, 403, { ok: false, error: '这条接口只允许本机访问（屏幕之眼能控制鼠标键盘，不能开给局域网）。' })
                return
              }
              try {
                await handler(req, res)
              } catch (error) {
                send(res, 500, { ok: false, error: msg(error) })
              }
            },
          }),
        )
      }

      route('/dsh-screen-eye/info', async (req, res) => {
        const sharp = await getSharp()
        const driver = await driverStatus()
        let screen = null
        let screenError = ''
        try {
          screen = await getScreen()
        } catch (error) {
          screenError = msg(error)
        }
        const runtime = screen ? readState(screen) : { region: null, fps: 8, quality: 60 }
        const perm = readPerm()
        send(res, 200, {
          ok: true,
          driver,
          screen,
          screenError,
          state: { fps: runtime.fps, quality: runtime.quality, region: runtime.region },
          perm,
          encoder: sharp ? 'jpeg' : 'png',
          preview: { on: preview.state.on, fps: preview.state.fps },
          undo: undoCount(),
          paths: { base: BASE_DIR, perm: PERM_FILE, state: STATE_FILE, frames: FRAME_DIR },
          limits: { maxFps: 15, minSide: 40, maxText: 2000 },
        })
      })

      route('/dsh-screen-eye/status', async (req, res) => {
        const driver = await driverStatus()
        let screen = null
        try {
          screen = await getScreen()
        } catch {
          screen = null
        }
        const runtime = screen ? readState(screen) : { region: null, fps: 8, quality: 60 }
        const last = peekUndo()
        send(res, 200, {
          ok: true,
          perm: readPerm(),
          region: runtime.region,
          fps: runtime.fps,
          quality: runtime.quality,
          preview: { on: preview.state.on, busy: preview.state.busy, error: preview.state.error, at: preview.state.at, encoder: preview.state.frame ? preview.state.frame.encoder : '' },
          cursor: await getCursor(),
          undo: {
            count: undoCount(),
            last: last ? { kind: last.kind, label: last.label, note: last.note || '', undoable: typeof last.run === 'function' } : null,
          },
          driver,
          actions: listLog(8),
        })
      })

      route('/dsh-screen-eye/play', async (req, res) => {
        const body = await readJsonBody(req)
        if (body.on === false) {
          preview.stop()
          send(res, 200, { ok: true, on: false })
          return
        }
        if (!readPerm().allow) {
          send(res, 409, { ok: false, error: '「允许操作」关着，预览不开。要看得先打开开关（或让DSH的按钮打开）。' })
          return
        }
        let screen = null
        try {
          screen = await getScreen()
        } catch (error) {
          send(res, 503, { ok: false, error: '读不到屏幕尺寸：' + msg(error) })
          return
        }
        if (body.fps !== undefined) preview.state.fps = Math.max(1, Math.min(15, Math.round(Number(body.fps) || 8)))
        else preview.state.fps = readState(screen).fps
        preview.start()
        send(res, 200, { ok: true, on: true, fps: preview.state.fps })
      })

      route('/dsh-screen-eye/frame', async (req, res) => {
        const perm = readPerm()
        if (!perm.allow) {
          send(res, 409, { ok: false, error: '「允许操作」关着，不看也不动。' })
          return
        }
        preview.state.lastRequest = Date.now()
        let frame = preview.state.frame
        const fresh = frame && Date.now() - preview.state.at < 1500
        if (!fresh) {
          try {
            const runtime = await getScreen().then(readState).catch(() => ({ quality: 60 }))
            frame = await captureFrame(runtime.quality)
            preview.state.frame = frame
            preview.state.at = Date.now()
            preview.state.error = ''
          } catch (error) {
            preview.state.error = msg(error)
            send(res, 502, { ok: false, error: '截图失败：' + msg(error) })
            return
          }
        }
        if (frame && preview.state.on === false) preview.start()
        res.statusCode = 200
        res.setHeader('content-type', frame.mime)
        res.setHeader('cache-control', 'no-store')
        res.setHeader('x-screen-eye-width', String(frame.width))
        res.setHeader('x-screen-eye-height', String(frame.height))
        res.setHeader('x-screen-eye-capture-ms', String(frame.captureMs))
        res.setHeader('x-screen-eye-encode-ms', String(frame.encodeMs))
        res.setHeader('x-screen-eye-encoder', frame.encoder)
        res.end(frame.buf)
      })

      route('/dsh-screen-eye/action', async (req, res) => {
        const body = await readJsonBody(req)
        if (body.dryRun === true) {
          const pre = await precheck(body)
          send(res, pre.ok ? 200 : pre.code || 400, { ok: pre.ok, dryRun: true, error: pre.error || '', region: pre.region || null, probe: pre.probe || null })
          return
        }
        const result = await perform(body)
        send(res, result.ok ? 200 : result.code || 502, result)
      })

      route('/dsh-screen-eye/region', async (req, res) => {
        const body = await readJsonBody(req)
        let screen
        try {
          screen = await getScreen()
        } catch (error) {
          send(res, 503, { ok: false, error: '读不到屏幕尺寸：' + msg(error) })
          return
        }
        if (body.clear === true) {
          const next = writeState({ region: null }, screen)
          pushLog({ kind: 'region', label: '清掉了允许区域（现在只看不动）', ok: true })
          send(res, 200, { ok: true, added: false, region: next.region })
          return
        }
        if (body.full === true) {
          const next = writeState({ region: { x: 0, y: 0, w: screen.width, h: screen.height, full: true } }, screen)
          pushLog({ kind: 'region', label: '允许了整块屏幕（全屏）', ok: true })
          send(res, 200, { ok: true, added: true, full: true, region: next.region })
          return
        }
        const region = { x: Number(body.x), y: Number(body.y), w: Number(body.w), h: Number(body.h) }
        if (![region.x, region.y, region.w, region.h].every((n) => Number.isFinite(n))) {
          send(res, 400, { ok: false, error: '圈区域要给 x / y / w / h（数字）。' })
          return
        }
        if (region.w < 40 || region.h < 40) {
          send(res, 400, { ok: false, error: '区域太小了（最小 40×40）。' })
          return
        }
        const next = writeState({ region }, screen)
        pushLog({ kind: 'region', label: '圈了允许区域 ' + next.region.w + '×' + next.region.h, ok: true })
        send(res, 200, { ok: true, added: false, region: next.region })
      })

      route('/dsh-screen-eye/perm', async (req, res) => {
        const body = await readJsonBody(req)
        const perm = writePerm(body.allow !== false)
        if (!perm.allow) preview.stop()
        pushLog({ kind: 'perm', label: perm.allow ? '打开了动手开关' : '关掉了动手开关（停止一切）', ok: true })
        send(res, 200, { ok: true, perm })
      })

      route('/dsh-screen-eye/undo', async (req, res) => {
        const result = await undoLast()
        send(res, result.ok ? 200 : 409, result)
      })

      route('/dsh-screen-eye/windows', async (req, res) => {
        try {
          const windows = await listWindows()
          send(res, 200, { ok: true, count: windows.length, windows })
        } catch (error) {
          send(res, 502, { ok: false, error: msg(error) })
        }
      })

      return () => {
        for (const dispose of disposers) {
          try {
            dispose()
          } catch {
            // 卸载失败不阻塞
          }
        }
      }
    })
  })

  // ── 卸载时收摊 ─────────────────────────────────────────────
  ctx.effect(() => () => {
    preview.stop()
    disposeDriver()
  })
}
