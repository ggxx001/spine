/**
 * 屏幕之眼 —— 浏览器半（设置 → 屏幕之眼）
 *
 * 界面顺序照「人先看、人再动手」：
 *   顶部一眼看清「能不能动」→ 中间实时预览（点图＝真点）→ 下面是打字/快捷键/滚轮 → 最近动作与撤销。
 *
 * 三条界面底线：
 *   1. 每次失败都写在页面上（红字＋最近动作里也有一条），不许点了没反应。
 *   2. 区域一直画在预览图上，越界的地方点下去会被服务端拒绝并说明原因。
 *   3. 全屏是两步确认，默认没有区域＝只看不动。
 */
window.__ModuleLoader__.load({
  id: '@local/dsh-screen-eye',
  factory(require) {
    const React = require('react')
    const { createElement: h, useCallback, useEffect, useMemo, useRef, useState } = React

    const API = '/dsh-screen-eye'
    const CSS_TAG = 'dsh-screen-eye/css'
    const CSS = `
      .se { display:flex; flex-direction:column; gap:10px; color:var(--dsw-alias-label-primary); font-size:13px; max-width:1020px; }
      .se h2 { margin:0; font-size:16px; font-weight:600; line-height:24px; }
      .se-sub { margin:0; color:var(--dsw-alias-label-tertiary); font-size:12px; line-height:19px; }
      .se-bar { display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:10px 12px; border:1px solid var(--dsw-alias-border-l2); border-radius:10px; background:var(--dsw-alias-bg-layer-1); }
      .se-dot { width:9px; height:9px; border-radius:50%; background:#8792a2; flex:none; }
      .se-dot.on { background:#3fbf74; box-shadow:0 0 6px #3fbf74; }
      .se-state { font-size:12.5px; color:var(--dsw-alias-label-secondary); }
      .se-spacer { flex:1 1 auto; }
      .se-btn { border:1px solid var(--dsw-alias-border-l2); background:transparent; color:var(--dsw-alias-label-primary);
        border-radius:8px; height:30px; padding:0 12px; font-size:12.5px; cursor:pointer; white-space:nowrap; }
      .se-btn:hover:not(:disabled) { border-color:var(--dsw-alias-brand-primary); }
      .se-btn:disabled { opacity:.5; cursor:default; }
      .se-btn.on { border-color:#3fbf74; color:var(--dsw-alias-label-primary); background:rgba(63,191,116,.12); }
      .se-btn.danger { border-color:rgba(214,69,69,.55); color:var(--dsw-alias-state-error-primary); }
      .se-btn.primary { background:var(--dsw-alias-brand-primary); color:var(--dsw-alias-label-primary-foreground,#fff); border-color:transparent; }
      .se-err { color:var(--dsw-alias-state-error-primary); font-size:12.5px; line-height:18px; white-space:pre-wrap;
        border:1px solid rgba(214,69,69,.4); background:rgba(214,69,69,.08); border-radius:8px; padding:8px 10px; }
      .se-ok { color:var(--dsw-alias-label-secondary); font-size:12px; }
      .se-stage { position:relative; border:1px solid var(--dsw-alias-border-l2); border-radius:10px; overflow:hidden; background:#111; }
      .se-stage img { display:block; width:100%; height:auto; cursor:crosshair; user-select:none; }
      .se-stage.region img { cursor:cell; }
      .se-mask { position:absolute; inset:0; background:rgba(0,0,0,.45); pointer-events:none; }
      .se-region { position:absolute; border:2px dashed #3fbf74; border-radius:4px; box-shadow:0 0 0 9999px rgba(0,0,0,.35) inset; pointer-events:none; }
      .se-region-label { position:absolute; top:-22px; left:0; font-size:11px; color:#dff5e6; background:rgba(63,191,116,.85); padding:1px 6px; border-radius:4px; white-space:nowrap; }
      .se-empty { padding:26px 16px; text-align:center; color:var(--dsw-alias-label-tertiary); font-size:12.5px; line-height:1.9; background:var(--dsw-alias-bg-layer-1); }
      .se-tools { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
      .se-group { display:flex; flex-wrap:wrap; gap:6px; align-items:center; padding:8px 10px; border:1px solid var(--dsw-alias-border-l2); border-radius:10px; background:var(--dsw-alias-bg-layer-1); }
      .se-group-label { font-size:11.5px; color:var(--dsw-alias-label-tertiary); margin-right:2px; }
      .se-input { background:transparent; border:1px solid var(--dsw-alias-border-l2); border-radius:8px; height:30px;
        padding:0 9px; color:var(--dsw-alias-label-primary); font-size:12.5px; outline:none; min-width:220px; }
      .se-input:focus { border-color:var(--dsw-alias-brand-primary); }
      .se-select { background:transparent; border:1px solid var(--dsw-alias-border-l2); border-radius:8px; height:30px;
        padding:0 6px; color:var(--dsw-alias-label-primary); font-size:12.5px; }
      .se-list { display:flex; flex-direction:column; gap:6px; }
      .se-item { display:flex; gap:8px; align-items:flex-start; padding:7px 9px; border:1px solid var(--dsw-alias-border-l1);
        border-radius:8px; background:var(--dsw-alias-bg-layer-1); font-size:12px; line-height:18px; }
      .se-item .se-t { color:var(--dsw-alias-label-tertiary); font-variant-numeric:tabular-nums; white-space:nowrap; }
      .se-item .se-x { flex:1; word-break:break-word; }
      .se-item.bad .se-x { color:var(--dsw-alias-state-error-primary); }
      .se-hint { font-size:11.5px; color:var(--dsw-alias-label-tertiary); line-height:17px; }
      .se-row { display:flex; gap:10px; flex-wrap:wrap; }
      .se-col { flex:1 1 320px; min-width:300px; display:flex; flex-direction:column; gap:8px; }
      .se-h3 { font-size:12.5px; font-weight:600; margin:4px 0 0; }
      .se-code { font-family:ui-monospace,Consolas,monospace; font-size:11.5px; color:var(--dsw-alias-label-secondary); word-break:break-all; }
      .se-win { display:flex; justify-content:space-between; gap:10px; padding:5px 8px; border-bottom:.5px solid var(--dsw-alias-border-l2); font-size:12px; }
      .se-win:last-child { border-bottom:none; }
    `

    function useStyle() {
      useEffect(() => {
        if (typeof document === 'undefined') return
        if (document.getElementById(CSS_TAG)) return
        const el = document.createElement('style')
        el.id = CSS_TAG
        el.textContent = CSS
        document.head.appendChild(el)
      }, [])
    }

    async function post(path, body) {
      const res = await fetch(API + path, {
        method: 'POST',
        headers: { 'content-type': 'application/json', accept: 'application/json' },
        body: JSON.stringify(body || {}),
      })
      const data = await res.json().catch(() => ({}))
      return { status: res.status, data }
    }

    async function get(path) {
      const res = await fetch(API + path, { headers: { accept: 'application/json' } })
      const data = await res.json().catch(() => ({}))
      return { status: res.status, data }
    }

    const hhmmss = (iso) => {
      const d = iso ? new Date(iso) : new Date()
      return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') + ':' + String(d.getSeconds()).padStart(2, '0')
    }

    const KEY_BUTTONS = [
      { label: 'Enter', key: 'return' },
      { label: 'Tab', key: 'tab' },
      { label: 'Esc', key: 'escape' },
      { label: '退格', key: 'backspace' },
      { label: '↑', key: 'up' },
      { label: '↓', key: 'down' },
      { label: '←', key: 'left' },
      { label: '→', key: 'right' },
      { label: 'Ctrl+Z', key: 'z', modifiers: ['ctrl'] },
      { label: 'Ctrl+S', key: 's', modifiers: ['ctrl'] },
      { label: 'Ctrl+A', key: 'a', modifiers: ['ctrl'] },
      { label: 'F5', key: 'f5' },
    ]

    function Page() {
      useStyle()
      const [info, setInfo] = useState(null)
      const [status, setStatus] = useState(null)
      const [bootError, setBootError] = useState('')
      const [error, setError] = useState('')
      const [notice, setNotice] = useState('')
      const [mode, setMode] = useState('click')
      const [playing, setPlaying] = useState(false)
      const [tick, setTick] = useState(0)
      const [text, setText] = useState('')
      const [busy, setBusy] = useState('')
      const [windows, setWindows] = useState(null)
      const [confirmFull, setConfirmFull] = useState(false)
      const [drag, setDrag] = useState(null)
      const imgRef = useRef(null)
      const stageRef = useRef(null)
      const dragRef = useRef(null)

      const loadInfo = useCallback(async () => {
        try {
          const { data } = await get('/info')
          if (!data || !data.ok) throw new Error((data && data.error) || '接口没返回数据')
          setInfo(data)
          setBootError('')
          return data
        } catch (e) {
          setBootError(String((e && e.message) || e))
          return null
        }
      }, [])

      const loadStatus = useCallback(async () => {
        try {
          const { data } = await get('/status')
          if (data && data.ok) setStatus(data)
        } catch {
          // 状态轮询失败不弹红条，避免刷屏
        }
      }, [])

      useEffect(() => { loadInfo() }, [loadInfo])
      useEffect(() => {
        loadStatus()
        const id = setInterval(loadStatus, 2500)
        return () => clearInterval(id)
      }, [loadStatus])

      const allow = !!(status ? status.perm && status.perm.allow : info && info.perm && info.perm.allow)
      const region = (status && status.region) || (info && info.state && info.state.region) || null
      const screen = (info && info.screen) || null
      const fps = (status && status.fps) || (info && info.state && info.state.fps) || 8
      const quality = (status && status.quality) || (info && info.state && info.state.quality) || 60
      const frameW = screen ? screen.width : 0
      const frameH = screen ? screen.height : 0

      // 帧刷新：只在「开着」时按帧率换 src；关着就停在最后一帧。
      useEffect(() => {
        if (!playing || !allow) return
        const gap = Math.max(80, Math.round(1000 / Math.max(1, fps)))
        const id = setInterval(() => setTick((n) => n + 1), gap)
        return () => clearInterval(id)
      }, [playing, allow, fps])

      useEffect(() => { if (!allow) setPlaying(false) }, [allow])

      const frameSrc = API + '/frame?t=' + tick

      const say = (msg, ok) => {
        if (ok) { setNotice(msg || ''); setError('') } else { setError(msg || '出了个没写名的错'); setNotice('') }
        setTimeout(() => { if (ok) setNotice('') }, 4000)
      }

      const refreshStatus = () => { loadStatus(); setTimeout(loadInfo, 1200) }

      /* ── 开关 ─────────────────────────────────────────── */
      const togglePerm = async () => {
        setBusy('perm')
        try {
          const { data } = await post('/perm', { allow: !allow })
          if (!data.ok) throw new Error(data.error || '切换失败')
          say(data.perm.allow ? '✓ 打开了动手开关' : '✓ 已停止：现在只看不动', true)
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const stopAll = async () => {
        setBusy('stop')
        try {
          const { data } = await post('/perm', { allow: false })
          if (!data.ok) throw new Error(data.error || '停止失败')
          setPlaying(false)
          say('✓ 已停止一切：手眼都停了（DSH那个按钮也会同步变成「已停」）', true)
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      /* ── 预览播放 ─────────────────────────────────────── */
      const startPlay = async () => {
        setBusy('play')
        try {
          const { data } = await post('/play', { on: true, fps })
          if (!data.ok) throw new Error(data.error || '预览起不来')
          setPlaying(true)
          setTick((n) => n + 1)
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const stopPlay = async () => {
        setPlaying(false)
        await post('/play', { on: false })
      }

      /* ── 动作 ─────────────────────────────────────────── */
      const doAction = async (payload, okText) => {
        setBusy(payload.kind || 'action')
        try {
          const { data } = await post('/action', payload)
          if (!data.ok) throw new Error(data.error || data.text || ('服务端说 HTTP ' + (data.code || '')))
          say('✓ ' + (okText || data.text), true)
          loadStatus()
          setTimeout(loadInfo, 800)
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const onStageClick = async (event) => {
        if (mode === 'region' || !imgRef.current) return
        const rect = imgRef.current.getBoundingClientRect()
        const w = imgRef.current.naturalWidth || frameW
        const h = imgRef.current.naturalHeight || frameH
        if (!w || !h) { say('还没拿到第一帧，等一下再点。'); return }
        const x = Math.round(((event.clientX - rect.left) / rect.width) * w)
        const y = Math.round(((event.clientY - rect.top) / rect.height) * h)
        await doAction({ kind: 'click', x, y }, '点了 (' + x + ', ' + y + ')')
      }

      /* ── 圈区域 ───────────────────────────────────────── */
      const pointerToImage = (event) => {
        const img = imgRef.current
        if (!img) return null
        const rect = img.getBoundingClientRect()
        const w = img.naturalWidth || frameW
        const h = img.naturalHeight || frameH
        if (!w || !h || !rect.width || !rect.height) return null
        return {
          x: Math.max(0, Math.min(w, ((event.clientX - rect.left) / rect.width) * w)),
          y: Math.max(0, Math.min(h, ((event.clientY - rect.top) / rect.height) * h)),
        }
      }

      const onDown = (event) => {
        if (mode !== 'region') return
        const point = pointerToImage(event)
        if (!point) return
        dragRef.current = point
        setDrag({ x1: point.x, y1: point.y, x2: point.x, y2: point.y })
        event.preventDefault()
      }

      const onMove = (event) => {
        if (!dragRef.current) return
        const point = pointerToImage(event)
        if (!point) return
        const start = dragRef.current
        setDrag({ x1: start.x, y1: start.y, x2: point.x, y2: point.y })
      }

      const onUp = async () => {
        const start = dragRef.current
        if (!start) return
        dragRef.current = null
        const box = drag
        setDrag(null)
        if (!box) return
        const x = Math.round(Math.min(box.x1, box.x2))
        const y = Math.round(Math.min(box.y1, box.y2))
        const w = Math.round(Math.abs(box.x2 - box.x1))
        const hh = Math.round(Math.abs(box.y2 - box.y1))
        if (w < 40 || hh < 40) { say('框太小了（至少 40×40 像素），再拖大一点。'); return }
        setBusy('region')
        try {
          const { data } = await post('/region', { x, y, w, h })
          if (!data.ok) throw new Error(data.error || '保存区域失败')
          say('✓ 允许区域已设为 ' + w + '×' + hh + '（只有框里能点、能打字）', true)
          setMode('click')
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const saveFullScreen = async () => {
        if (!confirmFull) { setConfirmFull(true); setTimeout(() => setConfirmFull(false), 5000); return }
        setConfirmFull(false)
        setBusy('region')
        try {
          const { data } = await post('/region', { full: true })
          if (!data.ok) throw new Error(data.error || '设置失败')
          say('✓ 允许了整块屏幕。手能碰到全屏，慎用；用完点「清掉区域」收回。', true)
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const clearRegion = async () => {
        setBusy('region')
        try {
          const { data } = await post('/region', { clear: true })
          if (!data.ok) throw new Error(data.error || '清除失败')
          say('✓ 已清掉区域：现在只看不动', true)
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const runUndo = async () => {
        setBusy('undo')
        try {
          const { data } = await post('/undo', {})
          if (!data.ok) throw new Error(data.error || '撤销没成功')
          say('✓ ' + (data.text || '已撤销'), true)
          refreshStatus()
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const sendText = async () => {
        if (!text.trim()) { say('先写点要打的字。'); return }
        await doAction({ kind: 'type', text }, '打进去了')
        setText('')
      }

      const loadWindows = async () => {
        setBusy('windows')
        try {
          const { data } = await get('/windows')
          if (!data.ok) throw new Error(data.error || '列窗口失败')
          setWindows(data.windows || [])
          say('✓ 读到 ' + (data.count || 0) + ' 个窗口', true)
        } catch (e) { say(String((e && e.message) || e)) } finally { setBusy('') }
      }

      const changeFps = async (value) => {
        const next = Number(value) || 8
        try {
          const { data } = await post('/state', { fps: next })
          if (!data.ok) throw new Error(data.error || '保存失败')
          setPlaying((was) => was)
          loadInfo()
        } catch (e) { say(String((e && e.message) || e)) }
      }

      const changeQuality = async (value) => {
        const next = Number(value) || 60
        try {
          const { data } = await post('/state', { quality: next })
          if (!data.ok) throw new Error(data.error || '保存失败')
          loadInfo()
        } catch (e) { say(String((e && e.message) || e)) }
      }

      /* ── 区域框位置（用百分比，跟着图缩放）───────────── */
      const regionBox = useMemo(() => {
        const box = drag || region
        if (!box || !frameW || !frameH) return null
        if (drag) {
          const x = Math.min(drag.x1, drag.x2)
          const y = Math.min(drag.y1, drag.y2)
          return {
            left: (x / frameW) * 100,
            top: (y / frameH) * 100,
            width: (Math.abs(drag.x2 - drag.x1) / frameW) * 100,
            height: (Math.abs(drag.y2 - drag.y1) / frameH) * 100,
            label: '正在圈…',
          }
        }
        return {
          left: (region.x / frameW) * 100,
          top: (region.y / frameH) * 100,
          width: (region.w / frameW) * 100,
          height: (region.h / frameH) * 100,
          label: (region.full ? '全屏（手能碰整块屏幕）' : '允许区域') + ' ' + region.w + '×' + region.h,
        }
      }, [drag, region, frameW, frameH])

      const actions = (status && status.actions) || []
      const lastUndo = status && status.undo && status.undo.last
      const previewError = status && status.preview && status.preview.error

      const headerState = !allow
        ? { dot: '', text: '手眼已停：只看不动' }
        : region
          ? { dot: 'on', text: '手眼待命：能点、能打字，范围 ' + region.w + '×' + region.h }
          : { dot: '', text: '还没圈区域：只看不动（圈一块才能动手）' }

      return h('div', { className: 'se' },
        h('div', null,
          h('h2', null, '屏幕之眼'),
          h('p', { className: 'se-sub' }, '实时看屏 + 鼠标键盘控制台。预览图点一下就是真的点一下；AI 通过 screen_eye_* 工具用同一套权限。'),
        ),

        bootError ? h('div', { className: 'se-err' }, '读不到插件接口：' + bootError + '\n（插件装了但宿主路由没起来，重启一下 DSH 再试。）') : null,

        h('div', { className: 'se-bar' },
          h('span', { className: 'se-dot ' + headerState.dot }),
          h('span', { className: 'se-state' }, headerState.text),
          h('span', { className: 'se-spacer' }),
          h('button', { className: 'se-btn ' + (allow ? 'on' : ''), onClick: togglePerm, disabled: busy === 'perm', title: '和DSH输入框上那个按钮是同一个开关' },
            busy === 'perm' ? '切换中…' : allow ? '允许操作：开' : '允许操作：关（点我开）'),
          h('button', { className: 'se-btn danger', onClick: stopAll, disabled: busy === 'stop' }, '■ 停止一切'),
        ),

        error ? h('div', { className: 'se-err' }, '✗ ' + error) : null,
        notice ? h('div', { className: 'se-ok' }, notice) : null,
        previewError ? h('div', { className: 'se-err' }, '✗ 预览出过错：' + previewError) : null,

        h('div', { className: 'se-tools' },
          h('button', { className: 'se-btn ' + (playing ? 'on' : ''), onClick: playing ? stopPlay : startPlay, disabled: !allow || busy === 'play' },
            playing ? '⏸ 暂停预览' : '▶ 实时预览'),
          h('span', { className: 'se-hint' }, playing ? '正在按 ' + fps + ' 帧/秒 取画面' : '点一下开始看（不开就不耗 CPU）'),
          h('span', { className: 'se-spacer' }),
          h('span', { className: 'se-group-label' }, '帧率'),
          h('select', { className: 'se-select', value: String(fps), onChange: (e) => changeFps(e.target.value) },
            [4, 8, 12].map((n) => h('option', { key: n, value: String(n) }, n + ' fps'))),
          h('span', { className: 'se-group-label' }, '画质'),
          h('select', { className: 'se-select', value: String(quality), onChange: (e) => changeQuality(e.target.value) },
            [[50, '省流'], [65, '标准'], [80, '清晰']].map(([n, label]) => h('option', { key: n, value: String(n) }, label))),
        ),

        h('div', { className: 'se-stage ' + (mode === 'region' ? 'region' : ''), ref: stageRef },
          allow
            ? h('img', {
                ref: imgRef,
                src: frameSrc,
                alt: '屏幕预览',
                draggable: false,
                onClick: onStageClick,
                onMouseDown: onDown,
                onMouseMove: onMove,
                onMouseUp: onUp,
                onMouseLeave: () => { if (dragRef.current) onUp() },
              })
            : h('div', { className: 'se-empty' },
                '「允许操作」关着，预览不取画面。',
                h('br'),
                '要看就点上面那个「允许操作：关（点我开）」。'),
          regionBox
            ? h('div', { className: 'se-region', style: { left: regionBox.left + '%', top: regionBox.top + '%', width: regionBox.width + '%', height: regionBox.height + '%' } },
                h('span', { className: 'se-region-label' }, regionBox.label))
            : null,
        ),

        h('div', { className: 'se-tools' },
          h('button', { className: 'se-btn ' + (mode === 'click' ? 'on' : ''), onClick: () => setMode('click') }, '点击模式'),
          h('button', { className: 'se-btn ' + (mode === 'region' ? 'on' : ''), onClick: () => setMode('region'), disabled: !allow }, '圈区域'),
          h('button', { className: 'se-btn', onClick: saveFullScreen, disabled: !allow || busy === 'region' },
            confirmFull ? '再点一次＝允许全屏' : '允许全屏'),
          h('button', { className: 'se-btn', onClick: clearRegion, disabled: busy === 'region' || !region }, '清掉区域'),
          h('span', { className: 'se-spacer' }),
          h('span', { className: 'se-hint' }, mode === 'region' ? '在图上按住拖一个框，松手即保存' : '在图上点一下＝真的点一下（越界会被拒绝）'),
        ),

        h('div', { className: 'se-row' },
          h('div', { className: 'se-col' },
            h('div', { className: 'se-h3' }, '打字 / 快捷键 / 滚轮'),
            h('div', { className: 'se-group' },
              h('input', {
                className: 'se-input',
                placeholder: '要打的字（先点一下目标输入框，再发）',
                value: text,
                onChange: (e) => setText(e.target.value),
                onKeyDown: (e) => { if (e.key === 'Enter') sendText() },
              }),
              h('button', { className: 'se-btn primary', onClick: sendText, disabled: busy === 'type' || !allow }, '打进前台'),
            ),
            h('div', { className: 'se-group' },
              h('span', { className: 'se-group-label' }, '按键'),
              KEY_BUTTONS.map((item) => h('button', {
                key: item.label,
                className: 'se-btn',
                disabled: !allow || busy === 'key',
                onClick: () => doAction({ kind: 'key', key: item.key, modifiers: item.modifiers }, '按了 ' + item.label),
              }, item.label)),
            ),
            h('div', { className: 'se-group' },
              h('span', { className: 'se-group-label' }, '滚轮'),
              h('button', { className: 'se-btn', disabled: !allow || busy === 'scroll', onClick: () => doAction({ kind: 'scroll', direction: 'up', amount: 5 }, '向上滚 5 格') }, '↑ 向上 5 格'),
              h('button', { className: 'se-btn', disabled: !allow || busy === 'scroll', onClick: () => doAction({ kind: 'scroll', direction: 'down', amount: 5 }, '向下滚 5 格') }, '↓ 向下 5 格'),
              h('button', { className: 'se-btn', disabled: !allow || busy === 'scroll', onClick: () => doAction({ kind: 'scroll', direction: 'left', amount: 5 }, '向左滚') }, '← 左'),
              h('button', { className: 'se-btn', disabled: !allow || busy === 'scroll', onClick: () => doAction({ kind: 'scroll', direction: 'right', amount: 5 }, '向右滚') }, '→ 右'),
            ),
            h('div', { className: 'se-group' },
              h('button', { className: 'se-btn', onClick: runUndo, disabled: busy === 'undo' }, '↩ 撤销上一步'),
              h('span', { className: 'se-hint' },
                lastUndo
                  ? '上一步：' + lastUndo.label + (lastUndo.undoable ? '（能撤）' : '（撤不回来，只能人工处理）')
                  : '还没有动作'),
            ),

            h('details', null,
              h('summary', { className: 'se-hint', style: { cursor: 'pointer' } }, '高级：坐标、耗时、文件位置'),
              h('div', { className: 'se-hint', style: { marginTop: '6px', lineHeight: '1.9' } },
                '屏幕 ' + (screen ? screen.width + '×' + screen.height + '，缩放 ' + screen.scale : '未取到') + '；编码器 ' + ((info && info.encoder) || '?') + '；',
                '预览帧 ' + ((status && status.preview && status.preview.encoder) || '—') + '；',
                '光标 ' + (status && status.cursor ? '(' + status.cursor.x + ', ' + status.cursor.y + ')' : '读不到') + '；',
                '可撤销 ' + ((status && status.undo && status.undo.count) || 0) + ' 步',
                h('br'),
                h('span', { className: 'se-code' }, (info && info.paths && info.paths.perm) || ''),
                h('br'),
                h('span', { className: 'se-code' }, (info && info.paths && info.paths.state) || ''),
              ),
            ),
          ),

          h('div', { className: 'se-col' },
            h('div', { className: 'se-h3' }, '窗口'),
            h('div', null,
              h('button', { className: 'se-btn', onClick: loadWindows, disabled: busy === 'windows' }, busy === 'windows' ? '读取中…' : '刷新窗口列表'),
            ),
            windows
              ? h('div', { className: 'se-list' },
                  windows.length === 0 ? h('div', { className: 'se-hint' }, '没读到窗口。') : null,
                  windows.map((w) => h('div', { className: 'se-win', key: String(w.windowId || w.pid) },
                    h('span', null, w.title || '(无标题)'),
                    h('span', { className: 'se-hint' }, 'pid ' + w.pid + ' ｜ ' + w.bounds.w + '×' + w.bounds.h),
                  )),
                )
              : h('div', { className: 'se-hint' }, '点「刷新窗口列表」看看眼前都有什么程序。'),

            h('div', { className: 'se-h3' }, '最近动作'),
            h('div', { className: 'se-list' },
              actions.length === 0 ? h('div', { className: 'se-hint' }, '还没有动作。点一下预览图，这里就会出现一条。') : null,
              actions.map((item, index) => h('div', { className: 'se-item ' + (item.ok ? '' : 'bad'), key: String(index) },
                h('span', { className: 'se-t' }, hhmmss(item.at)),
                h('span', { className: 'se-x' }, (item.ok ? '✓ ' : '✗ ') + (item.label || item.error || '')),
              )),
            ),
          ),
        ),
      )
    }

    function apply(ctx) {
      const options = { id: 'dsh-screen-eye', order: 8, label: () => '屏幕之眼' }
      ctx.effect(() => ctx.slots.inject('settings.section', () =>
        ctx.slots.register({ ...options, name: 'settings.section' }, Page), 'screen-eye: settings'))
      ctx.effect(() => ctx.slots.inject('plugins.tab', () =>
        ctx.slots.register({ ...options, order: 60, name: 'plugins.tab' }, Page), 'screen-eye: plugins tab'))
    }

    return {
      inject: ['slots'],
      apply,
    }
  },
})
