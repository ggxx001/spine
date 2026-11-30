// dsh-spine-console 0.3.1 — 神经工程图纸（2026-11-27：四视图 + 诊断五页 + 节段成功率 + 作用条 + 窄栏 DAT）
// 脊髓 = 反射弧：感受 → 抑制闸 → 运动 → 本体回读 → 突触归档。
// 数据仍走 /dsh-spine（Host 同源代理到 8813）；安全闸、ARM、Shift 守卫与旧版一致。
window.__ModuleLoader__.load({
  id: 'dsh-spine-console',
  factory(require) {
    const React = require('react');
    const h = React.createElement;
    const useState = React.useState;
    const useEffect = React.useEffect;
    const useRef = React.useRef;

    const API = '/dsh-spine';
    const VER = '0.3.1';

    const TABS = [
      { id: 'live', label: '感受野', sub: 'SENSORY', glyph: 'eye' },
      { id: 'flow', label: '反射弧', sub: 'REFLEX ARC', glyph: 'arc' },
      { id: 'timeline', label: '锋电位', sub: 'SPIKES', glyph: 'spike' },
      { id: 'elements', label: '突触库', sub: 'SYNAPSES', glyph: 'synapse' },
      { id: 'arcs', label: '习得反射', sub: 'LEARNED', glyph: 'reflex' },
      { id: 'stats', label: '放电率', sub: 'FIRING', glyph: 'bars' },
      { id: 'health', label: '稳态', sub: 'HOMEOSTASIS', glyph: 'pulse' },
      { id: 'research', label: '研究进展', sub: 'RESEARCH', glyph: 'bars' },
      { id: 'plans', label: '序列计划', sub: 'PLANS', glyph: 'bars' },
      { id: 'logs', label: '日志', sub: 'LOGS', glyph: 'bars' },
      { id: 'fails', label: '失败归因', sub: 'FAILURES', glyph: 'bars' },
      { id: 'models', label: '模型', sub: 'MODELS', glyph: 'bars' },
      { id: 'hits', label: '点击热区', sub: 'HIT MAP', glyph: 'bars' },
    ];

    const STAGE_NODE = {
      '定位': 'eye', '观察': 'eye', '查找': 'eye', '图标': 'eye', '元素树': 'eye',
      '急停闸': 'gate', '规则闸': 'gate', '前台闸': 'gate', '点前校验': 'gate', '落点校验': 'gate',
      '点击': 'hand', '输入': 'hand', '发键': 'hand', '置前': 'hand',
      '回读': 'judge', '回读判据': 'judge', '回读焦点': 'judge', '目标状态': 'judge', '像素区': 'judge',
      '归档': 'memory', '固化弧': 'memory',
    };

    const NODES = [
      { id: 'eye', label: '感受', sub: '传入 · 截屏/定位', y: 62, x: 202 },
      { id: 'gate', label: '抑制闸', sub: '让位 · 落点 · 规则', y: 150, x: 222 },
      { id: 'hand', label: '运动', sub: '点击 / 输入 / 发键', y: 238, x: 200 },
      { id: 'judge', label: '本体回读', sub: '控件 · 焦点 · 像素', y: 326, x: 222 },
      { id: 'memory', label: '突触归档', sub: '元素库 · 习得反射', y: 414, x: 206 },
    ];

    // 作战台：9 个椎体，5 个靶点对应五个阶段
    const OR_VERT = [
      { id: 'C3', y: 30 },
      { id: 'C5', y: 62, stage: 'eye', label: '感受' },
      { id: 'C7', y: 94 },
      { id: 'T1', y: 126, stage: 'gate', label: '抑制闸' },
      { id: 'T5', y: 158, stage: 'hand', label: '运动' },
      { id: 'T9', y: 190, stage: 'judge', label: '本体回读' },
      { id: 'L2', y: 222, stage: 'memory', label: '突触归档' },
      { id: 'L4', y: 254 },
      { id: 'S1', y: 286 },
    ];

    const PLAN_TPL = [
      '[',
      '  { "verb": "see", "args": { "kind": "input_box", "window": "@fg" } },',
      '  { "verb": "wait", "args": { "seconds": 0.5 } },',
      '  { "verb": "click", "args": { "x": 100, "y": 200 } }',
      ']',
    ].join('\n');

    const CSS = `
.ns-root{--bg:#05060f;--bg2:#080d1a;--panel:rgba(8,14,28,.86);--line:#1a2a47;--hair:#2b4670;
  --ink:#dbe8ff;--dim:#7c91b4;--cy:#5ff2ff;--gn:#5cffc0;--mg:#ff5fa2;--vi:#9b8cff;--am:#ffc857;--rd:#ff5c6c;
  position:relative;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden;
  color:var(--ink);background:
    radial-gradient(900px 520px at 10% -10%,rgba(95,242,255,.09),transparent 62%),
    radial-gradient(760px 460px at 112% 8%,rgba(155,140,255,.09),transparent 60%),
    linear-gradient(180deg,#05060f,#04050b);
  font-family:"Segoe UI",system-ui,-apple-system,"Microsoft YaHei",sans-serif;font-size:12px}
.ns-root *{box-sizing:border-box}
.ns-mono{font-family:"Cascadia Mono",Consolas,"Courier New",monospace;font-variant-numeric:tabular-nums}
.ns-dim{color:var(--dim)}
.ns-cy{color:var(--cy)}.ns-gn{color:var(--gn)}.ns-am{color:var(--am)}.ns-rd{color:var(--rd)}
.ns-mesh{position:absolute;inset:0;pointer-events:none;z-index:0;overflow:hidden}
.ns-mesh-svg{width:100%;height:100%;display:block;opacity:.55}
.ns-head{position:relative;z-index:1;display:flex;align-items:center;gap:8px;padding:9px 10px 4px;flex:none}
.ns-brand{display:flex;align-items:center;gap:8px;min-width:0;margin-right:auto}
.ns-logo{width:30px;height:30px;flex:none;filter:drop-shadow(0 0 6px rgba(95,242,255,.35))}
.ns-brand-t b{display:block;font-size:15px;letter-spacing:.14em;line-height:1.1;font-weight:650}
.ns-brand-t span{display:block;font-size:8.5px;letter-spacing:.22em;color:var(--dim);margin-top:2px;font-family:Consolas,monospace}
.ns-acts{display:flex;gap:4px;align-items:center;flex-wrap:nowrap}
.ns-btn{appearance:none;cursor:pointer;font:inherit;font-size:10.5px;line-height:1;padding:5px 8px;border-radius:7px;
  border:1px solid var(--hair);background:rgba(10,20,38,.8);color:var(--ink);white-space:nowrap;transition:all .12s}
.ns-btn:hover{border-color:var(--cy);box-shadow:0 0 0 1px rgba(95,242,255,.15),0 0 14px rgba(95,242,255,.12)}
.ns-btn.pri{border-color:rgba(95,242,255,.55);color:var(--cy)}
.ns-btn.on{background:linear-gradient(180deg,rgba(95,242,255,.3),rgba(95,242,255,.08));border-color:var(--cy);color:#f2feff;box-shadow:0 0 16px rgba(95,242,255,.22)}
.ns-btn.danger{border-color:rgba(255,92,108,.5);color:#ffb9c1}
.ns-btn.danger.on{background:linear-gradient(180deg,rgba(255,92,108,.4),rgba(255,92,108,.12));border-color:var(--rd);color:#fff;box-shadow:0 0 16px rgba(255,92,108,.28)}
.ns-btn:disabled{opacity:.35;cursor:not-allowed;box-shadow:none}
.ns-btn.sm{font-size:9.5px;padding:3px 6px;border-radius:5px}
.ns-vitals{position:relative;z-index:1;display:flex;gap:5px;align-items:center;padding:0 10px 6px;flex-wrap:wrap;flex:none}
.ns-chip{display:inline-flex;align-items:center;gap:5px;padding:2px 7px;border:1px solid var(--line);border-radius:999px;
  font-size:9.5px;color:var(--dim);background:rgba(6,12,24,.72);white-space:nowrap}
.ns-chip b{color:var(--ink);font-family:Consolas,monospace;font-weight:600}
.ns-chip .dot{width:5px;height:5px;border-radius:50%;background:var(--hair)}
.ns-chip.ok{border-color:rgba(92,255,192,.35);color:#a8f5d6}.ns-chip.ok .dot{background:var(--gn);box-shadow:0 0 6px var(--gn)}
.ns-chip.bad{border-color:rgba(255,92,108,.45);color:#ffc2c8}.ns-chip.bad .dot{background:var(--rd);box-shadow:0 0 6px var(--rd)}
.ns-chip.warn{border-color:rgba(255,200,87,.4);color:#ffe0a3}.ns-chip.warn .dot{background:var(--am)}
.ns-bus{position:relative;z-index:1;display:flex;align-items:center;gap:6px;padding:0 10px 7px;flex:none}
.ns-bus-cap{font-size:8px;letter-spacing:.18em;color:var(--dim);white-space:nowrap;font-family:Consolas,monospace}
.ns-bus-cap.r{margin-left:auto}
.ns-bus-svg{flex:1;height:28px;display:block;overflow:visible}
.ns-body{position:relative;z-index:1;flex:1;min-height:0;display:flex;flex-direction:column;border-top:1px solid rgba(26,42,71,.7)}
.ns-nav.h{display:flex;gap:2px;padding:4px 6px;overflow-x:auto;flex:none;border-bottom:1px solid var(--line);background:rgba(4,8,18,.6)}
.ns-nav.v{border-right:1px solid var(--line);padding:8px 6px;overflow:auto;background:rgba(4,8,18,.55)}
.ns-tab{appearance:none;border:1px solid transparent;background:transparent;color:var(--dim);cursor:pointer;font:inherit;
  font-size:10px;padding:5px 7px;border-radius:8px;white-space:nowrap;display:flex;align-items:center;gap:5px;transition:all .12s}
.ns-nav.v .ns-tab{display:flex;width:100%;margin-bottom:3px;padding:7px 8px;text-align:left}
.ns-nav.h .ns-tab{flex:0 0 auto;flex-direction:column;gap:2px;padding:4px 6px;min-width:46px}
.ns-tab svg{flex:none;opacity:.8}
.ns-tab b{font-weight:600;font-size:10.5px;color:var(--ink)}
.ns-tab span{font-size:8px;letter-spacing:.12em;color:var(--dim);display:none}
.ns-nav.v .ns-tab span{display:block}
.ns-tab:hover{background:rgba(95,242,255,.06);border-color:rgba(43,70,112,.7)}
.ns-tab.on{border-color:rgba(95,242,255,.5);background:linear-gradient(90deg,rgba(95,242,255,.16),rgba(155,140,255,.05));color:var(--cy);box-shadow:inset 2px 0 0 var(--cy)}
.ns-nav.h .ns-tab.on{box-shadow:inset 0 -2px 0 var(--cy)}
.ns-tab.on b{color:var(--cy)}
.ns-view{position:relative;flex:1;min-width:0;overflow:auto;padding:8px 10px 16px}
.ns-aside{display:none;border-left:1px solid var(--line);overflow:auto;padding:8px;background:rgba(3,6,14,.62)}
.ns-root.wide .ns-aside{display:block}
.ns-foot{position:relative;z-index:1;flex:none;display:flex;gap:8px;align-items:center;padding:4px 10px;border-top:1px solid var(--line);
  font-size:8.5px;color:var(--dim);background:rgba(3,6,14,.9);flex-wrap:wrap;letter-spacing:.04em}
.ns-panel{position:relative;border:1px solid var(--line);border-radius:10px;background:
  linear-gradient(180deg,rgba(11,20,40,.9),rgba(6,11,24,.84));margin-bottom:9px;box-shadow:0 10px 30px rgba(0,0,0,.28)}
.ns-panel:before{content:"";position:absolute;left:12px;right:12px;top:-1px;height:1px;background:linear-gradient(90deg,transparent,rgba(95,242,255,.5),transparent)}
.ns-panel-hd{display:flex;align-items:baseline;gap:6px;padding:7px 10px 6px;border-bottom:1px solid rgba(26,42,71,.7);flex-wrap:wrap}
.ns-panel-t{font-size:11px;font-weight:600;letter-spacing:.1em}
.ns-panel-s{font-size:7.5px;letter-spacing:.2em;color:var(--dim);font-family:Consolas,monospace}
.ns-panel-hd .r{margin-left:auto;display:flex;gap:4px;align-items:center;flex-wrap:wrap}
.ns-panel-bd{padding:9px 10px}
.ns-row{display:flex;gap:5px;align-items:center;flex-wrap:wrap;margin-bottom:6px}
.ns-row:last-child{margin-bottom:0}
.ns-field{display:flex;flex-direction:column;gap:2px;min-width:0}
.ns-field>span{font-size:8.5px;color:var(--dim);letter-spacing:.08em}
.ns-input,.ns-select,.ns-textarea{appearance:none;background:rgba(2,5,12,.9);border:1px solid var(--line);color:var(--ink);
  font:inherit;font-size:10.5px;padding:4px 7px;border-radius:5px;min-width:0;outline:none}
.ns-input:focus,.ns-select:focus,.ns-textarea:focus{border-color:var(--cy);box-shadow:0 0 0 2px rgba(95,242,255,.1)}
.ns-textarea{width:100%;min-height:118px;font-family:Consolas,monospace;font-size:10px;line-height:1.45;resize:vertical}
.ns-stage{position:relative;border:1px solid var(--hair);border-radius:6px;background:#000;overflow:hidden;cursor:crosshair;margin:2px 0 6px;line-height:0}
.ns-stage img{width:100%;display:block;user-select:none;-webkit-user-drag:none}
.ns-empty-shot{line-height:1.6;padding:26px 12px;color:var(--dim);text-align:center;font-size:10.5px;background:
  radial-gradient(220px 120px at 50% 30%,rgba(95,242,255,.08),transparent 70%),
  repeating-linear-gradient(0deg,rgba(95,242,255,.03) 0 1px,transparent 1px 18px)}
.ns-ov{position:absolute;inset:0;pointer-events:none}
.ns-rf{position:absolute;border:1px solid var(--cy);background:rgba(95,242,255,.07);pointer-events:auto;cursor:pointer;border-radius:2px}
.ns-rf:hover{background:rgba(95,242,255,.18);border-color:#fff}
.ns-rf.sel{border-color:var(--mg);background:rgba(255,95,162,.16);box-shadow:0 0 0 1px rgba(255,95,162,.5)}
.ns-rf.suspect{border-style:dashed;border-color:var(--am)}
.ns-rf i{position:absolute;left:-1px;top:-14px;font-style:normal;font-size:8px;background:rgba(2,5,12,.92);color:var(--cy);
  padding:0 3px;border:1px solid var(--line);white-space:nowrap;line-height:12px;border-radius:2px}
.ns-cross-x,.ns-cross-y{position:absolute;background:rgba(95,242,255,.42);pointer-events:none}
.ns-cross-x{height:1px;left:0;right:0}.ns-cross-y{width:1px;top:0;bottom:0}
.ns-coord{position:absolute;right:4px;bottom:3px;font-size:8.5px;color:var(--cy);background:rgba(2,5,12,.9);padding:0 4px;
  border:1px solid var(--line);line-height:14px;pointer-events:none;border-radius:2px}
.ns-tag{position:absolute;left:4px;top:3px;font-size:8px;color:var(--dim);background:rgba(2,5,12,.8);padding:0 4px;line-height:14px;border:1px solid var(--line);border-radius:2px;pointer-events:none;letter-spacing:.08em}
.ns-note{border-left:2px solid var(--hair);padding:4px 8px;font-size:10.5px;background:rgba(2,5,12,.55);margin-top:5px;word-break:break-all;border-radius:0 4px 4px 0}
.ns-note.ok{border-left-color:var(--gn)}.ns-note.bad{border-left-color:var(--rd)}
.ns-kv{display:grid;grid-template-columns:auto 1fr;gap:3px 8px;font-size:10px}
.ns-kv .k{color:var(--dim);white-space:nowrap}
.ns-kv .v{word-break:break-all}
.ns-list{border:1px solid var(--line);border-radius:6px;max-height:300px;overflow:auto;background:rgba(2,5,12,.5)}
.ns-item{display:flex;gap:6px;align-items:center;padding:4px 7px;border-bottom:1px solid rgba(26,42,71,.5);cursor:pointer;font-size:10px}
.ns-item:last-child{border-bottom:0}
.ns-item:hover{background:rgba(95,242,255,.06)}
.ns-item.sel{background:rgba(255,95,162,.1);box-shadow:inset 2px 0 0 var(--mg)}
.ns-item .n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ns-item .t{color:var(--dim);font-size:8.5px;white-space:nowrap;font-family:Consolas,monospace}
.ns-badge{font-size:8px;padding:0 4px;line-height:13px;border:1px solid var(--line);border-radius:3px;color:var(--dim);white-space:nowrap;letter-spacing:.04em}
.ns-badge.ok{color:var(--gn);border-color:rgba(92,255,192,.3)}
.ns-badge.bad{color:var(--rd);border-color:rgba(255,92,108,.35)}
.ns-badge.am{color:var(--am);border-color:rgba(255,200,87,.35)}
.ns-badge.vi{color:var(--vi);border-color:rgba(155,140,255,.35)}
.ns-empty{color:var(--dim);font-size:10.5px;padding:12px;text-align:center;border:1px dashed var(--line);border-radius:6px}
.ns-spine{width:100%;max-width:560px;height:auto;display:block;margin:0 auto;border-radius:8px;
  background:
    radial-gradient(260px 200px at 50% 20%,rgba(155,140,255,.07),transparent 70%),
    repeating-linear-gradient(0deg,rgba(95,242,255,.025) 0 1px,transparent 1px 22px)}
.ns-neuron .ring{fill:rgba(6,12,26,.9);stroke:#2b4670;stroke-width:1.4}
.ns-neuron .soma{fill:#0a1730;stroke:#3a5c8f;stroke-width:1.2}
.ns-neuron .nuc{fill:#5ff2ff;opacity:.5}
.ns-neuron.on .ring{stroke:#5ff2ff;stroke-width:1.8}
.ns-neuron.on .soma{fill:#0d2846}
.ns-neuron.on .nuc{fill:#5ff2ff;opacity:1;filter:drop-shadow(0 0 4px #5ff2ff)}
.ns-neuron.bad .ring{stroke:#ff5c6c}
.ns-neuron.bad .nuc{fill:#ff5c6c;filter:drop-shadow(0 0 4px #ff5c6c)}
.ns-neuron text{font-family:"Segoe UI",system-ui,"Microsoft YaHei",sans-serif}
.ns-neuron .lb{font-size:11px;fill:#dbe8ff;font-weight:600}
.ns-neuron .sb{font-size:8.5px;fill:#7c91b4}
.ns-neuron .st{font-size:8.5px;fill:#7c91b4;font-family:Consolas,monospace}
.ns-axon{fill:none;stroke:#243b5f;stroke-width:1.4}
.ns-axon.on{stroke:#5ff2ff;stroke-dasharray:4 6;animation:nsflow 1.1s linear infinite}
@keyframes nsflow{to{stroke-dashoffset:-20}}
.ns-legend{display:flex;gap:10px;flex-wrap:wrap;font-size:8.5px;color:var(--dim);margin-top:6px}
.ns-legend i{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:3px;vertical-align:middle}
.ns-conduction{width:100%;height:auto;display:block;border:1px solid var(--line);border-radius:6px;background:rgba(2,5,12,.55)}
.ns-bars{display:flex;align-items:center;gap:6px;margin:2px 0;font-size:9px}
.ns-bars .nm{width:64px;flex:none;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ns-bars .bar{flex:1;height:8px;background:rgba(26,42,71,.5);position:relative;border-radius:2px;min-width:20px;overflow:hidden}
.ns-bars .bar i{position:absolute;left:0;top:0;bottom:0;background:linear-gradient(90deg,rgba(92,255,192,.4),#5cffc0);min-width:2px;border-radius:2px}
.ns-bars .bar i.bad{background:linear-gradient(90deg,rgba(255,92,108,.35),#ff5c6c)}
.ns-bars .ms{width:52px;text-align:right;flex:none;color:var(--dim);font-family:Consolas,monospace}
.ns-trace{border:1px solid var(--line);border-radius:6px;margin-bottom:5px;background:rgba(3,8,18,.6);overflow:hidden}
.ns-trace-h{display:flex;gap:6px;align-items:center;padding:4px 7px;cursor:pointer;font-size:10px}
.ns-trace-h:hover{background:rgba(95,242,255,.05)}
.ns-trace-h .v{font-weight:600;min-width:52px}
.ns-trace-h .why{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--dim);font-size:8.5px}
.ns-trace-b{padding:6px 7px 8px;border-top:1px solid var(--line);background:rgba(2,5,12,.55)}
.ns-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(88px,1fr));gap:6px}
.ns-stat{border:1px solid var(--line);border-radius:7px;padding:7px 8px;background:rgba(3,8,18,.55)}
.ns-stat b{display:block;font-family:Consolas,monospace;font-size:18px;color:var(--cy);line-height:1.15}
.ns-stat span{font-size:8.5px;color:var(--dim);letter-spacing:.06em}
.ns-kbars{display:flex;align-items:center;gap:6px;font-size:9px;margin:3px 0}
.ns-kbars .nm{width:54px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ns-kbars .bar{flex:1;height:7px;background:rgba(26,42,71,.5);border-radius:2px;overflow:hidden}
.ns-kbars .bar i{display:block;height:100%;background:linear-gradient(90deg,rgba(95,242,255,.3),#5ff2ff)}
.ns-toast{position:absolute;left:50%;bottom:34px;transform:translateX(-50%);max-width:92%;z-index:9;
  background:rgba(4,8,18,.97);border:1px solid var(--cy);color:var(--ink);padding:7px 12px;border-radius:8px;
  font-size:10.5px;box-shadow:0 8px 28px rgba(0,0,0,.6),0 0 20px rgba(95,242,255,.12)}
.ns-banner{border:1px solid rgba(255,92,108,.45);background:rgba(255,92,108,.08);color:#ffc9cf;border-radius:8px;
  padding:6px 8px;margin-bottom:8px;font-size:10.5px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ns-err{border:1px solid var(--rd);color:#ffc9cf;padding:10px;border-radius:6px;font-size:10.5px;white-space:pre-wrap}
.ns-split{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ns-orbar{display:flex;align-items:center;gap:7px;flex-wrap:wrap;border:1px solid var(--line);border-radius:5px;
  padding:5px 8px;margin-bottom:8px;background:linear-gradient(90deg,rgba(255,46,136,.08),rgba(95,242,255,.05),rgba(6,14,26,.9))}
.ns-or-tag{font-family:Consolas,monospace;font-size:8px;font-weight:700;letter-spacing:.16em;color:#04110f;background:var(--mg);padding:2px 5px;border-radius:2px}
.ns-live{display:inline-flex;align-items:center;gap:4px;font-size:8.5px;color:var(--rd);font-family:Consolas,monospace;letter-spacing:.1em}
.ns-live .dot{width:6px;height:6px;border-radius:50%;background:var(--rd);animation:nspulse 1.1s infinite}
@keyframes nspulse{0%,100%{opacity:1;box-shadow:0 0 6px var(--rd)}50%{opacity:.25;box-shadow:none}}
.ns-link{display:inline-flex;align-items:center;gap:4px;font-size:8px;color:var(--cy);border:1px solid rgba(95,242,255,.3);border-radius:999px;padding:1px 6px}
.ns-or-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ns-or-grid .ns-panel{margin-bottom:0}
.ns-or-spine{grid-column:1/-1}
.ns-or-events{grid-column:1/-1}
.ns-or-panel{position:relative}
.ns-or-panel:before,.ns-or-panel:after{content:"";position:absolute;width:12px;height:12px;pointer-events:none;opacity:.55}
.ns-or-panel:before{left:-1px;top:-1px;border-left:1px solid var(--cy);border-top:1px solid var(--cy)}
.ns-or-panel:after{right:-1px;bottom:-1px;border-right:1px solid var(--cy);border-bottom:1px solid var(--cy)}
.ns-or-panel.linked{box-shadow:0 0 0 1px rgba(255,46,136,.35),0 0 18px rgba(255,46,136,.12)}
.ns-or-spine-svg{width:100%;height:auto;display:block;border:1px solid var(--line);border-radius:5px;
  background:radial-gradient(240px 150px at 50% 8%,rgba(95,242,255,.08),transparent 70%),
    repeating-linear-gradient(0deg,rgba(95,242,255,.022) 0 1px,transparent 1px 20px)}
.ns-or-front{fill:url(#orBone);stroke:#8f8878;stroke-width:.8;cursor:pointer}
.ns-or-front.on{stroke:#5ff2ff;stroke-width:1.7;filter:drop-shadow(0 0 5px rgba(95,242,255,.55))}
.ns-or-front.bad{stroke:#ff2e88;stroke-width:1.7;filter:drop-shadow(0 0 5px rgba(255,46,136,.5))}
.ns-or-top{fill:#f5efe2;opacity:.9;pointer-events:none}
.ns-or-side{fill:#b9b09d;opacity:.92;pointer-events:none}
.ns-or-disc{fill:#2a3b5c;opacity:.55;pointer-events:none}
.ns-or-lb{fill:#dbe8ff;font-size:9.5px;font-weight:600}
.ns-or-st{fill:#7c91b4;font-size:8px;font-family:Consolas,monospace}
.ns-or-id{fill:#7c91b4;font-size:7.5px;font-family:Consolas,monospace}
.ns-or-axial-body{fill:url(#orBone);stroke:#8f8878;stroke-width:1}
.ns-or-canal{fill:#070b16;stroke:#24505a;stroke-width:1}
.ns-or-cord{fill:#7fd4ff;opacity:.55}
.ns-or-root{stroke:#8f8878;stroke-width:1;opacity:.7}
.ns-or-title{fill:#7c91b4;font-size:7.5px;letter-spacing:1.4px;font-family:Consolas,monospace}
.ns-or-field .ns-stage img{max-height:250px;object-fit:contain;background:#000}
.ns-stats.sm{grid-template-columns:repeat(2,1fr)}
.ns-stats.sm .ns-stat b{font-size:15px}
.ns-or-events .ns-item{cursor:pointer}
.ns-tiles{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ns-tile{border:1px solid var(--line);border-radius:6px;background:linear-gradient(180deg,rgba(8,20,32,.9),rgba(4,10,18,.86));
  cursor:pointer;min-width:0;overflow:hidden;transition:border-color .12s,box-shadow .12s}
.ns-tile:hover{border-color:var(--cy);box-shadow:0 0 0 1px rgba(95,242,255,.18),0 0 16px rgba(95,242,255,.12)}
.ns-tile-hd{display:flex;align-items:center;gap:5px;padding:5px 8px;border-bottom:1px solid rgba(26,42,71,.7);min-width:0}
.ns-tile-hd b{font-size:10.5px;white-space:nowrap}
.ns-tile-hd span{font-size:7px;letter-spacing:.14em;color:var(--dim);font-family:Consolas,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ns-tile-hd .r{margin-left:auto;font-size:8px;color:var(--cy);white-space:nowrap}
.ns-tile-bd{padding:7px 8px;font-size:9.5px;min-width:0}
.ns-tile-img{width:100%;max-height:88px;object-fit:contain;background:#000;border:1px solid var(--line);border-radius:3px;display:block}
.ns-tile-row{display:flex;align-items:center;gap:6px;margin-bottom:2px;font-size:9px}
.ns-tile-row .n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--dim)}
.ns-tile-row b{font-family:Consolas,monospace;color:var(--cy);font-size:11px}
.ns-expand{position:absolute;inset:0;z-index:8;background:rgba(4,8,16,.985);display:flex;flex-direction:column}
.ns-expand-hd{display:flex;align-items:center;gap:6px;padding:6px 9px;border-bottom:1px solid var(--line);flex:none;flex-wrap:wrap}
.ns-expand-hd b{font-size:11.5px;letter-spacing:.04em}
.ns-expand-hd .r{margin-left:auto;display:flex;gap:4px;align-items:center}
.ns-expand-bd{flex:1;overflow:auto;padding:8px 10px 16px}
.ns-anat-svg{width:100%;height:auto;display:block;border:1px solid var(--line);border-radius:6px;
  background:radial-gradient(260px 200px at 50% 10%,rgba(95,242,255,.07),transparent 70%),
    repeating-linear-gradient(0deg,rgba(95,242,255,.022) 0 1px,transparent 1px 20px)}
.ns-anat-body{fill:rgba(95,242,255,.04);stroke:rgba(95,242,255,.22);stroke-width:1}
.ns-anat-bone{fill:url(#anatBone);stroke:#8f8878;stroke-width:.7}
.ns-anat-vert{fill:url(#anatBone);stroke:#8f8878;stroke-width:.7;cursor:pointer}
.ns-anat-vert.sel{stroke:#5ff2ff;stroke-width:1.7;filter:drop-shadow(0 0 5px rgba(95,242,255,.6))}
.ns-anat-hit{fill:transparent;cursor:pointer}
.ns-anat-rib{fill:none;stroke:#8f8878;stroke-width:.9;opacity:.32;pointer-events:none}
.ns-anat-root{stroke:#ff5fa2;stroke-width:1;opacity:.7;cursor:pointer}
.ns-anat-root.sel{stroke:#5ff2ff;stroke-width:2.1;opacity:1}
.ns-anat-cord{fill:none;stroke:#7fd4ff;stroke-width:5;opacity:.5;cursor:pointer}
.ns-anat-cord.sel{stroke:#5ff2ff;opacity:.95}
.ns-anat-title{fill:#7c91b4;font-size:7.5px;letter-spacing:1.4px;font-family:Consolas,monospace}
.ns-anat-id{fill:#dbe8ff;font-size:9px;font-weight:600;font-family:Consolas,monospace}
.ns-anat-reg{fill:#7c91b4;font-size:8px;font-family:Consolas,monospace}
.ns-anat-actions{border:1px solid var(--line);border-radius:5px;background:rgba(4,12,22,.75);padding:7px 8px;margin-top:7px}
.ns-anat-sel{font-size:10.5px;margin-bottom:3px}
.ns-anat-do{font-size:9px;color:var(--dim);margin-bottom:5px}
.ns-anat-log{font-size:8.5px;color:var(--dim);margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ns-webgl-wrap{position:relative;border:1px solid var(--line);border-radius:6px;overflow:hidden;
  background:radial-gradient(300px 220px at 50% 10%,rgba(95,242,255,.08),transparent 70%),#04080f}
.ns-webgl{width:100%;height:360px;display:block;touch-action:none;cursor:grab}
.ns-webgl:active{cursor:grabbing}
.ns-webgl-hint{position:absolute;right:7px;top:6px;font-size:8px;color:var(--dim);background:rgba(2,6,12,.8);
  border:1px solid var(--line);border-radius:3px;padding:2px 5px;pointer-events:none}
.ns-webgl-msg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:var(--dim);
  font-size:10.5px;text-align:center;padding:20px;line-height:1.6}
.ns-webgl-actions{margin-top:7px}
.ns-table{display:flex;flex-direction:column;gap:6px}
.ns-hero{position:relative;border:1px solid var(--line);border-radius:8px;overflow:hidden;
  background:radial-gradient(420px 300px at 50% 30%,rgba(95,242,255,.07),transparent 72%),#04080f}
.ns-hero:after{content:'';position:absolute;inset:0;z-index:2;pointer-events:none;
  background:radial-gradient(ellipse at center,transparent 52%,rgba(0,0,0,.42))}
.ns-hero .ns-webgl-wrap{border:0;border-radius:0;background:transparent}
.ns-hero .ns-webgl{height:clamp(330px,56vh,520px)}
.ns-hero .ns-webgl-hint{display:none}
.ns-hero .ns-webgl-actions{position:relative;left:auto;right:auto;bottom:auto;z-index:5;margin:0 8px 8px;
  background:rgba(3,8,15,.88);border:1px solid rgba(26,42,71,.9);border-radius:6px;backdrop-filter:blur(8px)}
.ns-hero-cap{position:absolute;left:10px;top:8px;z-index:6;display:flex;flex-direction:column;gap:1px;pointer-events:none}
.ns-hero-cap b{font-size:9px;letter-spacing:.22em;color:var(--cy);font-weight:500}
.ns-hero-cap span{font-size:7.5px;color:var(--dim);font-family:Consolas,monospace}
.ns-hero-modes{position:absolute;right:8px;top:7px;z-index:7;display:flex;gap:3px;flex-wrap:wrap;justify-content:flex-end;max-width:75%}
.ns-stage-rail{position:absolute;left:8px;top:46%;transform:translateY(-50%);z-index:6;display:flex;flex-direction:column;gap:3px;
  padding:5px;border:1px solid rgba(26,42,71,.85);border-radius:5px;background:rgba(3,8,15,.62);backdrop-filter:blur(6px)}
.ns-rail-btn{display:flex;align-items:center;gap:5px;border:0;background:transparent;color:var(--dim);
  font:inherit;font-size:8.5px;padding:2px 3px;cursor:pointer;text-align:left;white-space:nowrap}
.ns-rail-btn i{width:4px;height:4px;border-radius:50%;background:#33506b;flex:none}
.ns-rail-btn.on{color:var(--ink)}
.ns-rail-btn.on i{background:var(--cy);box-shadow:0 0 7px var(--cy)}
.ns-vitals-hud{position:absolute;right:8px;top:42px;z-index:6;display:flex;flex-direction:column;gap:2px;
  padding:5px 7px;border:1px solid rgba(26,42,71,.85);border-radius:5px;background:rgba(3,8,15,.62);
  font-size:8.5px;color:var(--dim);font-family:Consolas,monospace;backdrop-filter:blur(6px)}
.ns-vitals-hud b{color:var(--cy);font-size:10px;margin-left:4px}
.ns-dock{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px}
.ns-chip{display:flex;align-items:center;gap:4px;min-width:0;padding:5px 6px;border:1px solid var(--line);
  border-radius:4px;background:rgba(6,14,24,.8);color:var(--ink);cursor:pointer;font:inherit}
.ns-chip:hover{border-color:var(--cy);background:rgba(10,24,36,.9)}
.ns-chip-l{font-size:8.5px;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ns-chip b{margin-left:auto;font-family:Consolas,monospace;font-size:9.5px;color:var(--cy);white-space:nowrap}
.ns-hero-side{padding:8px;max-height:560px;overflow:auto}
@media(max-width:560px){.ns-dock{grid-template-columns:repeat(2,minmax(0,1fr))}.ns-stage-rail{display:none}.ns-vitals-hud{display:none}}
@media(max-width:560px){.ns-or-grid{grid-template-columns:1fr}.ns-or-spine,.ns-or-events{grid-column:auto}}
@media(max-width:520px){.ns-split{grid-template-columns:1fr}.ns-tiles{grid-template-columns:1fr}}
`;

    // ---------------- helpers ----------------
    async function jfetch(path, opt) {
      const o = Object.assign({ cache: 'no-store' }, opt || {});
      const ac = new AbortController();
      const timer = setTimeout(() => ac.abort(), 6000);
      let r;
      try {
        r = await fetch(API + path, Object.assign({}, o, { signal: ac.signal }));
      } catch (e) {
        if (e && e.name === 'AbortError') throw new Error('请求超时（6s）：' + path);
        throw e;
      } finally {
        clearTimeout(timer);
      }
      const ct = r.headers.get('content-type') || '';
      if (ct.indexOf('json') < 0) {
        let t = '';
        try { t = await r.text(); } catch (e) { t = ''; }
        return { ok: false, why: 'HTTP ' + r.status + ' ' + String(t || '').slice(0, 160) };
      }
      return r.json();
    }
    const api = {
      get: (p) => jfetch(p),
      post: (p, b) => jfetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) }),
    };

    function usePoll(fn, ms, on) {
      const ref = useRef(fn);
      ref.current = fn;
      useEffect(() => {
        if (!on || !ms) return undefined;
        let alive = true;
        let running = false;
        let timer = null;
        const tick = async () => {
          if (!alive) return;
          // 面板在后台时不做无意义轮询
          if (typeof document !== 'undefined' && document.hidden) { timer = setTimeout(tick, ms); return; }
          if (running) return;            // 上一轮还没回来，不再叠加请求
          running = true;
          try { await ref.current(); } catch (e) { /* 各 refresh 自己标记过期 */ } finally { running = false; }
          if (alive) timer = setTimeout(tick, ms);
        };
        tick();                          // 首轮立即取数，别让面板空等一个轮询周期
        return () => { alive = false; clearTimeout(timer); };
      }, [ms, on]);
    }

    function fmtMs(n) {
      if (n == null || n === '') return '—';
      const v = Number(n);
      if (!isFinite(v)) return '—';
      if (v <= 0) return '0ms';
      if (v < 1000) return Math.round(v) + 'ms';
      return (v / 1000).toFixed(v < 10000 ? 2 : 1) + 's';
    }
    function fmtTime(ts) {
      try {
        const d = new Date(Number(ts));
        const p = (x) => String(x).padStart(2, '0');
        return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
      } catch (e) { return '--:--:--'; }
    }
    function pct(part, all) {
      return Math.max(0, Math.min(100, all > 0 ? (part / all) * 100 : 0));
    }
    function uvToScreen(e, shot) {
      const r = e.currentTarget.getBoundingClientRect();
      const u = (e.clientX - r.left) / Math.max(1, r.width);
      const v = (e.clientY - r.top) / Math.max(1, r.height);
      return [Math.round(shot.rect[0] + u * shot.rect[2]), Math.round(shot.rect[1] + v * shot.rect[3])];
    }
    function boxStyle(b, rect) {
      return {
        left: pct(b[0] - rect[0], rect[2]) + '%',
        top: pct(b[1] - rect[1], rect[3]) + '%',
        width: pct(b[2], rect[2]) + '%',
        height: pct(b[3], rect[3]) + '%',
      };
    }

    // ---------------- atoms ----------------
    function Glyph(props) {
      const kind = props.kind;
      const size = props.size || 14;
      const p = {
        width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
        strokeWidth: 1.7, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true,
      };
      if (kind === 'eye') return h('svg', p, h('path', { d: 'M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z' }), h('circle', { cx: 12, cy: 12, r: 2.4 }));
      if (kind === 'arc') return h('svg', p, h('path', { d: 'M4 18c4 0 4-12 8-12s4 12 8 12' }), h('circle', { cx: 4, cy: 18, r: 1.8, fill: 'currentColor' }), h('circle', { cx: 20, cy: 18, r: 1.8, fill: 'currentColor' }));
      if (kind === 'spike') return h('svg', p, h('path', { d: 'M2 14h5l2-8 3 14 3-10 2 4h5' }));
      if (kind === 'synapse') return h('svg', p, h('circle', { cx: 6, cy: 12, r: 2.8 }), h('circle', { cx: 18, cy: 12, r: 2.8 }), h('path', { d: 'M9.5 12h5' }));
      if (kind === 'reflex') return h('svg', p, h('path', { d: 'M5 19c0-7 4-11 7-11s7 4 7 11' }), h('path', { d: 'M8 19H5l2-4' }), h('circle', { cx: 12, cy: 8, r: 2 }));
      if (kind === 'bars') return h('svg', p, h('path', { d: 'M4 20V10M10 20V4M16 20v-7M22 20V7' }));
      if (kind === 'pulse') return h('svg', p, h('path', { d: 'M3 12h4l2-5 3 10 2-5h7' }));
      if (kind === 'spine') return h('svg', p, h('path', { d: 'M12 2v20' }), h('path', { d: 'M8 5h8M7 9h10M8 13h8M7 17h10M8 21h8', opacity: .85 }));
      return h('svg', p, h('circle', { cx: 12, cy: 12, r: 7 }));
    }

    function Chip(props) {
      return h('span', { className: 'ns-chip ' + (props.kind || ''), title: props.title || undefined },
        h('span', { className: 'dot' }), props.label,
        props.value != null ? h('b', null, props.value) : null);
    }

    function Btn(props) {
      const cls = 'ns-btn ' + (props.kind || '') + (props.size === 'sm' ? ' sm' : '') + (props.on ? ' on' : '');
      return h('button', {
        type: 'button', className: cls, disabled: !!props.disabled,
        title: props.title || undefined, onClick: props.onClick,
      }, props.children);
    }

    function Panel(props) {
      return h('section', { className: 'ns-panel ' + (props.className || '') },
        props.title ? h('div', { className: 'ns-panel-hd' },
          h('span', { className: 'ns-panel-t' }, props.title),
          props.sub ? h('span', { className: 'ns-panel-s' }, props.sub) : null,
          h('span', { className: 'r' }, props.right || null)) : null,
        h('div', { className: 'ns-panel-bd' }, props.children));
    }

    function KV(props) {
      const rows = props.rows || [];
      const out = [];
      rows.forEach((r, i) => {
        out.push(h('span', { className: 'k', key: 'k' + i }, r[0]));
        out.push(h('span', { className: 'v', key: 'v' + i }, r[1] == null || r[1] === '' ? '—' : String(r[1])));
      });
      return h('div', { className: 'ns-kv' }, out);
    }

    function Bars(props) {
      const stages = props.stages || [];
      const max = Math.max(1, ...stages.map((s) => Number(s.ms) || 0));
      if (!stages.length) return h('div', { className: 'ns-dim', style: { fontSize: 10 } }, '这次动作没有阶段记录（只读动词或旧引擎）');
      return h('div', null, stages.map((s, i) => h('div', { className: 'ns-bars', key: i, title: (s.why || '') + ' ' + fmtMs(s.ms) },
        h('span', { className: 'nm' }, s.name),
        h('span', { className: 'bar' }, h('i', { className: s.ok === false ? 'bad' : '', style: { width: pct(Number(s.ms) || 0, max) + '%' } })),
        h('span', { className: 'ms' }, fmtMs(s.ms)))));
    }

    // ---------------- logo & chrome ----------------
    function Logo() {
      return h('svg', { className: 'ns-logo', viewBox: '0 0 48 48', 'aria-hidden': true },
        h('defs', null,
          h('linearGradient', { id: 'nsLg', x1: 0, y1: 0, x2: 1, y2: 1 },
            h('stop', { offset: '0%', stopColor: '#5ff2ff' }),
            h('stop', { offset: '100%', stopColor: '#9b8cff' }))),
        h('g', { stroke: 'url(#nsLg)', strokeWidth: 1.2, fill: 'none', strokeLinecap: 'round' },
          h('path', { d: 'M24 7v6M24 18v5M24 28v5M24 38v4' }),
          h('path', { d: 'M24 12c-6 0-9 4-9 8M24 24c6 0 9 4 9 8M24 34c-5 0-8 3-8 7M24 18c5 0 8 3 8 7', opacity: .55 })),
        h('g', { fill: '#07122a', stroke: 'url(#nsLg)', strokeWidth: 1.1 },
          h('circle', { cx: 24, cy: 11, r: 4 }),
          h('circle', { cx: 24, cy: 22, r: 4 }),
          h('circle', { cx: 24, cy: 33, r: 4 }),
          h('circle', { cx: 24, cy: 43, r: 3 })),
        h('g', { fill: '#5ff2ff' },
          h('circle', { cx: 24, cy: 11, r: 1.4 }),
          h('circle', { cx: 24, cy: 22, r: 1.4 }),
          h('circle', { cx: 24, cy: 33, r: 1.4 })));
    }

    function Mesh() {
      return h('div', { className: 'ns-mesh', 'aria-hidden': true },
        h('svg', { className: 'ns-mesh-svg', viewBox: '0 0 420 820', preserveAspectRatio: 'xMidYMid slice' },
          h('g', { stroke: 'rgba(95,242,255,.055)', strokeWidth: 1, fill: 'none' },
            h('path', { d: 'M-20 120 C 80 60, 150 200, 250 150 S 390 90, 460 180' }),
            h('path', { d: 'M-30 420 C 70 360, 160 500, 250 430 S 380 350, 470 460' }),
            h('path', { d: 'M-20 700 C 90 640, 150 780, 260 700 S 400 640, 460 740' }),
            h('path', { d: 'M60 0 C 100 120, 60 220, 120 320 S 140 520, 90 640 S 120 780, 160 820' }),
            h('path', { d: 'M330 0 C 300 140, 360 240, 320 360 S 300 560, 350 680 S 330 780, 300 820' })),
          h('g', { fill: 'rgba(155,140,255,.10)' },
            h('circle', { cx: 250, cy: 150, r: 2.2 }),
            h('circle', { cx: 90, cy: 640, r: 2.2 }),
            h('circle', { cx: 320, cy: 360, r: 2.2 }),
            h('circle', { cx: 160, cy: 820, r: 2.2 }))));
    }

    function Header(props) {
      const { health, healthErr, stop, armed, setArmed, full, setFull, busy, say, setStop, ctx } = props;
      const mOk = health && health.models ? Object.keys(health.models).filter((k) => health.models[k]).length : 0;
      const mAll = health && health.models ? Object.keys(health.models).length : 0;
      return h(React.Fragment, null,
        h('header', { className: 'ns-head' },
          h('div', { className: 'ns-brand' },
            h(Logo),
            h('div', { className: 'ns-brand-t' }, h('b', null, '脊髓'), h('span', null, 'NEURO-SPINE · v' + VER))),
          h('div', { className: 'ns-acts' },
            h(Btn, {
              kind: armed ? 'pri' : '', on: armed,
              title: armed ? '运动通路已使能；再点回到只读' : '运动使能：打开后点击/输入/发键才被允许',
              onClick: () => { setArmed(!armed); say(armed ? '运动通路已断开：只读' : '运动通路已使能：动手前仍会确认'); },
            }, armed ? 'ARM 开' : 'ARM'),
            h(Btn, {
              kind: stop ? 'danger on' : 'danger',
              title: stop ? '解除抑制（删除 STOP 文件）' : '抑制：建 STOP 文件，所有动手动词被拒',
              onClick: () => {
                if (stop) { if (window.confirm('解除抑制？解除后动手动词会恢复可用。')) setStop(false); }
                else { setStop(true); say('已抑制：STOP 文件已建'); }
              },
            }, stop ? '已抑制' : '抑制'),
            h(Btn, {
              title: '把右栏铺成全屏（看反射弧用）',
              onClick: () => {
                try {
                  const sr = ctx.get ? ctx.get('sidebarRight') : null;
                  let ok = false;
                  if (sr && typeof sr.toggleFullscreen === 'function') {
                    try {
                      const el = typeof document !== 'undefined' ? document.querySelector('.ns-root') : undefined;
                      const target = typeof sr.commandTarget === 'function' ? sr.commandTarget(el) : undefined;
                      sr.toggleFullscreen(target);
                      ok = true;
                    } catch (e) { ok = false; }
                  }
                  if (!ok) { ctx.layout.openRightbar(true, !full); ok = true; }
                  setFull(!full);
                } catch (e) { say('全屏切换失败：' + String(e.message || e)); }
              },
            }, full ? '收窄' : '全屏'))),
        h('div', { className: 'ns-vitals' },
          h(Chip, { kind: health ? (health.service8811 ? 'ok' : 'bad') : 'bad', label: '8811', value: health ? (health.service8811 ? '在线' : '离线') : '?', title: healthErr || '反射服务 127.0.0.1:8811' }),
          h(Chip, { kind: health ? (health.gate ? 'ok' : 'warn') : '', label: '闸', value: health ? (health.gate ? '放行' : '占用') : '?', title: health ? '空闲 ' + Math.round((health.idle_ms || 0) / 1000) + 's' : '' }),
          h(Chip, { label: '突触', value: health ? health.elements : '?', title: '元素库（学习到的元素.json）' }),
          h(Chip, { label: '受体', value: health ? mOk + '/' + mAll : '?', title: 'omni_icon / ui_detect' }),
          h(Chip, { label: '编码', value: props.traceCount != null ? props.traceCount : '?', title: '轨迹条数（最近 60）' }),
          busy ? h('span', { className: 'ns-chip warn' }, h('span', { className: 'dot' }), busy) : null));
    }

    function Bus(props) {
      const list = (props.traces || []).slice(0, 14).reverse();
      const W = 420, H = 30;
      const max = Math.max(1, ...list.map((t) => Math.min(8000, Number(t.ms) || 0)));
      const bars = list.map((t, i) => {
        const x = 8 + i * ((W - 16) / Math.max(1, list.length - 1));
        const hh = 3 + (Math.min(1, (Number(t.ms) || 0) / max) * 20);
        return h('line', {
          key: t.id, x1: x, y1: H - 4, x2: x, y2: H - 4 - hh,
          stroke: t.ok ? '#5cffc0' : '#ff5c6c', strokeWidth: 2, strokeLinecap: 'round', opacity: .85,
        });
      });
      return h('div', { className: 'ns-bus' },
        h('span', { className: 'ns-bus-cap' }, '神经总线'),
        h('svg', { viewBox: '0 0 420 30', preserveAspectRatio: 'none', className: 'ns-bus-svg' },
          h('line', { x1: 4, y1: 26, x2: 416, y2: 26, stroke: '#1a2a47', strokeWidth: 1 }),
          bars,
          props.live && !props.live.done ? h('circle', { cx: 415, cy: 12, r: 2.2, fill: '#5ff2ff' }) : null),
        h('span', { className: 'ns-bus-cap r' }, (props.traces || []).length + ' 次'));
    }

    // ---------------- live ----------------
    function Stage(props) {
      const { shot, cands, armed, say, onClick, sel, setSel } = props;
      const [hover, setHover] = useState(null);
      if (!shot || !shot.png) {
        return h('div', { className: 'ns-stage' },
          h('div', { className: 'ns-empty-shot' },
            '视野为空。点「截屏 / 采集」拿当前窗口；',
            h('br'), '按住 Shift 在画面上点，才会真的放电（点屏幕）。'));
      }
      const rect = shot.rect || [0, 0, shot.w, shot.h];
      const onMove = (e) => {
        const r = e.currentTarget.getBoundingClientRect();
        const u = (e.clientX - r.left) / Math.max(1, r.width);
        const v = (e.clientY - r.top) / Math.max(1, r.height);
        setHover({ u, v, x: Math.round(rect[0] + u * rect[2]), y: Math.round(rect[1] + v * rect[3]) });
      };
      const onLeave = () => setHover(null);
      const onCanvasClick = (e) => {
        if (!armed) { say('运动通路未使能：先点 ARM'); return; }
        if (!e.shiftKey) { say('按住 Shift 才放电（真点屏幕）'); return; }
        const xy = uvToScreen(e, shot);
        onClick(xy[0], xy[1]);
      };
      return h('div', { className: 'ns-stage', onMouseMove: onMove, onMouseLeave: onLeave, onClick: onCanvasClick },
        h('img', { src: 'data:image/png;base64,' + shot.png, alt: '屏幕截图', draggable: false }),
        h('span', { className: 'ns-tag' }, 'RECEPTIVE FIELD · ' + (shot.window || 'screen') + ' ' + shot.w + '×' + shot.h + (shot.covered ? ' · 被遮挡' : '')),
        h('div', { className: 'ns-ov' },
          (cands || []).map((c, i) => h('div', {
            key: i,
            className: 'ns-rf' + (c.suspect ? ' suspect' : '') + (sel === i ? ' sel' : ''),
            style: boxStyle(c.box, rect),
            title: (c.label || c.text || '') + ' · ' + (c.src || '?') + ' · ' + (c.score != null ? c.score : ''),
            onClick: (e) => {
              e.stopPropagation();
              setSel(i);
              if (e.shiftKey && armed) onClick(Math.round(c.box[0] + c.box[2] / 2), Math.round(c.box[1] + c.box[3] / 2));
            },
          }, h('i', null, (i + 1) + ' ' + (c.src || '')))),
          hover ? h('div', { className: 'ns-cross-x', style: { top: hover.v * 100 + '%' } }) : null,
          hover ? h('div', { className: 'ns-cross-y', style: { left: hover.u * 100 + '%' } }) : null,
          hover ? h('span', { className: 'ns-coord' }, hover.x + ', ' + hover.y) : null));
    }

    function LiveView(props) {
      const { ctl, shot, cands, setCands, note, win, setWin, auto, setAuto, takeShot, locate, doSpine, traces } = props;
      const { armed, busy, say } = ctl;
      const [sel, setSel] = useState(null);
      const [text, setText] = useState('');
      const [keyName, setKeyName] = useState('ENTER');
      const [x, setX] = useState('');
      const [y, setY] = useState('');
      const cand = sel != null && cands ? cands[sel] : null;

      const clickNow = (cx, cy) => {
        if (!armed) return say('运动通路未使能：先点 ARM');
        if (!Number.isFinite(cx) || !Number.isFinite(cy)) return say('坐标不合法');
        if (cx < 0 || cy < 0) return say('坐标不能是负数');
        if (!window.confirm('真的放电到 (' + cx + ', ' + cy + ')？\n这会移动鼠标并点击。')) return;
        doSpine('click', { x: cx, y: cy }, '点击');
      };
      const clickInputs = () => {
        const sx = String(x).trim(), sy = String(y).trim();
        if (!sx || !sy) return say('先在 x / y 里填屏幕坐标');
        clickNow(Number(sx), Number(sy));
      };
      const fails = (traces || []).filter((t) => !t.ok).slice(0, 3);

      return h('div', null,
        h(Panel, {
          title: '感受野', sub: 'SENSORY INPUT',
          right: [
            h(Btn, { key: 's', kind: 'pri', size: 'sm', disabled: !!busy, onClick: () => takeShot(false) }, '截屏'),
            h(Btn, { key: 'f', size: 'sm', disabled: !!busy, onClick: () => takeShot(true) }, '整屏'),
            h(Btn, { key: 'a', size: 'sm', on: auto, onClick: () => setAuto(!auto), title: '每 3 秒自动采集一次' }, auto ? '自动 开' : '自动'),
            h(Btn, { key: 'r', size: 'sm', disabled: !!busy, onClick: () => takeShot(false) }, '刷新'),
          ],
        },
          h('div', { className: 'ns-row' },
            h('label', { className: 'ns-field', style: { flex: 1 } }, h('span', null, '目标窗口'),
              h('input', { className: 'ns-input', value: win, placeholder: '@fg 或窗口标题片段', onChange: (e) => setWin(e.target.value) }))),
          h('div', { className: 'ns-row' },
            h(Btn, { size: 'sm', disabled: !!busy, onClick: () => locate('input_box') }, '找输入框'),
            h(Btn, { size: 'sm', disabled: !!busy, onClick: () => locate('overlay') }, '找弹窗'),
            h(Btn, { size: 'sm', disabled: !!busy, onClick: () => locate('icon') }, '找图标'),
            h(Btn, { size: 'sm', disabled: !!busy, onClick: () => doSpine('elements', { window: win || '@fg' }, 'UIA 元素树', { readonly: true }) }, '元素树')),
          h(Stage, { shot, cands, armed, say, onClick: clickNow, sel, setSel }),
          note ? h('div', { className: 'ns-note ' + (note.ok ? 'ok' : 'bad') },
            (note.ok ? '✓ ' : '✕ ') + (note.why || (note.ok ? '完成' : '失败')) + (note.ms ? ' · ' + fmtMs(note.ms) : '')) : null),
        h(Panel, { title: '受体候选', sub: 'RECEPTORS' },
          cands && cands.length ? h('div', { className: 'ns-list' }, cands.map((c, i) => h('div', {
            className: 'ns-item' + (sel === i ? ' sel' : ''), key: i, onClick: () => setSel(i),
          },
            h('span', { className: 'ns-badge ' + (c.suspect ? 'am' : 'vi') }, c.src || '?'),
            h('span', { className: 'n' }, (c.label || c.text || '(无文字)')),
            h('span', { className: 't' }, '[' + c.box.join(',') + ']'),
            h('span', { className: 't' }, c.score != null ? String(c.score) : ''),
            h(Btn, { size: 'sm', onClick: (e) => { e.stopPropagation(); clickNow(Math.round(c.box[0] + c.box[2] / 2), Math.round(c.box[1] + c.box[3] / 2)); } }, '放电'))))
            : h('div', { className: 'ns-empty' }, '没有受体命中。先截屏，再找输入框 / 弹窗 / 图标。'),
          cand && cand.suspect ? h('div', { className: 'ns-note bad' }, 'UIA/CDP 受体：Invoke 可能是假绿，必须看本体回读，不要只看 ok。') : null),
        h('div', { className: 'ns-split' },
          h(Panel, { title: '运动输出', sub: 'EFFERENT' },
            h('div', { className: 'ns-row' }, h('input', {
              className: 'ns-input', style: { flex: 1 }, value: text, placeholder: '要输入的文字', onChange: (e) => setText(e.target.value),
            })),
            h('div', { className: 'ns-row' },
              h(Btn, {
                kind: 'danger', size: 'sm', disabled: !!busy || !text,
                onClick: () => { if (!armed) return say('运动通路未使能'); if (window.confirm('把文字输入到当前焦点？')) doSpine('type', { text }, '输入'); },
              }, '输入到焦点'),
              h(Btn, { size: 'sm', onClick: () => say('先点画布上的输入框（按住 Shift），或点候选里的「放电」') }, '怎么定位？'))),
          h(Panel, { title: '发键 / 定点', sub: 'MOTOR' },
            h('div', { className: 'ns-row' },
              h('select', { className: 'ns-select', value: keyName, onChange: (e) => setKeyName(e.target.value) },
                ['ENTER', 'TAB', 'ESC', '^L', '^A', '^C', '^V', 'UP', 'DOWN', 'LEFT', 'RIGHT', 'HOME', 'END', 'BACKSPACE', 'DELETE'].map((k) => h('option', { key: k, value: k }, k))),
              h(Btn, {
                kind: 'danger', size: 'sm', disabled: !!busy,
                onClick: () => { if (!armed) return say('运动通路未使能'); if (window.confirm('发送按键 ' + keyName + '？')) doSpine('key', { keys: keyName }, '发键'); },
              }, '发键')),
            h('div', { className: 'ns-row' },
              h('input', { className: 'ns-input', style: { width: '64px' }, value: x, placeholder: 'x', onChange: (e) => setX(e.target.value) }),
              h('input', { className: 'ns-input', style: { width: '64px' }, value: y, placeholder: 'y', onChange: (e) => setY(e.target.value) }),
              h(Btn, { kind: 'danger', size: 'sm', disabled: !!busy, onClick: clickInputs }, '放电'),
              h(Btn, { size: 'sm', disabled: !!busy, onClick: () => {
                if (!armed) return say('运动通路未使能');
                const sx = String(x).trim(), sy = String(y).trim();
                if (!sx || !sy) return say('先在 x / y 里填屏幕坐标');
                doSpine('hover', { x: Number(sx), y: Number(sy) }, '悬停');
              } }, '悬停')))),
        h(Panel, { title: '抑制记录 / 潜伏期', sub: 'INHIBITION & LATENCY' },
          fails.length ? fails.map((t) => h('div', { className: 'ns-item', key: t.id, style: { cursor: 'default' } },
            h('span', { className: 'ns-badge bad' }, t.verb),
            h('span', { className: 'n' }, (t.category_name ? t.category_name + ' · ' : '') + (t.why || '未过')),
            h('span', { className: 't' }, fmtTime(t.ts)),
            h('span', { className: 't' }, fmtMs(t.ms)))) : h('div', { className: 'ns-empty' }, '最近 60 次没有抑制记录。'),
          h('div', { className: 'ns-row', style: { marginTop: 6 } },
            h('span', { className: 'ns-dim', style: { fontSize: 8.5 } }, '最近：'),
            (traces || []).slice(0, 5).map((t) => h('span', { key: t.id, className: 'ns-badge ' + (t.ok ? 'ok' : 'bad') },
              t.verb + ' ' + (t.ok ? '✓' : '✕') + ' ' + fmtMs(t.ms))))));
    }

    // ---------------- reflex arc ----------------
    function segPath(a, b) {
      const mx = (a.y + b.y) / 2;
      return 'M' + a.x + ' ' + a.y + ' C ' + (a.x + 20) + ' ' + mx + ', ' + (b.x - 20) + ' ' + mx + ', ' + b.x + ' ' + b.y;
    }

    function FlowView(props) {
      const { live, traces, health, stop } = props;
      const stages = (live && live.stages) || [];
      const last = stages.length ? stages[stages.length - 1] : null;
      const activeId = last ? STAGE_NODE[last.name] : null;
      const activeIdx = NODES.findIndex((n) => n.id === activeId);
      const stageOf = (id) => {
        for (let i = stages.length - 1; i >= 0; i--) {
          if (STAGE_NODE[stages[i].name] === id) return stages[i];
        }
        return null;
      };
      const spine = 'M206 18 C 236 100, 186 200, 216 280 C 240 350, 190 400, 208 442';
      const segs = NODES.slice(0, -1).map((n, i) => segPath(n, NODES[i + 1]));
      const activeSeg = activeIdx > 0 ? segs[activeIdx - 1] : null;
      const running = live && !live.done;

      return h('div', null,
        h(Panel, { title: '反射弧', sub: 'SPINAL REFLEX ARC', right: stop ? h('span', { className: 'ns-badge bad' }, '抑制中') : null },
          h('svg', { className: 'ns-spine', viewBox: '0 0 420 460', role: 'img' },
            h('defs', null,
              h('filter', { id: 'nsglow', x: '-60%', y: '-60%', width: '220%', height: '220%' },
                h('feGaussianBlur', { stdDeviation: '2.4', result: 'b' }),
                h('feMerge', null, h('feMergeNode', { in: 'b' }), h('feMergeNode', { in: 'SourceGraphic' })))),
            h('text', { x: 12, y: 24, fill: '#7c91b4', fontSize: 8, letterSpacing: 2 }, 'AFFERENT'),
            h('text', { x: 12, y: 452, fill: '#7c91b4', fontSize: 8, letterSpacing: 2 }, 'EFFERENT'),
            h('path', { d: spine, fill: 'none', stroke: '#182b48', strokeWidth: 7, strokeLinecap: 'round', opacity: .8 }),
            h('path', { d: spine, fill: 'none', stroke: '#2b4670', strokeWidth: 1.2, strokeDasharray: '2 8' }),
            segs.map((d, i) => h('path', { key: 'a' + i, d, className: 'ns-axon' + (i < activeIdx ? ' on' : '') })),
            activeSeg && running ? h('circle', { r: 3.6, fill: '#5ff2ff', filter: 'url(#nsglow)' },
              h('animateMotion', { dur: '0.9s', repeatCount: 'indefinite', path: activeSeg, rotate: 'auto' })) : null,
            NODES.map((n, i) => {
              const st = stageOf(n.id);
              const on = activeId === n.id;
              const bad = (st && st.ok === false) || (stop && n.id === 'gate');
              return h('g', { key: n.id, className: 'ns-neuron' + (on ? ' on' : '') + (bad ? ' bad' : '') },
                h('circle', { className: 'ring', cx: n.x, cy: n.y, r: 25 }),
                h('circle', { className: 'soma', cx: n.x, cy: n.y, r: 16 }),
                h('circle', { className: 'nuc', cx: n.x, cy: n.y, r: 5.5 }),
                h('text', { className: 'lb', x: 260, y: n.y - 8 }, n.label),
                h('text', { className: 'sb', x: 260, y: n.y + 6 }, n.sub),
                h('text', { className: 'st', x: 260, y: n.y + 21, fill: on ? (bad ? '#ff5c6c' : '#5cffc0') : '#7c91b4' },
                  st ? ((st.ms || 0) + 'ms · ' + (st.ok === false ? '抑制' : '通过')) : '待机'),
                h('text', { x: 232, y: n.y + 3, fill: '#7c91b4', fontSize: 8, fontFamily: 'Consolas,monospace' }, '0' + (i + 1)));
            })),
          h('div', { className: 'ns-legend' },
            h('span', null, h('i', { style: { background: '#5cffc0' } }), '通过'),
            h('span', null, h('i', { style: { background: '#ff5c6c' } }), '抑制'),
            h('span', null, h('i', { style: { background: '#2b4670' } }), '待机'),
            h('span', { className: 'ns-dim' }, '段号 01–05 = 反射弧节段')),
          h('div', { className: 'ns-note' },
            '最近动作：' + (live ? (live.verb + ' · ' + (live.done ? (live.ok ? '通过' : '未过') : '进行中')) : '无') + '　',
            '当前阶段：' + (last ? (last.name + ' · ' + (last.ms || 0) + 'ms') : '—') + '　',
            '编码：' + (health ? health.elements : '?') + ' 突触')),
        h(Panel, { title: '最近放电', sub: 'SPIKE EVIDENCE' },
          (traces || []).slice(0, 6).map((t) => h('div', { className: 'ns-trace', key: t.id },
            h('div', { className: 'ns-trace-h' },
              h('span', { className: 'v ns-mono' }, t.verb),
              h('span', { className: 'ns-badge ' + (t.ok ? 'ok' : 'bad') }, t.ok ? '过' : '未过'),
              h('span', { className: 'why' }, (t.category_name ? t.category_name + ' · ' : '') + (t.why || '')),
              h('span', { className: 't ns-mono' }, fmtMs(t.ms))),
            h('div', { className: 'ns-trace-b' }, h(Bars, { stages: t.stages })))))); 
    }

    // ---------------- timeline ----------------
    function conductionPath(stages) {
      const total = Math.max(1, stages.reduce((a, s) => a + (Number(s.ms) || 0), 0));
      let acc = 0;
      const pts = [];
      stages.forEach((s) => {
        acc += Number(s.ms) || 0;
        const x = 12 + (acc / total) * 396;
        const y = 76 - Math.min(42, Math.log10(1 + (Number(s.ms) || 0)) * 16);
        pts.push({ x, y, s });
      });
      const line = 'M12 76 ' + pts.map((p) => 'L' + p.x.toFixed(1) + ' ' + p.y.toFixed(1)).join(' ');
      return { line, pts, total };
    }

    function TimelineView(props) {
      const { live, traces } = props;
      const [sel, setSel] = useState(null);
      const cur = live && live.stages && live.stages.length ? live : null;
      const cond = cur ? conductionPath(cur.stages) : null;
      return h('div', null,
        h(Panel, { title: '锋电位 · 传导', sub: 'SPIKE CONDUCTION', right: h('span', { className: 'ns-dim ns-mono', style: { fontSize: 8.5 } }, cur ? cur.id : '—') },
          cur ? h('div', null,
            h('div', { className: 'ns-row' },
              h('span', { className: 'ns-badge ' + (cur.ok === false ? 'bad' : 'ok') }, cur.verb + ' · ' + (cur.done ? (cur.ok ? '完成' : '未过') : '进行中')),
              h('span', { className: 'ns-dim ns-mono', style: { fontSize: 9 } }, fmtMs(cur.ms)),
              cur.category_name ? h('span', { className: 'ns-badge bad' }, cur.category_name) : null,
              cur.snap ? h('a', { className: 'ns-badge am', href: API + '/api/snap?name=' + encodeURIComponent(String(cur.snap).split('/').pop()), target: '_blank', rel: 'noreferrer' }, '失败快照') : null),
            h('svg', { className: 'ns-conduction', viewBox: '0 0 420 96' },
              h('line', { x1: 8, y1: 76, x2: 412, y2: 76, stroke: '#1a2a47', strokeWidth: 1 }),
              h('polyline', { points: '12,76 ' + cond.pts.map((p) => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(' '), fill: 'none', stroke: '#5ff2ff', strokeWidth: 1.6, strokeLinejoin: 'round' }),
              cond.pts.map((p, i) => h('g', { key: i },
                h('line', { x1: p.x, y1: 76, x2: p.x, y2: p.y, stroke: p.s.ok === false ? '#ff5c6c' : '#2b4670', strokeWidth: .8, strokeDasharray: '1 3' }),
                h('circle', { cx: p.x, cy: p.y, r: 2.6, fill: p.s.ok === false ? '#ff5c6c' : '#5cffc0' }),
                h('text', { x: p.x, y: 90, fill: '#7c91b4', fontSize: 7, textAnchor: 'middle' }, String(p.s.ms || 0)))),
              h('text', { x: 12, y: 12, fill: '#7c91b4', fontSize: 7.5, letterSpacing: 1.5 }, 'mV / LATENCY'),
              h('text', { x: 408, y: 72, fill: '#7c91b4', fontSize: 7.5, textAnchor: 'end' }, fmtMs(cond.total))),
            h(Bars, { stages: cur.stages }))
          : h('div', { className: 'ns-empty' }, '还没有动作。去「感受野」截一张、找一次元素或点一次。')),
        h(Panel, { title: '放电记录', sub: 'SPIKE HISTORY' },
          traces && traces.length ? traces.map((t) => {
            const open = sel === t.id;
            return h('div', { className: 'ns-trace', key: t.id },
              h('div', { className: 'ns-trace-h', onClick: () => setSel(open ? null : t.id) },
                h('span', { className: 't ns-mono', style: { width: 52, flex: 'none' } }, fmtTime(t.ts)),
                h('span', { className: 'v' }, t.verb),
                h('span', { className: 'ns-badge ' + (t.ok ? 'ok' : 'bad') }, t.ok ? '过' : '未过'),
                h('span', { className: 'why' }, (t.category_name ? t.category_name + ' · ' : '') + (t.why || '')),
                h('span', { className: 't ns-mono' }, fmtMs(t.ms))),
              open ? h('div', { className: 'ns-trace-b' },
                h('div', { className: 'ns-row' },
                  h('span', { className: 'ns-badge' }, '来源 ' + (t.src || '?')),
                  h('span', { className: 'ns-badge' }, '窗口 ' + (t.window || '?')),
                  t.parent ? h('span', { className: 'ns-badge' }, '父 ' + t.parent) : null,
                  t.snap ? h('a', { className: 'ns-badge am', href: API + '/api/snap?name=' + encodeURIComponent(String(t.snap).split('/').pop()), target: '_blank', rel: 'noreferrer' }, '快照') : null),
                h(Bars, { stages: t.stages }),
                h('div', { className: 'ns-note' }, 'id ' + t.id + ' · ' + new Date(t.ts).toLocaleString('zh-CN')))
                : null);
          }) : h('div', { className: 'ns-empty' }, '还没有编码。')));
    }

    // ---------------- synapses ----------------
    function ElementsView(props) {
      const { ctl } = props;
      const [q, setQ] = useState('');
      const [data, setData] = useState(null);
      const [sel, setSel] = useState(null);
      const [err, setErr] = useState('');
      const loadRef = useRef(null);
      const load = () => {
        api.get('/api/elements?limit=500&q=' + encodeURIComponent(q)).then((d) => {
          if (d.ok) { setData(d); setErr(''); } else setErr(d.why || '读不到突触库');
        }).catch((e) => setErr(String(e.message || e)));
      };
      loadRef.current = load;
      useEffect(() => { const id = setTimeout(() => loadRef.current(), 250); return () => clearTimeout(id); }, [q]);
      const items = (data && data.items) || [];
      const cur = sel != null ? items[sel] : null;
      const toggle = async () => {
        if (!cur) return;
        if (!confirm((cur.disabled ? '唤醒' : '抑制') + '突触「' + (cur.name || cur.template) + '」？')) return;
        const d = await api.post('/api/element', { template: cur.template, disabled: !cur.disabled });
        if (!d.ok) return ctl.say(d.why || '操作失败');
        ctl.say(d.disabled ? '已抑制（找元素时会跳过）' : '已唤醒');
        loadRef.current();
      };
      const strength = cur && cur.attempts ? Math.round((cur.success || 0) / cur.attempts * 100) : 0;
      return h('div', null,
        h(Panel, { title: '突触库', sub: 'SYNAPSE LIBRARY', right: h('span', { className: 'ns-dim', style: { fontSize: 8.5 } }, data ? data.total + ' 条 · 筛出 ' + data.count : '') },
          h('div', { className: 'ns-row' },
            h('input', { className: 'ns-input', style: { flex: 1 }, placeholder: '搜名字 / 界面 tag', value: q, onChange: (e) => setQ(e.target.value) }),
            h(Btn, { size: 'sm', onClick: load }, '刷新')),
          err ? h('div', { className: 'ns-note bad' }, err) : null,
          h('div', { className: 'ns-list', style: { maxHeight: 330 } },
            items.length ? items.map((it, i) => h('div', {
              className: 'ns-item' + (sel === i ? ' sel' : ''), key: it.i + '-' + i, onClick: () => setSel(i),
            },
              h(Glyph, { kind: 'synapse', size: 12 }),
              h('span', { className: 'ns-badge' }, it.tag || '?'),
              h('span', { className: 'n' }, it.name || it.template),
              it.disabled ? h('span', { className: 'ns-badge bad' }, '抑制') : null,
              h('span', { className: 't' }, (it.success || 0) + '/' + (it.attempts || 0))))
              : h('div', { className: 'ns-empty' }, '没有匹配的突触。'))),
        cur ? h(Panel, { title: '突触权重', sub: 'WEIGHT' },
          h('div', { className: 'ns-row' },
            h('div', { className: 'ns-kbars', style: { flex: 1 } },
              h('span', { className: 'nm' }, '强度'),
              h('span', { className: 'bar' }, h('i', { style: { width: strength + '%' } })),
              h('span', { className: 't' }, strength + '%'))),
          h(KV, { rows: [
            ['名字', cur.name || '(空)'], ['界面', cur.tag], ['状态', cur.status], ['类型', cur.kind],
            ['box', '[' + (cur.box || []).join(', ') + ']'], ['模板', cur.template],
            ['命中/尝试', (cur.success || 0) + ' / ' + (cur.attempts || 0)],
          ] }),
          h('div', { className: 'ns-row', style: { marginTop: 6 } },
            h(Btn, { size: 'sm', onClick: () => {
              if (!cur.box) return ctl.say('这个突触没有 box');
              const cx = Math.round(cur.box[0] + cur.box[2] / 2), cy = Math.round(cur.box[1] + cur.box[3] / 2);
              if (!ctl.armed) return ctl.say('运动通路未使能');
              ctl.doSpine('hover', { x: cx, y: cy }, '悬停');
            } }, '悬停到它'),
            h(Btn, { size: 'sm', kind: cur.disabled ? '' : 'danger', onClick: toggle }, cur.disabled ? '唤醒' : '抑制')))
          : null);
    }

    // ---------------- learned reflexes + programs ----------------
    function ArcsView(props) {
      const { ctl } = props;
      const [arcs, setArcs] = useState([]);
      const [arcSel, setArcSel] = useState(null);
      const [detail, setDetail] = useState(null);
      const [plans, setPlans] = useState([]);
      const [planName, setPlanName] = useState('新程序');
      const [planJson, setPlanJson] = useState(PLAN_TPL);
      const [planNote, setPlanNote] = useState(null);
      const [err, setErr] = useState('');

      const loadArcs = () => api.get('/api/arcs').then((d) => { if (d.ok) setArcs(d.arcs || []); else setErr(d.why || ''); }).catch((e) => setErr(String(e.message || e)));
      const loadPlans = () => api.get('/api/plans').then((d) => { if (d.ok) setPlans(d.plans || []); }).catch(() => {});
      useEffect(() => { loadArcs(); loadPlans(); }, []);
      useEffect(() => {
        if (!arcSel) { setDetail(null); return; }
        api.get('/api/arc?name=' + encodeURIComponent(arcSel)).then((d) => setDetail(d.ok ? d.arc : null)).catch(() => setDetail(null));
      }, [arcSel]);

      const runArc = (name) => {
        if (!ctl.armed) return ctl.say('运动通路未使能');
        if (!window.confirm('整条激发习得反射「' + name + '」？\n里面的步骤会依次真动手。')) return;
        ctl.doSpine('arc', { name }, '习得反射');
      };
      const savePlan = async () => {
        let steps;
        try { steps = JSON.parse(planJson); } catch (e) { return ctl.say('JSON 解析失败：' + String(e.message || e)); }
        if (!Array.isArray(steps)) steps = steps && steps.steps;
        const d = await api.post('/api/plan/save', { name: planName, steps });
        if (!d.ok) return setPlanNote({ ok: false, why: d.why });
        setPlanNote({ ok: true, why: '已保存 ' + d.name + '（' + d.steps + ' 步）' });
        loadPlans();
      };
      const runPlan = async (name, step, dry) => {
        if (!dry && !ctl.armed) return ctl.say('运动通路未使能');
        if (!dry && !window.confirm((step ? '只跑第 ' + step + ' 步' : '整条执行程序「' + name + '」') + '？')) return;
        const d = await api.post('/api/plan', { sub: step ? 'step' : 'run', name, step, dry: !!dry });
        const r = d.data || {};
        setPlanNote({ ok: !!d.ok, why: d.ok ? ('跑了 ' + (r.ran || 0) + '/' + (r.steps || 0) + ' 步') : (d.why || '失败'), results: r.results || [] });
        ctl.refresh();
      };

      return h('div', null,
        h(Panel, { title: '习得反射', sub: 'LEARNED REFLEXES · ' + arcs.length, right: h(Btn, { size: 'sm', onClick: loadArcs }, '刷新') },
          err ? h('div', { className: 'ns-note bad' }, err) : null,
          h('div', { className: 'ns-list', style: { maxHeight: 230 } }, arcs.map((a) => h('div', {
            className: 'ns-item' + (arcSel === a.name ? ' sel' : ''), key: a.name,
            onClick: () => setArcSel(arcSel === a.name ? null : a.name),
          },
            h(Glyph, { kind: 'reflex', size: 12 }),
            h('span', { className: 'n' }, a.name),
            h('span', { className: 'ns-badge' }, a.steps + ' 步'),
            h(Btn, { size: 'sm', onClick: (e) => { e.stopPropagation(); runArc(a.name); } }, '激发')))),
          detail ? h('div', { style: { marginTop: 7 } },
            h('div', { className: 'ns-dim', style: { marginBottom: 4, fontSize: 9.5 } }, detail.trigger || ''),
            h('div', { className: 'ns-list', style: { maxHeight: 200 } }, (detail.steps || []).map((s, i) => h('div', { className: 'ns-item', key: i, style: { cursor: 'default' } },
              h('span', { className: 'ns-badge' }, i + 1),
              h('span', { className: 'n ns-mono' }, JSON.stringify(s))))),
            h('div', { className: 'ns-note' }, '弧由 弧.py 解释：这里只读展示 + 整条激发；单步/回滚没有通用实现，不做假按钮。')) : null),
        h(Panel, { title: '动作程序', sub: 'ACTION PROGRAMS · ' + plans.length },
          h('div', { className: 'ns-list', style: { maxHeight: 160 } },
            plans.length ? plans.map((p) => h('div', { className: 'ns-item', key: p.name, style: { cursor: 'default' } },
              h(Glyph, { kind: 'spike', size: 12 }),
              h('span', { className: 'n' }, p.name + (p.desc ? ' · ' + p.desc : '')),
              h('span', { className: 'ns-badge' }, p.steps + ' 步'),
              h(Btn, { size: 'sm', onClick: () => runPlan(p.name, null, true) }, '试跑'),
              h(Btn, { size: 'sm', onClick: () => runPlan(p.name, null, false) }, '整条跑'),
              h('select', {
                className: 'ns-select', style: { width: 50, padding: '1px 2px', fontSize: 8.5 },
                onChange: (e) => { const v = Number(e.target.value); if (v) runPlan(p.name, v, false); e.target.value = ''; },
              }, h('option', { value: '' }, '单步'), Array.from({ length: p.steps || 0 }, (_, i) => h('option', { key: i, value: i + 1 }, '#' + (i + 1))))))
              : h('div', { className: 'ns-empty' }, '还没有程序。下面写一段 JSON 保存。'))),
          h('div', { className: 'ns-row', style: { marginTop: 6 } },
            h('input', { className: 'ns-input', style: { width: 110 }, value: planName, onChange: (e) => setPlanName(e.target.value) }),
            h(Btn, { size: 'sm', kind: 'pri', onClick: savePlan }, '保存为程序'),
            h(Btn, { size: 'sm', onClick: () => setPlanJson(PLAN_TPL) }, '重置模板')),
          h('textarea', { className: 'ns-textarea', value: planJson, onChange: (e) => setPlanJson(e.target.value), spellCheck: false }),
          h('div', { className: 'ns-dim', style: { fontSize: 8.5, marginTop: 3 } },
            '[{verb,args,note}]；args 的键写 x / kind / window 或 --x / --kind 都行。试跑会给动手动词加 --dry。'),
          planNote ? h('div', { className: 'ns-note ' + (planNote.ok ? 'ok' : 'bad') },
            (planNote.ok ? '✓ ' : '✕ ') + planNote.why,
            planNote.results && planNote.results.length ? h('div', { className: 'ns-dim', style: { marginTop: 3, fontSize: 8.5 } },
              planNote.results.map((r) => '#' + r.step + ' ' + r.verb + ' ' + (r.ok ? '✓' : '✕') + ' ' + fmtMs(r.ms) + (r.why ? ' ' + r.why : '')).join(' · ')) : null) : null);
    }

    // ---------------- firing rate ----------------
    function sparkPoints(list) {
      const arr = (list || []).slice(0, 24).reverse();
      if (!arr.length) return '';
      const max = Math.max(1, ...arr.map((t) => Math.min(20000, Number(t.ms) || 0)));
      return arr.map((t, i) => {
        const x = 8 + i * (404 / Math.max(1, arr.length - 1));
        const y = 54 - Math.min(42, ((Number(t.ms) || 0) / max) * 42);
        return x.toFixed(1) + ',' + y.toFixed(1);
      }).join(' ');
    }

    function StatsView(props) {
      const { traces } = props;
      const [st, setSt] = useState(null);
      const [err, setErr] = useState('');
      useEffect(() => {
        api.get('/api/stats').then((d) => { if (d.ok) setSt(d); else setErr(d.why || ''); }).catch((e) => setErr(String(e.message || e)));
      }, []);
      const byKind = (st && st.by_kind) || {};
      const fails = {};
      (traces || []).forEach((t) => { if (!t.ok) { const k = t.category_name || '其它'; fails[k] = (fails[k] || 0) + 1; } });
      const failTotal = Object.keys(fails).reduce((a, k) => a + fails[k], 0);
      return h('div', null,
        err ? h('div', { className: 'ns-note bad' }, err) : null,
        h(Panel, { title: '放电率', sub: 'FIRING RATE' },
          h('div', { className: 'ns-stats' },
            h('div', { className: 'ns-stat' }, h('b', null, st ? Math.round((st.rate || 0) * 100) + '%' : '?'), h('span', null, '成功')),
            h('div', { className: 'ns-stat' }, h('b', null, st ? st.total : '?'), h('span', null, '总放电')),
            h('div', { className: 'ns-stat' }, h('b', null, st ? fmtMs(st.ms_p50) : '?'), h('span', null, 'p50')),
            h('div', { className: 'ns-stat' }, h('b', null, st ? fmtMs(st.ms_p95) : '?'), h('span', null, 'p95')),
            h('div', { className: 'ns-stat' }, h('b', null, st ? st.ok_count : '?'), h('span', null, '通过'))),
          h('svg', { className: 'ns-conduction', viewBox: '0 0 420 66', style: { marginTop: 6 } },
            h('line', { x1: 6, y1: 56, x2: 414, y2: 56, stroke: '#1a2a47' }),
            h('polyline', { points: sparkPoints(traces), fill: 'none', stroke: '#9b8cff', strokeWidth: 1.5, strokeLinejoin: 'round' }),
            h('text', { x: 10, y: 11, fill: '#7c91b4', fontSize: 7.5, letterSpacing: 1.5 }, 'LATENCY · LAST 24')),
          h('div', { style: { marginTop: 6 } }, Object.keys(byKind).map((k) => {
            const v = byKind[k] || {};
            const r = v.total ? (v.ok || 0) / v.total : 0;
            return h('div', { className: 'ns-kbars', key: k },
              h('span', { className: 'nm' }, k),
              h('span', { className: 'bar' }, h('i', { style: { width: Math.round(r * 100) + '%' } })),
              h('span', { className: 't ns-mono' }, (v.ok || 0) + '/' + (v.total || 0)));
          }))),
        h(Panel, { title: '抑制来源', sub: 'INHIBITION SOURCES' },
          failTotal ? Object.keys(fails).sort((a, b) => fails[b] - fails[a]).map((k) => h('div', { className: 'ns-kbars', key: k },
            h('span', { className: 'nm' }, k),
            h('span', { className: 'bar' }, h('i', { style: { width: Math.round((fails[k] / failTotal) * 100) + '%', background: 'linear-gradient(90deg,rgba(255,92,108,.3),#ff5c6c)' } })),
            h('span', { className: 't ns-mono' }, fails[k] + ' 次')))
            : h('div', { className: 'ns-empty' }, '最近没有抑制记录。')),
        h(Panel, { title: '数据源', sub: 'SOURCE' },
          h(KV, { rows: [['统计', '训练/ui-detect/实验数据.jsonl'], ['轨迹', '训练/ui-detect/trace.jsonl'], ['快照', '训练/ui-detect/fails/'], ['写入', '脊髓统.py 每次动作一行']] })));
    }

    // ---------------- homeostasis ----------------
    function HealthView(props) {
      const { health, healthErr, ctl, stop } = props;
      const [models, setModels] = useState(null);
      const [err, setErr] = useState('');
      const load = () => api.get('/api/models').then((d) => { if (d.ok) setModels(d); else setErr(d.why || ''); }).catch((e) => setErr(String(e.message || e)));
      useEffect(() => { load(); }, []);
      const toggle = async (k, v) => {
        const d = await api.post('/api/models', { set: { [k]: v } });
        if (!d.ok) return ctl.say(d.why || '切换失败');
        ctl.say('受体表达已保存：' + k + '=' + (v ? '表达' : '沉默'));
        load(); ctl.refresh();
      };
      return h('div', null,
        healthErr ? h('div', { className: 'ns-banner' }, h('span', null, '服务没连上：' + healthErr), h(Btn, { size: 'sm', onClick: ctl.refresh }, '重试')) : null,
        h(Panel, { title: '稳态', sub: 'HOMEOSTASIS', right: h(Btn, { size: 'sm', onClick: ctl.refresh }, '刷新') },
          health ? h(KV, { rows: [
            ['服务', '8813 · pid ' + health.pid + ' · v' + health.version],
            ['引擎', health.engine], ['8811', health.service8811 ? '在线' : '离线'],
            ['让位闸', (health.gate ? '放行' : '占用') + ' · 空闲 ' + Math.round((health.idle_ms || 0) / 1000) + 's（' + health.idle_src + '）'],
            ['抑制', health.stop ? 'STOP 文件存在' : '正常'],
            ['突触', health.elements + ' 条'], ['受体', JSON.stringify(health.models)],
            ['耗时', (health.ms || 0) + 'ms'],
          ] }) : h('div', { className: 'ns-empty' }, '没有稳态数据。')),
        h(Panel, { title: '受体表达', sub: 'RECEPTOR EXPRESSION', right: h(Btn, { size: 'sm', onClick: load }, '刷新') },
          err ? h('div', { className: 'ns-note bad' }, err) : null,
          models ? Object.keys(models.models).map((k) => {
            const m = models.models[k];
            return h('div', { className: 'ns-row', key: k },
              h('span', { className: 'ns-badge ' + (m.exists ? 'ok' : 'bad') }, m.exists ? '权重在' : '缺权重'),
              h('span', { style: { flex: 1, fontSize: 10 } }, k),
              h('span', { className: 'ns-dim ns-mono', style: { fontSize: 8 } }, (m.mtime || '') + ' · ' + Math.round((m.size || 0) / 1048576) + 'MB'),
              h(Btn, { size: 'sm', on: models.flags[k], onClick: () => toggle(k, !models.flags[k]) }, models.flags[k] ? '表达' : '沉默'));
          }) : null,
          h('div', { className: 'ns-note' }, '开关存 工具/界面反射/模型开关.json，下一次 locate 生效。8811 若在跑旧代码，需重启一次（护守脚本：反射服务-重启.ps1）。'),
          h('div', { className: 'ns-row', style: { marginTop: 5 } },
            h(Btn, { size: 'sm', kind: 'danger', onClick: () => { if (!ctl.armed) return ctl.say('运动通路未使能'); ctl.setStop(!stop); } }, stop ? '解除抑制' : '抑制'),
            h(Btn, { size: 'sm', onClick: () => ctl.doSpine('gate', {}, '让位闸检查', { readonly: true }) }, '查让位闸'))),
        h(Panel, { title: '边界', sub: 'LIMITS' },
          h('ul', { className: 'ns-dim', style: { margin: 0, paddingLeft: 16, fontSize: 9.5, lineHeight: 1.65 } },
            h('li', null, 'UIA / CDP 来源标 suspect：Invoke 可能假绿，必须看本体回读。'),
            h('li', null, '窗口被盖住时 PrintWindow 可能抓不到内容，回执 covered 会标。'),
            h('li', null, '纯图形区用「像素区」基线与 --diff 判据，单像素不算证据。'),
            h('li', null, '动作程序没有通用回滚：只有单步重放，回滚要按业务自己写。'))));
    }

    // ---------------- aside ----------------
    function Aside(props) {
      const { traces, live, health } = props;
      return h('aside', { className: 'ns-aside' },
        h('div', { className: 'ns-panel-hd', style: { padding: '2px 0 6px', borderBottom: '1px solid var(--line)', marginBottom: 6 } },
          h('span', { className: 'ns-panel-t' }, '突触流'), h('span', { className: 'r ns-dim', style: { fontSize: 8 } }, (traces || []).length + ' 条')),
        live ? h('div', { className: 'ns-note ' + (live.ok === false ? 'bad' : 'ok') },
          (live.done ? '' : '进行中 · ') + live.verb + ' · ' + (live.stages && live.stages.length ? live.stages.length + ' 段' : '只读') + ' · ' + (live.ok === false ? (live.category_name || '未过') : '过')) : null,
        (traces || []).slice(0, 10).map((t) => h('div', { className: 'ns-trace', key: t.id },
          h('div', { className: 'ns-trace-h', style: { cursor: 'default' } },
            h('span', { className: 't ns-mono', style: { width: 46, flex: 'none' } }, fmtTime(t.ts)),
            h('span', { className: 'v', style: { minWidth: 38 } }, t.verb),
            h('span', { className: 'ns-badge ' + (t.ok ? 'ok' : 'bad') }, t.ok ? '过' : '未过'),
            h('span', { className: 'why' }, t.category_name || t.why || '')))),
        h('div', { className: 'ns-dim', style: { marginTop: 8, fontSize: 8.5, lineHeight: 1.7 } },
          'NEURO-SPINE v' + VER, h('br'),
          '数据：' + (traces && traces[0] ? traces[0].id : '—'), h('br'),
          '突触 ' + (health ? health.elements : '?') + ' · 状态随放电刷新'));
    }

    // ---------------- 手术台：实时联动多屏幕 ----------------
    function stageOf(stages, id) {
      for (let i = stages.length - 1; i >= 0; i--) if (STAGE_NODE[stages[i].name] === id) return stages[i];
      return null;
    }

    function Spine3D(props) {
      const { live, stop, pin, setPin } = props;
      const stages = (live && live.stages) || [];
      const last = stages.length ? stages[stages.length - 1] : null;
      const activeId = last ? STAGE_NODE[last.name] : null;
      const focusStage = pin || activeId;
      const focus = OR_VERT.find((v) => v.stage === focusStage) || null;
      const level = focus || OR_VERT.find((v) => v.stage === 'gate') || OR_VERT[1];
      const lvlStage = level && level.stage ? stageOf(stages, level.stage) : null;
      const ax = 485, ay = 158;
      return h('svg', { className: 'ns-or-spine-svg', viewBox: '0 0 600 330', role: 'img' },
        h('defs', null,
          h('linearGradient', { id: 'orBone', x1: 0, y1: 0, x2: 1, y2: 1 },
            h('stop', { offset: '0%', stopColor: '#f0eadc' }), h('stop', { offset: '100%', stopColor: '#c3baa7' })),
          h('filter', { id: 'orGlow', x: '-60%', y: '-60%', width: '220%', height: '220%' },
            h('feGaussianBlur', { stdDeviation: '2', result: 'b' }),
            h('feMerge', null, h('feMergeNode', { in: 'b' }), h('feMergeNode', { in: 'SourceGraphic' })))),
        h('text', { className: 'ns-or-title', x: 10, y: 16 }, 'SAGITTAL · 3D'),
        h('text', { className: 'ns-or-title', x: 590, y: 16, textAnchor: 'end' }, 'AXIAL'),
        h('text', { className: 'ns-or-title', x: 300, y: 16, textAnchor: 'middle', fill: '#ff2e88' },
          focus ? ('LOCK ' + focus.id + ' · ' + (pin ? '手动' : '自动')) : 'LINK AUTO'),
        OR_VERT.map((v, i) => {
          const x = 118 + Math.round(7 * Math.sin(i * 1.1));
          const w = 30 + Math.round(i * 0.8);
          const st = v.stage ? stageOf(stages, v.stage) : null;
          const on = v.stage && v.stage === focusStage;
          const bad = st && st.ok === false;
          return h('g', { key: v.id },
            h('ellipse', { className: 'ns-or-disc', cx: x, cy: v.y + 13, rx: w / 2, ry: 2.6 }),
            h('path', { className: 'ns-or-side', d: 'M' + (x + w / 2) + ' ' + (v.y - 9) + ' L' + (x + w / 2 + 8) + ' ' + (v.y - 14) + ' L' + (x + w / 2 + 8) + ' ' + (v.y + 4) + ' L' + (x + w / 2) + ' ' + (v.y + 9) + ' Z' }),
            h('path', { className: 'ns-or-top', d: 'M' + (x - w / 2) + ' ' + (v.y - 9) + ' L' + (x - w / 2 + 8) + ' ' + (v.y - 14) + ' L' + (x + w / 2 + 8) + ' ' + (v.y - 14) + ' L' + (x + w / 2) + ' ' + (v.y - 9) + ' Z' }),
            h('rect', {
              className: 'ns-or-front' + (on ? ' on' : '') + (bad ? ' bad' : ''),
              x: x - w / 2, y: v.y - 9, width: w, height: 18, rx: 4,
              onClick: v.stage ? () => setPin(pin === v.stage ? null : v.stage) : undefined,
            }),
            h('line', { x1: x + w / 2 + 8, y1: v.y, x2: x + w / 2 + 24, y2: v.y + 7, stroke: '#8f8878', strokeWidth: 1.2, opacity: .7 }),
            h('text', { className: 'ns-or-id', x: x - w / 2 - 6, y: v.y + 3, textAnchor: 'end' }, v.id),
            v.stage ? h('g', null,
              h('line', { x1: x + w / 2 + 10, y1: v.y, x2: 202, y2: v.y, stroke: on ? '#5ff2ff' : '#24505a', strokeWidth: .8, strokeDasharray: '2 3' }),
              h('text', { className: 'ns-or-lb', x: 206, y: v.y - 2, fill: bad ? '#ff8a95' : (on ? '#5ff2ff' : '#dbe8ff') }, v.label),
              h('text', { className: 'ns-or-st', x: 206, y: v.y + 11, fill: on ? '#5ff2ff' : '#7c91b4' },
                st ? ((st.ms || 0) + 'ms · ' + (st.ok === false ? '异常' : '正常')) : '待机')) : null);
        }),
        h('line', { x1: level ? 150 : 150, y1: level ? level.y : 120, x2: ax - 70, y2: ay, stroke: 'rgba(255,46,136,.55)', strokeWidth: .9, strokeDasharray: '3 4' }),
        h('g', { key: 'axial' },
          h('ellipse', { className: 'ns-or-axial-body', cx: ax, cy: ay, rx: 62, ry: 50 }),
          h('circle', { className: 'ns-or-canal', cx: ax, cy: ay, r: 27 }),
          h('ellipse', { className: 'ns-or-cord', cx: ax - 6, cy: ay, rx: 8, ry: 10 }),
          h('ellipse', { className: 'ns-or-cord', cx: ax + 6, cy: ay, rx: 8, ry: 10 }),
          h('line', { x1: ax, y1: ay - 12, x2: ax, y2: ay + 12, stroke: '#0a1730', strokeWidth: 1.2 }),
          h('path', { className: 'ns-or-root', d: 'M' + (ax - 27) + ' ' + ay + ' H' + (ax - 58) + ' M' + (ax + 27) + ' ' + ay + ' H' + (ax + 58) + ' M' + ax + ' ' + (ay - 27) + ' V' + (ay - 47) + ' M' + ax + ' ' + (ay + 27) + ' V' + (ay + 47) }),
          h('circle', { cx: ax, cy: ay - 2, r: 3.2, fill: (stop || (lvlStage && lvlStage.ok === false)) ? '#ff2e88' : '#5ff2ff', filter: 'url(#orGlow)' }),
          h('line', { x1: ax - 34, y1: ay - 2, x2: ax - 22, y2: ay - 2, stroke: '#5ff2ff', opacity: .35 }),
          h('line', { x1: ax + 22, y1: ay - 2, x2: ax + 34, y2: ay - 2, stroke: '#5ff2ff', opacity: .35 }),
          h('text', { className: 'ns-or-title', x: ax, y: 226, textAnchor: 'middle' }, 'AXIAL · ' + (level ? level.id : '—')),
          h('text', { className: 'ns-or-lb', x: ax, y: 244, textAnchor: 'middle' }, level && level.stage ? level.label : '靶点'),
          h('text', { className: 'ns-or-st', x: ax, y: 258, textAnchor: 'middle' },
            lvlStage ? ((lvlStage.ms || 0) + 'ms · ' + (lvlStage.ok === false ? '异常' : '正常')) : '待机 · 未定位')),
        h('text', { x: 206, y: 312, className: 'ns-or-id' },
          (stop ? 'STOP：所有动手动词被拒' : 'PROBE READY · ' + (live && !live.done ? '运行中' : '待机')) + ' · 点椎体锁定靶点'));
    }

    function orEcg(traces) {
      const arr = (traces || []).slice(0, 30).reverse();
      if (!arr.length) return '';
      const max = Math.max(1, ...arr.map((t) => Math.min(20000, Number(t.ms) || 0)));
      return arr.map((t, i) => {
        const x = 8 + i * (404 / Math.max(1, arr.length - 1));
        const y = 64 - Math.min(46, ((Number(t.ms) || 0) / max) * 46);
        return x.toFixed(1) + ',' + y.toFixed(1);
      }).join(' ');
    }

    function TableView(props) {
      const { ctl, live, traces, health, shot, cands, win, setWin, takeShot, locate, doSpine, pf, runPreflight, pfBusy, stop, note, setView } = props;
      const [pin, setPin] = useState(null);
      const [sel, setSel] = useState(null);
      const [autoShot, setAutoShot] = useState(true);
      usePoll(() => takeShot(false, true), 2600, autoShot);
      const stages = (live && live.stages) || [];
      const last = stages.length ? stages[stages.length - 1] : null;
      const activeId = last ? STAGE_NODE[last.name] : null;
      const focusStage = pin || activeId;
      const focus = OR_VERT.find((v) => v.stage === focusStage) || null;
      const focusObj = focusStage ? stageOf(stages, focusStage) : null;
      const linked = live && !live.done;
      const okCount = (traces || []).filter((t) => t.ok).length;
      const rate = traces && traces.length ? Math.round(okCount / traces.length * 100) : 0;
      const now = Date.now();
      const recent = (traces || []).filter((t) => now - Number(t.ts || 0) <= 5 * 60 * 1000);
      const hr = Math.round(recent.length / 5);
      const clickNow = (x, y) => {
        if (!ctl.armed) return ctl.say('器械未入台：先点 ARM');
        if (!window.confirm('下器械到 (' + x + ', ' + y + ')？\n这会真的点击屏幕。')) return;
        doSpine('click', { x, y }, '钳');
      };
      const tracePin = (t) => {
        if (!t.stages || !t.stages.length) return;
        const st = t.stages[t.stages.length - 1];
        const node = STAGE_NODE[st.name];
        if (node) setPin(node);
      };
      return h('div', null,
        h('div', { className: 'ns-orbar' },
          h('span', { className: 'ns-or-tag' }, 'OR'),
          h('span', { style: { fontSize: 10.5, fontWeight: 600, letterSpacing: '.08em' } }, '手术台 · 实时联动'),
          h('span', { className: 'ns-live' }, h('span', { className: 'dot' }), 'LIVE'),
          h('input', { className: 'ns-input', style: { width: 118, fontSize: 9.5, padding: '2px 5px' }, value: win, placeholder: '@fg 或窗口标题', title: '靶窗：@fg 或标题片段', onChange: (e) => setWin(e.target.value) }),
          h('span', { className: 'ns-link' }, 'LINK ' + (focus ? focus.id + ' · ' + focus.label : 'AUTO')),
          h('span', { className: 'ns-badge ' + (pf ? (pf.ready ? 'ok' : 'bad') : 'am') }, pf ? (pf.ready ? '核对通过' : '有阻断') : '未核对'),
          h(Btn, { size: 'sm', disabled: pfBusy, onClick: runPreflight }, pfBusy ? '核对中' : '核对'),
          h('span', { className: 'ns-badge ' + (ctl.armed ? 'ok' : 'bad') }, ctl.armed ? 'ARM 开' : 'ARM 关'),
          h('span', { className: 'ns-badge ' + (stop ? 'bad' : 'ok') }, stop ? 'STOP' : '可动手'),
          h(Btn, { size: 'sm', on: autoShot, onClick: () => setAutoShot(!autoShot) }, autoShot ? '联动采集 开' : '联动采集'),
          h(Btn, { size: 'sm', onClick: () => { setPin(null); ctl.say('已回到自动跟随'); } }, '自动跟随')),
        h('div', { className: 'ns-or-grid' },
          h(Panel, {
            className: 'ns-or-spine ns-or-panel' + (linked ? ' linked' : ''),
            title: '脊柱导航', sub: 'SAGITTAL · AXIAL',
            right: [
              h('span', { key: 't', className: 'ns-link' }, focus ? (focus.id + ' · ' + focus.label) : 'AUTO'),
              h(Btn, { key: 'e', size: 'sm', onClick: () => setView('flow') }, '展开反射弧'),
            ],
          },
            h(Spine3D, { live, stop, pin, setPin }),
            h('div', { className: 'ns-legend' },
              h('span', null, h('i', { style: { background: '#5ff2ff' } }), '当前/锁定靶点'),
              h('span', null, h('i', { style: { background: '#ff2e88' } }), '异常/STOP'),
              h('span', { className: 'ns-dim' }, '点椎体锁定；再点一次回自动'))),
          h(Panel, {
            className: 'ns-or-field ns-or-panel' + (linked ? ' linked' : ''),
            title: '手术野', sub: 'LIVE FIELD',
            right: [
              h(Btn, { key: 'c', size: 'sm', kind: 'pri', disabled: !!ctl.busy, onClick: () => takeShot(false) }, '采集'),
              h(Btn, { key: 'l', size: 'sm', disabled: !!ctl.busy, onClick: () => locate('input_box') }, '找输入框'),
              h(Btn, { key: 'e', size: 'sm', onClick: () => setView('live') }, '展开感受野'),
            ],
          },
            h(Stage, { shot, cands, armed: ctl.armed, say: ctl.say, onClick: clickNow, sel, setSel }),
            note ? h('div', { className: 'ns-note ' + (note.ok ? 'ok' : 'bad') }, (note.ok ? '✓ ' : '✕ ') + (note.why || '') + (note.ms ? ' · ' + fmtMs(note.ms) : '')) : null),
          h(Panel, {
            className: 'ns-or-vitals ns-or-panel' + (linked ? ' linked' : ''),
            title: '作战监护', sub: 'VITALS',
            right: h(Btn, { key: 'e', size: 'sm', onClick: () => setView('stats') }, '展开放电率'),
          },
            h('svg', { className: 'ns-ecg', viewBox: '0 0 420 80' },
              h('line', { x1: 8, y1: 64, x2: 412, y2: 64, stroke: '#1a2a47' }),
              h('polyline', { points: orEcg(traces), fill: 'none', stroke: '#5ff2ff', strokeWidth: 1.4, strokeLinejoin: 'round' }),
              h('text', { x: 10, y: 12, fill: '#7c91b4', fontSize: 7.5, letterSpacing: 1.4 }, 'LATENCY · LAST 30')),
            h('div', { className: 'ns-stats sm', style: { marginTop: 6 } },
              h('div', { className: 'ns-stat' }, h('b', null, hr), h('span', null, '心率 · 次/分')),
              h('div', { className: 'ns-stat' }, h('b', null, rate + '%'), h('span', null, '血氧 · 成功率')),
              h('div', { className: 'ns-stat' }, h('b', null, traces ? traces.filter((t) => !t.ok).length : '?'), h('span', null, '并发症')),
              h('div', { className: 'ns-stat' }, h('b', null, focusObj ? fmtMs(focusObj.ms) : '—'), h('span', null, focus ? focus.label + ' 潜伏期' : '靶点潜伏期'))),
            h('div', { style: { marginTop: 6 } },
              h(KV, { rows: [
                ['靶点', focus ? (focus.id + ' · ' + focus.label) : '自动跟随'],
                ['8811', health ? '在线' : '离线'],
                ['让位闸', health ? (health.gate ? '放行' : '占用') : '?'],
                ['中止', stop ? '已停' : '正常'],
              ] }))),
          h(Panel, {
            className: 'ns-or-events ns-or-panel',
            title: '器械 / 事件', sub: 'TOOLS · EVENTS',
            right: h(Btn, { key: 'e', size: 'sm', onClick: () => setView('timeline') }, '展开记录'),
          },
            h('div', { className: 'ns-row' },
              h(Btn, { size: 'sm', disabled: !!ctl.busy, onClick: () => takeShot(false) }, '采集'),
              h(Btn, { size: 'sm', disabled: !!ctl.busy, onClick: () => locate('overlay') }, '找弹窗'),
              h(Btn, { size: 'sm', disabled: !!ctl.busy, onClick: () => locate('icon') }, '找图标'),
              h(Btn, { size: 'sm', disabled: !!ctl.busy, onClick: () => doSpine('elements', { window: win || '@fg' }, '元素树', { readonly: true }) }, '元素树')),
            (traces || []).slice(0, 6).map((t) => h('div', { className: 'ns-item', key: t.id, onClick: () => tracePin(t) },
              h('span', { className: 'ns-badge ' + (t.ok ? 'ok' : 'bad') }, t.verb),
              h('span', { className: 'n' }, (t.category_name ? t.category_name + ' · ' : '') + (t.why || '')),
              h('span', { className: 't' }, fmtTime(t.ts)),
              h('span', { className: 't ns-mono' }, fmtMs(t.ms)))))));
    }

    // ---------------- 正面解剖（真实节段/肋骨/神经根/脊髓） ----------------
    const ANAT = (() => {
      const a = [];
      for (let i = 1; i <= 7; i++) a.push({ id: 'C' + i, y: 72 + i * 10, w: 14, region: '颈段' });
      for (let i = 1; i <= 12; i++) a.push({ id: 'T' + i, y: 150 + i * 10, w: 20, region: '胸段' });
      for (let i = 1; i <= 5; i++) a.push({ id: 'L' + i, y: 286 + i * 14, w: 26, region: '腰段' });
      a.push({ id: 'S', y: 382, w: 48, region: '骶段', fused: true });
      return a;
    })();

    const ANAT_ACTION = {
      C5: { stage: 'eye', name: '感受', label: '找输入框' },
      T1: { stage: 'gate', name: '抑制闸', label: '查让位闸' },
      T5: { stage: 'hand', name: '运动', label: '打开手术野' },
      T9: { stage: 'judge', name: '本体回读', label: '看回读记录' },
      L2: { stage: 'memory', name: '突触归档', label: '打开突触库' },
    };

    // 每一节的功能短词（BOM 列用，2-5 字）——把脊髓的真实能力挂到每一节上
    const SEG_SHORT = {
      C1: '总览体检', C2: '一句话路由', C3: '端口归属', C4: '元素树',
      C5: '找输入框', C6: '找图标', C7: '按名找',
      T1: '让位闸', T2: '急停', T3: '规则查', T4: '动作锁',
      T5: '执行层', T6: '点中判据', T7: '拒点', T8: '坐标',
      T9: '回读轨迹', T10: '失败快照', T11: '实验数据', T12: '自检',
      L1: '元素库', L2: '突触库', L3: '习得反射', L4: '程序计划', L5: '控制台',
      S: '数据地基', Cord: '脊髓统引擎',
    };
    const SPINE_CLIN = {
      C1: ['头颈深层屈伸', '枕部'],
      C2: ['颈部旋转 / 颈侧屈', '枕部 · 颈后'],
      C3: ['膈肌 / 颈侧屈', '颈部'],
      C4: ['肩胛提肌 / 膈肌', '肩部 · 锁骨上'],
      C5: ['三角肌 / 肱二头肌', '上臂外侧'],
      C6: ['肱二头肌 / 腕伸', '前臂外侧 · 拇指'],
      C7: ['肱三头肌 / 腕屈', '中指'],
      C8: ['指屈肌', '前臂内侧 · 小指'],
      T1: ['手内在肌', '上臂内侧'],
      T2: ['肋间肌', '腋窝'],
      T3: ['肋间肌', '第 3 肋间'],
      T4: ['肋间肌', '乳头线'],
      T5: ['肋间肌', '剑突'],
      T6: ['肋间肌 / 腹直肌上部', '剑突下'],
      T7: ['肋间肌 / 腹肌', '肋缘下'],
      T8: ['肋间肌 / 腹肌', '肋缘下 · 上腹'],
      T9: ['腹肌 / 肋间肌', '脐上'],
      T10: ['腹肌', '脐'],
      T11: ['腹肌', '脐下 · 下腹'],
      T12: ['腹肌 / 腰方肌', '腹股沟上'],
      L1: ['髂腰肌 / 髋屈', '腹股沟 · 大腿前上'],
      L2: ['髋屈 / 股四头肌', '大腿前'],
      L3: ['股四头肌 / 膝伸', '膝内侧'],
      L4: ['股四头肌 / 踝背屈', '小腿内侧 · 足背内侧'],
      L5: ['拇长伸 / 踝背伸', '小腿外侧 · 足背'],
      S: ['括约肌 / 踝跖屈', '会阴 · 足外侧'],
      Cord: ['传导束：上行感觉 / 下行运动', '——'],
    };
    const SEG_FILES = {
      C1: ['脊髓统.py', '自检.py'],
      C2: ['注册表.py', '目标.py'],
      C3: ['目标.py', '语义.py', '解析器v0.py'],
      C4: ['目标.py', '语义.py', '解析器v0.py'],
      C5: ['目标.py', '语义.py', '解析器v0.py'],
      C6: ['动.py', '点到位.py'],
      C7: ['动.py', '点到位.py'],
      T1: ['脊髓统.py', '脊髓.py'],
      T5: ['脊髓.py', '手眼.py'],
      T6: ['目标.py', '动.py', '点并验.py', '变化判据.py'],
      T9: ['脊髓统.py', '卫生.py', '脊髓教训.py'],
      T12: ['面板\\服务.py', '脊髓统.py'],
      L1: ['动.py'],
      L2: ['元素库.py', '注册表.py'],
      L3: ['动.py', '点到位.py'],
      L5: ['动.py', '点到位.py'],
      S: ['弧.py', '闸门.py', '闸.py'],
      Cord: ['脊髓统.py', '脊髓.py', '脊髓2.py', '脊髓教训.py'],
    };
    function segFiles(id) {
      if (SEG_FILES[id]) return SEG_FILES[id];
      if (/^T/.test(id)) return ['目标.py', '手眼.py'];
      if (/^C/.test(id)) return ['目标.py', '语义.py'];
      if (/^L/.test(id)) return ['动.py', '点到位.py'];
      return ['脊髓统.py'];
    }
    function segShort(id) { return SEG_SHORT[id] || '—'; }

    // 每一节的功能与细节（选中/悬停用）——真实能力，不是解剖学复述
    const SEG_FUNC = {
      C1: '入口·总览：脊髓统.py status 一次看到闸门/服务/元素/模型/模式；判据 elements>0 且模型就绪。',
      C2: '一句话路由：脊髓.py "看 X"/"点 X" —— Chromium→CDP、UIA 只有壳→降级、都不通就明说。',
      C3: '端口归属：前台 hwnd→pid 比对监听端口 owner；对不上报 route_is_cdp_no_port，绝不串到别的浏览器页面。',
      C4: '元素树：elements 走 UIA；DSH 这类网页一般只有个壳，网页元素请改走 CDP。',
      C5: '找输入框：see --kind input_box，几何+模型+焦点校正；候选要挑，不是全信。',
      C6: '找图标：icons 返回 box/center_abs/score；名字需 learn 补。',
      C7: '按名找：find --name 阈值 0.8，分数不到不点；今日修过 mark 参数撞名崩溃。',
      T1: '让位闸：gate 发现她在用键鼠就等，最多 12s，仍不放行就停整条（返回 3）。',
      T2: '急停：STOP 文件存在时所有动手动词 rc=3，连 --dry 也先拦。',
      T3: '规则查：查规则.py --action click 命中 verify-change / leaf-only / no-response-check-screen，打 stderr。',
      T4: '动作锁：同一时刻只允许一个驱动（15s 互斥），被占返回 lock_blocked，防止两条串抢鼠标。',
      T5: '执行层：动.py 是唯一真输入出口，负责 DPI、SetCursorPos/mouse_event 与三道闸；真点击只从这里走。',
      T6: '点中判据四条：into_input / focus_is_at_point / 像素变了 / 整条控件链变了；不再认「焦点变了」。',
      T7: '拒点：strict-type 遇 ImageControl 等不可点类型直接 rc=2、未移动鼠标；trace 里带失败快照。',
      T8: '坐标契约：box 是屏幕物理像素（150% 缩放×1.4988），capture 是 [高,宽]，点中心 = box+半宽/半高。',
      T9: '回读轨迹：trace.jsonl 记每次动词的 stages/why/ms，可回放定位。',
      T10: '失败快照：失败自动截到 训练/ui-detect/fails/，比文字回执更快认出「点到哪了」。',
      T11: '实验数据：实验数据.jsonl 累计 click_real；这是长期口径，不等于专项评测。',
      T12: '自检：自检.py（内核 + 组合，约 20 秒，不碰键鼠）；STOP 在时命中数会少。',
      L1: '元素库：模板 + 敏化（历史失败降权）；learn 学、遗忘元素.py 降级/清理。',
      L2: '突触库：学习到的元素.json（attempts/success/status），可禁用/唤醒；L2 打开突触库页。',
      L3: '习得反射：弧 24 条，整条执行、任一步失败即停；弧.py --list 看名，面板可整条激发。',
      L4: '程序计划：序列.py 的 steps.json 与 计划/*.json，N 步一个进程跑完；面板可存/跑/单步。',
      L5: '控制台：8813 面板 8+ 接口（health/stats/trace/arcs/plans/elements/models…），Shift 才真点。',
      S: '数据地基：元素/弧/trace/失败快照/模型开关/日志都在 训练/ui-detect 与 界面反射，路径见功能地图。',
      Cord: '脊髓统引擎（8813）：health 实时回 engine / pid / 版本 / 端口；DAT 里的突触、受体、闸门、停急都是它的读数；质量位判据另看 trace、失败快照与宿主现读哈希。',
    };
    function segFunc(id) { return SEG_FUNC[id] || '—'; }

    function anatRegion(id) {
      if (id === 'Cord') return '脊髓';
      if (id === 'S') return '骶骨 S1–S5';
      const r = id[0];
      return r === 'C' ? '颈段' : r === 'T' ? '胸段' : r === 'L' ? '腰段' : '骶段';
    }

    function AnatomyFront(props) {
      const { live, pin, setPin, ctl, openPage, locate, doSpine, stop } = props;
      const [sel, setSel] = useState({ type: 'vert', id: 'T1' });
      const [pulse, setPulse] = useState(0);
      const [arcCount, setArcCount] = useState(null);
      const [log, setLog] = useState([]);
      const selId = sel.type === 'cord' ? 'Cord' : sel.id;
      const action = ANAT_ACTION[selId] || null;
      const selY = selId === 'Cord' ? 220 : (ANAT.find((v) => v.id === selId) || {}).y || 160;
      const stages = (live && live.stages) || [];
      const stage = action ? stageOf(stages, action.stage) : null;
      const pick = (type, id) => {
        setSel({ type, id });
        const a = ANAT_ACTION[id];
        if (a && a.stage) setPin(a.stage);
      };
      const stimulate = () => {
        setPulse(Date.now());
        setTimeout(() => setPulse(0), 1200);
        setLog((prev) => [selId + ' 刺激', ...prev].slice(0, 3));
        ctl.say('已施加模拟刺激：' + selId + '（不触发真实动作）');
      };
      const runAction = () => {
        if (!action) return ctl.say('该节段没有关联作用');
        if (action.stage && pin !== action.stage) setPin(action.stage);
        ctl.say('执行关联作用：' + action.name + ' · ' + action.label);
        if (selId === 'C5') locate('input_box');
        else if (selId === 'T1') doSpine('gate', {}, '查让位闸', { readonly: true });
        else if (selId === 'T5') openPage('live');
        else if (selId === 'T9') openPage('timeline');
        else if (selId === 'L2') openPage('elements');
      };
      const regionTxt = anatRegion(selId);
      const typeTxt = sel.type === 'cord' ? '脊髓' : sel.type === 'root' ? '神经根' : (selId === 'S' ? '骶骨' : '椎体');
      return h('div', null,
        h('div', { className: 'ns-anat-actions', style: { marginTop: 0, marginBottom: 6 } },
          h('div', { className: 'ns-anat-sel' }, '选中：', h('b', null, selId), ' · ' + regionTxt + ' · ' + typeTxt),
          h('div', { className: 'ns-row' },
            h(Btn, { size: 'sm', onClick: stimulate }, '刺激（模拟）'),
            h(Btn, { size: 'sm', kind: action ? 'pri' : '', disabled: !action, onClick: runAction }, action ? '执行：' + action.label : '无关联作用'))),
        h('svg', { className: 'ns-anat-svg', viewBox: '0 0 620 500', role: 'img' },
          h('defs', null,
            h('linearGradient', { id: 'anatBone', x1: 0, y1: 0, x2: 1, y2: 1 },
              h('stop', { offset: '0%', stopColor: '#efe8d8' }), h('stop', { offset: '100%', stopColor: '#bfb5a1' })),
            h('linearGradient', { id: 'anatBody', x1: 0, y1: 0, x2: 0, y2: 1 },
              h('stop', { offset: '0%', stopColor: 'rgba(95,242,255,.10)' }), h('stop', { offset: '100%', stopColor: 'rgba(255,46,136,.05)' }))),
          h('text', { className: 'ns-anat-title', x: 12, y: 16 }, 'ANATOMY · FRONT'),
          h('text', { className: 'ns-anat-title', x: 608, y: 16, textAnchor: 'end' }, 'AXIAL'),
          h('path', { className: 'ns-anat-body', d: 'M250 14 C 214 14, 196 38, 196 66 C 196 84, 204 96, 214 102 L 156 108 C 126 114, 108 136, 108 176 L 104 260 C 104 306, 124 336, 144 356 L 152 430 C 170 444, 198 448, 218 438 L 250 420 L 282 438 C 302 448, 330 444, 348 430 L 356 356 C 376 336, 396 306, 396 260 L 392 176 C 392 136, 374 114, 344 108 L 286 102 C 296 96, 304 84, 304 66 C 304 38, 286 14, 250 14 Z' }),
          h('ellipse', { cx: 250, cy: 48, rx: 35, ry: 36, fill: 'rgba(95,242,255,.05)', stroke: 'rgba(95,242,255,.28)' }),
          h('path', { d: 'M228 70 Q250 82 272 70', fill: 'none', stroke: '#8f8878', strokeWidth: 1.2, opacity: .7 }),
          h('path', { d: 'M250 112 C 220 106, 190 108, 170 114 M250 112 C 280 106, 310 108, 330 114', fill: 'none', stroke: '#8f8878', strokeWidth: 1.1, opacity: .55 }),
          h('rect', { x: 244, y: 164, width: 12, height: 104, rx: 4, fill: '#bfb5a1', opacity: .55 }),
          ANAT.filter((v) => v.id[0] === 'T').map((v) => h('g', { key: 'rib' + v.id },
            h('path', { className: 'ns-anat-rib', d: 'M' + (250 - v.w / 2) + ' ' + v.y + ' C ' + (250 - 62) + ' ' + (v.y - 4) + ', ' + (250 - 94) + ' ' + (v.y + 18) + ', ' + (250 - 78) + ' ' + (v.y + 38) }),
            h('path', { className: 'ns-anat-rib', d: 'M' + (250 + v.w / 2) + ' ' + v.y + ' C ' + (250 + 62) + ' ' + (v.y - 4) + ', ' + (250 + 94) + ' ' + (v.y + 18) + ', ' + (250 + 78) + ' ' + (v.y + 38) }))),
          h('path', { d: 'M250 360 C 210 356, 170 380, 150 420 C 180 440, 220 440, 250 420 M250 360 C 290 356, 330 380, 350 420 C 320 440, 280 440, 250 420', fill: 'rgba(95,242,255,.03)', stroke: 'rgba(95,242,255,.28)', strokeWidth: 1 }),
          h('path', { className: 'ns-anat-cord' + (sel.type === 'cord' ? ' sel' : ''), d: 'M250 72 C 252 150, 248 250, 250 360', onClick: () => pick('cord', 'Cord') }),
          h('path', { className: 'ns-anat-cord', d: 'M250 72 C 252 150, 248 250, 250 360', stroke: 'transparent', strokeWidth: 14, opacity: 1, onClick: () => pick('cord', 'Cord') }),
          ANAT.map((v) => h('g', { key: v.id },
            h('line', { className: 'ns-anat-root' + (sel.type === 'root' && sel.id === v.id ? ' sel' : ''), x1: 250 - v.w / 2, y1: v.y, x2: 250 - v.w / 2 - 16, y2: v.y + 5, onClick: () => pick('root', v.id) }),
            h('line', { className: 'ns-anat-root' + (sel.type === 'root' && sel.id === v.id ? ' sel' : ''), x1: 250 + v.w / 2, y1: v.y, x2: 250 + v.w / 2 + 16, y2: v.y + 5, onClick: () => pick('root', v.id) }),
            v.fused
              ? h('path', { className: 'ns-anat-vert' + (sel.type === 'vert' && sel.id === v.id ? ' sel' : ''), d: 'M226 370 Q250 360 274 370 L268 398 Q250 406 232 398 Z', onClick: () => pick('vert', v.id) })
              : h('rect', { className: 'ns-anat-vert' + (sel.type === 'vert' && sel.id === v.id ? ' sel' : ''), x: 250 - v.w / 2, y: v.y - 4, width: v.w, height: 8, rx: 2, onClick: () => pick('vert', v.id) }),
            v.fused ? null : h('line', { x1: 250 - v.w / 2 - 1, y1: v.y, x2: 250 - v.w / 2 - 6, y2: v.y, stroke: '#8f8878', strokeWidth: 1.6 }),
            v.fused ? null : h('line', { x1: 250 + v.w / 2 + 1, y1: v.y, x2: 250 + v.w / 2 + 6, y2: v.y, stroke: '#8f8878', strokeWidth: 1.6 }),
            h('line', { x1: 250 - v.w / 2 - 2, y1: v.y + 5, x2: 250 + v.w / 2 + 2, y2: v.y + 5, stroke: 'rgba(95,242,255,.18)', strokeWidth: 1 }),
            h('rect', { className: 'ns-anat-hit', x: 250 - 18, y: v.y - 6, width: 36, height: 12, onClick: () => pick('vert', v.id) }))),
          h('path', { d: 'M214 128 C 170 150, 150 180, 145 210 M286 128 C 330 150, 350 180, 355 210', fill: 'none', stroke: '#ff5fa2', strokeWidth: 1.4, opacity: .5, strokeDasharray: '3 3' }),
          h('path', { d: 'M226 300 C 200 320, 180 340, 170 370 M274 300 C 300 320, 320 340, 330 370', fill: 'none', stroke: '#ff5fa2', strokeWidth: 1.4, opacity: .45, strokeDasharray: '3 3' }),
          h('path', { d: 'M232 386 C 210 402, 195 420, 190 440 M268 386 C 290 402, 305 420, 310 440', fill: 'none', stroke: '#ff5fa2', strokeWidth: 1.2, opacity: .4, strokeDasharray: '3 3' }),
          h('text', { className: 'ns-anat-reg', x: 62, y: 108 }, 'C1–C7'), h('line', { x1: 88, y1: 104, x2: 240, y2: 104, stroke: 'rgba(124,145,180,.25)' }),
          h('text', { className: 'ns-anat-reg', x: 62, y: 214 }, 'T1–T12'), h('line', { x1: 88, y1: 210, x2: 240, y2: 210, stroke: 'rgba(124,145,180,.25)' }),
          h('text', { className: 'ns-anat-reg', x: 62, y: 322 }, 'L1–L5'), h('line', { x1: 88, y1: 318, x2: 240, y2: 318, stroke: 'rgba(124,145,180,.25)' }),
          h('text', { className: 'ns-anat-reg', x: 62, y: 386 }, 'S1–S5'), h('line', { x1: 88, y1: 382, x2: 236, y2: 382, stroke: 'rgba(124,145,180,.25)' }),
          h('g', { key: 'axial' },
            h('ellipse', { className: 'ns-or-axial-body', cx: 500, cy: 110, rx: 52, ry: 42 }),
            h('circle', { className: 'ns-or-canal', cx: 500, cy: 110, r: 20 }),
            h('ellipse', { className: 'ns-or-cord', cx: 495, cy: 110, rx: 6, ry: 8 }),
            h('ellipse', { className: 'ns-or-cord', cx: 505, cy: 110, rx: 6, ry: 8 }),
            h('path', { className: 'ns-or-root', d: 'M480 110 H452 M520 110 H548 M500 90 V70 M500 130 V150' }),
            h('circle', { cx: 500, cy: 108, r: 2.6, fill: stop ? '#ff2e88' : '#5ff2ff' }),
            h('text', { className: 'ns-anat-title', x: 500, y: 182, textAnchor: 'middle' }, 'AXIAL · ' + (selId === 'Cord' ? 'CORD' : selId)),
            h('text', { className: 'ns-anat-id', x: 500, y: 197, textAnchor: 'middle' }, regionTxt),
            h('text', { className: 'ns-or-st', x: 500, y: 210, textAnchor: 'middle' },
              stage ? ((stage.ms || 0) + 'ms · ' + (stage.ok === false ? '异常' : '正常')) : '待机')),
          pulse ? h('circle', { key: pulse, cx: 250, cy: selY, r: 3, fill: 'none', stroke: '#5ff2ff', strokeWidth: 1.5 },
            h('animate', { attributeName: 'r', values: '3;16;3', dur: '1s', repeatCount: '1' }),
            h('animate', { attributeName: 'opacity', values: '1;0;0', dur: '1s', repeatCount: '1' })) : null,
          h('text', { className: 'ns-anat-title', x: 12, y: 492 }, '椎体 · 椎间盘 · 神经根 · 脊髓 · 12 对肋骨')),
        h('div', { className: 'ns-anat-actions' },
          h('div', { className: 'ns-anat-sel' }, '选中：', h('b', null, selId), ' · ' + regionTxt + ' · ' + typeTxt),
          h('div', { className: 'ns-anat-do' }, action ? ('关联：' + action.name + ' · ' + action.label + (stage ? ' · ' + fmtMs(stage.ms) : '')) : '该节段没有关联动作；可施加模拟刺激或看记录。'),
          h('div', { className: 'ns-row' },
            h(Btn, { size: 'sm', onClick: stimulate }, '刺激（模拟）'),
            h(Btn, { size: 'sm', kind: action ? 'pri' : '', disabled: !action, onClick: runAction }, action ? '执行：' + action.label : '无关联作用'),
            h(Btn, { size: 'sm', onClick: () => openPage('timeline') }, '看记录')),
          h('div', { className: 'ns-anat-log' }, '刺激记录：' + (log.length ? log.join(' · ') : '—'))));
    }

    // ---------------- 真 3D：BodyParts3D 网格 + 原生 WebGL ----------------
    function m4Perspective(fovy, aspect, near, far) {
      const f = 1 / Math.tan(fovy / 2);
      const nf = 1 / (near - far);
      return new Float32Array([
        f / aspect, 0, 0, 0,
        0, f, 0, 0,
        0, 0, (far + near) * nf, -1,
        0, 0, 2 * far * near * nf, 0,
      ]);
    }
    function m4LookAt(eye, center, up) {
      const z = norm3([eye[0] - center[0], eye[1] - center[1], eye[2] - center[2]]);
      const x = norm3(cross3(up, z));
      const y = cross3(z, x);
      return new Float32Array([
        x[0], y[0], z[0], 0,
        x[1], y[1], z[1], 0,
        x[2], y[2], z[2], 0,
        -dot3(x, eye), -dot3(y, eye), -dot3(z, eye), 1,
      ]);
    }
    function m4Mul(a, b) {
      const o = new Float32Array(16);
      for (let c = 0; c < 4; c++) {
        for (let r = 0; r < 4; r++) {
          o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
        }
      }
      return o;
    }
    function dot3(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
    function cross3(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
    function norm3(a) { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; }

    function parseSpineBin(buf) {
      const dv = new DataView(buf);
      const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
      if (magic !== 'SPN1') throw new Error('模型格式不对：' + magic);
      const hlen = dv.getUint32(4, true);
      const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hlen)));
      let off = 8 + hlen;
      const posBytes = header.totalVertices * 3 * 4;
      const positions = new Float32Array(buf.slice(off, off + posBytes)); off += posBytes;
      const normals = new Float32Array(buf.slice(off, off + posBytes)); off += posBytes;
      const indices = new Uint32Array(buf.slice(off, off + header.totalIndices * 4));
      const parts = header.parts.map((p) => {
        const min = [1e9, 1e9, 1e9], max = [-1e9, -1e9, -1e9];
        for (let i = p.vstart; i < p.vstart + p.vcount; i++) {
          for (let k = 0; k < 3; k++) {
            const v = positions[i * 3 + k];
            if (v < min[k]) min[k] = v;
            if (v > max[k]) max[k] = v;
          }
        }
        return Object.assign({}, p, { min, max });
      });
      return { header, positions, normals, indices, parts };
    }

    function rayBox(o, d, min, max) {
      let tmin = 0, tmax = 1e9;
      for (let k = 0; k < 3; k++) {
        if (Math.abs(d[k]) < 1e-8) {
          if (o[k] < min[k] || o[k] > max[k]) return false;
        } else {
          let t1 = (min[k] - o[k]) / d[k], t2 = (max[k] - o[k]) / d[k];
          if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
          if (t1 > tmin) tmin = t1;
          if (t2 < tmax) tmax = t2;
          if (tmin > tmax) return false;
        }
      }
      return true;
    }
    function rayTri(o, d, a, b, c) {
      const e1 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      const e2 = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
      const p = cross3(d, e2);
      const det = dot3(e1, p);
      if (Math.abs(det) < 1e-9) return -1;
      const inv = 1 / det;
      const t = [o[0] - a[0], o[1] - a[1], o[2] - a[2]];
      const u = dot3(t, p) * inv;
      if (u < 0 || u > 1) return -1;
      const q = cross3(t, e1);
      const v = dot3(d, q) * inv;
      if (v < 0 || u + v > 1) return -1;
      const dist = dot3(e2, q) * inv;
      return dist > 0 ? dist : -1;
    }

    function buildEdges(model) {
      const all = [];
      const feat = [];
      for (const p of model.parts) {
        const map = new Map();
        const add = (a, b, n) => {
          const key = a < b ? a * 65536 + b : b * 65536 + a;
          let e = map.get(key);
          if (!e) { e = { a, b, n: [] }; map.set(key, e); }
          e.n.push(n);
        };
        for (let i = p.istart; i < p.istart + p.icount; i += 3) {
          const a = model.indices[i], b = model.indices[i + 1], c = model.indices[i + 2];
          const ax = model.positions[a * 3], ay = model.positions[a * 3 + 1], az = model.positions[a * 3 + 2];
          const bx = model.positions[b * 3], by = model.positions[b * 3 + 1], bz = model.positions[b * 3 + 2];
          const cx = model.positions[c * 3], cy = model.positions[c * 3 + 1], cz = model.positions[c * 3 + 2];
          const ux = bx - ax, uy = by - ay, uz = bz - az;
          const vx = cx - ax, vy = cy - ay, vz = cz - az;
          let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
          const l = Math.hypot(nx, ny, nz) || 1;
          const n = [nx / l, ny / l, nz / l];
          add(a, b, n); add(b, c, n); add(c, a, n);
        }
        p.lallStart = all.length;
        p.lfeatStart = feat.length;
        for (const e of map.values()) {
          all.push(e.a, e.b);
          const cord = p.kind === 'cord';
          const boundary = e.n.length === 1;
          const sharp = e.n.length >= 2 && dot3(e.n[0], e.n[1]) < 0.94;
          if (cord || boundary || sharp) feat.push(e.a, e.b);
        }
        p.lallCount = all.length - p.lallStart;
        p.lfeatCount = feat.length - p.lfeatStart;
      }
      return { all: new Uint32Array(all), feat: new Uint32Array(feat) };
    }

    function Spine3DWeb(props) {
      const { pin, setPin, ctl, openPage, locate, doSpine, stop } = props;
      const canvasRef = useRef(null);
      const cleanupRef = useRef(null);
      const camRef = useRef({ yaw: 0.15, pitch: 0.05, dist: 3.7 });
      const dragRef = useRef(null);
      const selRef = useRef('T1');
      const flashRef = useRef(0);
      const [sel, setSel] = useState('T1');
      const [status, setStatus] = useState('loading');
      const [err, setErr] = useState('');
      const [log, setLog] = useState([]);
      useEffect(() => { selRef.current = sel; }, [sel]);

      useEffect(() => {
        let disposed = false;
        const canvas = canvasRef.current;
        if (!canvas) return undefined;
        fetch('/dsh-spine/api/model', { cache: 'force-cache' })
          .then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
          .then((buf) => {
            if (disposed) return;
            const model = parseSpineBin(buf);
            const edges = buildEdges(model);
            const gl = canvas.getContext('webgl2', { antialias: true }) || canvas.getContext('webgl', { antialias: true });
            if (!gl) throw new Error('这个环境没有 WebGL');
            const is2 = typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext;
            if (!is2 && !gl.getExtension('OES_element_index_uint')) throw new Error('WebGL 不支持 32 位索引');
            const vs = `attribute vec3 aPos;attribute vec3 aNor;uniform mat4 uMVP;varying vec3 vN;void main(){vN=aNor;gl_Position=uMVP*vec4(aPos,1.0);}`;
            const fs = `precision mediump float;varying vec3 vN;uniform vec3 uColor;uniform float uFlash;void main(){vec3 n=normalize(vN);float d=max(dot(n,normalize(vec3(0.35,0.8,0.55))),0.0);vec3 c=uColor*(0.32+0.78*d);c=mix(c,vec3(0.55,1.0,1.0),uFlash);gl_FragColor=vec4(c,1.0);}`;
            const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
            const prog = gl.createProgram();
            gl.attachShader(prog, sh(gl.VERTEX_SHADER, vs));
            gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, fs));
            gl.linkProgram(prog);
            if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
            gl.useProgram(prog);
            const aPos = gl.getAttribLocation(prog, 'aPos');
            const aNor = gl.getAttribLocation(prog, 'aNor');
            const uMVP = gl.getUniformLocation(prog, 'uMVP');
            const uColor = gl.getUniformLocation(prog, 'uColor');
            const uFlash = gl.getUniformLocation(prog, 'uFlash');
            const vb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, vb); gl.bufferData(gl.ARRAY_BUFFER, model.positions, gl.STATIC_DRAW);
            const nb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, nb); gl.bufferData(gl.ARRAY_BUFFER, model.normals, gl.STATIC_DRAW);
            const ib = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, model.indices, gl.STATIC_DRAW);
            gl.bindBuffer(gl.ARRAY_BUFFER, vb); gl.enableVertexAttribArray(aPos); gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);
            gl.bindBuffer(gl.ARRAY_BUFFER, nb); gl.enableVertexAttribArray(aNor); gl.vertexAttribPointer(aNor, 3, gl.FLOAT, false, 0, 0);
            const lvs = 'attribute vec3 aPos;uniform mat4 uMVP;void main(){gl_Position=uMVP*vec4(aPos,1.0);}';
            const lfs = 'precision mediump float;uniform vec3 uColor;uniform float uAlpha;void main(){gl_FragColor=vec4(uColor,uAlpha);}';
            const lprog = gl.createProgram();
            gl.attachShader(lprog, sh(gl.VERTEX_SHADER, lvs));
            gl.attachShader(lprog, sh(gl.FRAGMENT_SHADER, lfs));
            gl.linkProgram(lprog);
            if (!gl.getProgramParameter(lprog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(lprog));
            const lPos = gl.getAttribLocation(lprog, 'aPos');
            const lMVP = gl.getUniformLocation(lprog, 'uMVP');
            const lColor = gl.getUniformLocation(lprog, 'uColor');
            const lAlpha = gl.getUniformLocation(lprog, 'uAlpha');
            gl.useProgram(lprog);
            gl.bindBuffer(gl.ARRAY_BUFFER, vb); gl.enableVertexAttribArray(lPos); gl.vertexAttribPointer(lPos, 3, gl.FLOAT, false, 0, 0);
            const lallBuf = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lallBuf); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, edges.all, gl.STATIC_DRAW);
            const lfeatBuf = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lfeatBuf); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, edges.feat, gl.STATIC_DRAW);
            gl.useProgram(prog);
            gl.enable(gl.DEPTH_TEST);
            gl.clearColor(0.008, 0.014, 0.024, 1);

            const resize = () => {
              const dpr = Math.min(2, (typeof devicePixelRatio !== 'undefined' ? devicePixelRatio : 1) || 1);
              const w = Math.max(1, Math.round(canvas.clientWidth * dpr));
              const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
              if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
            };
            const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null;
            if (ro) ro.observe(canvas.parentElement || canvas);
            window.addEventListener('resize', resize);
            resize();

            let raf = 0;
            const render = () => {
              if (disposed) return;
              resize();
              gl.viewport(0, 0, canvas.width, canvas.height);
              gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
              if (!dragRef.current) camRef.current.yaw += 0.0016;
              const cam = camRef.current;
              const cp = Math.cos(cam.pitch);
              const eye = [cam.dist * Math.sin(cam.yaw) * cp, cam.dist * Math.sin(cam.pitch), cam.dist * Math.cos(cam.yaw) * cp];
              const proj = m4Perspective(45 * Math.PI / 180, canvas.width / Math.max(1, canvas.height), 0.1, 100);
              const view = m4LookAt(eye, [0, 0, 0], [0, 1, 0]);
              const mvp = m4Mul(proj, view);
              const flash = performance.now() < flashRef.current ? 1 : 0;
              gl.useProgram(prog);
              gl.uniformMatrix4fv(uMVP, false, mvp);
              gl.disable(gl.BLEND);
              gl.enable(gl.POLYGON_OFFSET_FILL);
              gl.polygonOffset(1, 1);
              gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
              for (const p of model.parts) {
                const on = p.id === selRef.current;
                gl.uniform3fv(uColor, on ? [0.035, 0.02, 0.04] : [0.012, 0.02, 0.03]);
                gl.uniform1f(uFlash, 0);
                gl.drawElements(gl.TRIANGLES, p.icount, gl.UNSIGNED_INT, p.istart * 4);
              }
              gl.disable(gl.POLYGON_OFFSET_FILL);
              gl.useProgram(lprog);
              gl.uniformMatrix4fv(lMVP, false, mvp);
              gl.enable(gl.BLEND);
              gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
              gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lallBuf);
              for (const p of model.parts) {
                const on = p.id === selRef.current;
                gl.uniform3fv(lColor, on ? [0.9, 0.3, 0.55] : [0.16, 0.5, 0.6]);
                gl.uniform1f(lAlpha, on ? 0.3 : 0.13);
                gl.drawElements(gl.LINES, p.lallCount, gl.UNSIGNED_INT, p.lallStart * 4);
              }
              gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lfeatBuf);
              for (const p of model.parts) {
                const on = p.id === selRef.current;
                gl.uniform3fv(lColor, on ? [1, 0.35, 0.62] : (p.kind === 'cord' ? [0.3, 1, 1] : [0.4, 0.9, 1]));
                gl.uniform1f(lAlpha, on ? 1 : 0.82);
                gl.drawElements(gl.LINES, p.lfeatCount, gl.UNSIGNED_INT, p.lfeatStart * 4);
              }
              gl.disable(gl.BLEND);
              raf = requestAnimationFrame(render);
            };
            const pick = (clientX, clientY) => {
              const rect = canvas.getBoundingClientRect();
              const nx = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
              const ny = 1 - ((clientY - rect.top) / Math.max(1, rect.height)) * 2;
              const cam = camRef.current;
              const cp2 = Math.cos(cam.pitch);
              const eye = [cam.dist * Math.sin(cam.yaw) * cp2, cam.dist * Math.sin(cam.pitch), cam.dist * Math.cos(cam.yaw) * cp2];
              const fwd = norm3([-eye[0], -eye[1], -eye[2]]);
              const right = norm3(cross3(fwd, [0, 1, 0]));
              const upv = cross3(right, fwd);
              const tan = Math.tan(45 * Math.PI / 360);
              const aspect = rect.width / Math.max(1, rect.height);
              const dir = norm3([
                fwd[0] + right[0] * nx * tan * aspect + upv[0] * ny * tan,
                fwd[1] + right[1] * nx * tan * aspect + upv[1] * ny * tan,
                fwd[2] + right[2] * nx * tan * aspect + upv[2] * ny * tan,
              ]);
              let best = null, bestT = 1e9;
              for (const p of model.parts) {
                if (!rayBox(eye, dir, p.min, p.max)) continue;
                for (let i = p.istart; i < p.istart + p.icount; i += 3) {
                  const ia = model.indices[i] * 3, ib2 = model.indices[i + 1] * 3, ic = model.indices[i + 2] * 3;
                  const t = rayTri(eye, dir,
                    [model.positions[ia], model.positions[ia + 1], model.positions[ia + 2]],
                    [model.positions[ib2], model.positions[ib2 + 1], model.positions[ib2 + 2]],
                    [model.positions[ic], model.positions[ic + 1], model.positions[ic + 2]]);
                  if (t > 0 && t < bestT) { bestT = t; best = p.id; }
                }
              }
              if (best) {
                setSel(best); selRef.current = best; flashRef.current = performance.now() + 700;
                const a = ANAT_ACTION[best];
                if (a && a.stage) setPin(a.stage);
              }
            };
            const onDown = (e) => { dragRef.current = { x: e.clientX, y: e.clientY, moved: 0 }; try { canvas.setPointerCapture(e.pointerId); } catch (err2) {} };
            const onMove = (e) => {
              const d = dragRef.current; if (!d) return;
              const dx = e.clientX - d.x, dy = e.clientY - d.y;
              d.x = e.clientX; d.y = e.clientY; d.moved += Math.abs(dx) + Math.abs(dy);
              camRef.current.yaw += dx * 0.008;
              camRef.current.pitch = Math.max(-1.25, Math.min(1.25, camRef.current.pitch + dy * 0.006));
            };
            const onUp = (e) => {
              const d = dragRef.current; dragRef.current = null;
              if (d && d.moved < 6) pick(e.clientX, e.clientY);
            };
            const onWheel = (e) => {
              e.preventDefault();
              camRef.current.dist = Math.max(2.4, Math.min(8, camRef.current.dist + e.deltaY * 0.0015));
            };
            canvas.addEventListener('pointerdown', onDown);
            canvas.addEventListener('pointermove', onMove);
            canvas.addEventListener('pointerup', onUp);
            canvas.addEventListener('pointercancel', onUp);
            canvas.addEventListener('wheel', onWheel, { passive: false });
            render();
            setStatus('ready');
            cleanupRef.current = () => {
              cancelAnimationFrame(raf);
              canvas.removeEventListener('pointerdown', onDown);
              canvas.removeEventListener('pointermove', onMove);
              canvas.removeEventListener('pointerup', onUp);
              canvas.removeEventListener('pointercancel', onUp);
              canvas.removeEventListener('wheel', onWheel);
              window.removeEventListener('resize', resize);
              if (ro) ro.disconnect();
              gl.deleteBuffer(vb); gl.deleteBuffer(nb); gl.deleteBuffer(ib);
              gl.deleteBuffer(lallBuf); gl.deleteBuffer(lfeatBuf);
              gl.deleteProgram(prog); gl.deleteProgram(lprog);
            };
          })
          .catch((e) => { if (!disposed) { setErr(String(e && e.message || e)); setStatus('error'); } });
        return () => { disposed = true; if (cleanupRef.current) cleanupRef.current(); };
      }, []);

      const action = ANAT_ACTION[sel] || null;
      const region = anatRegion(sel);
      const stimulate = () => {
        flashRef.current = performance.now() + 1000;
        setLog((prev) => [sel + ' 刺激', ...prev].slice(0, 3));
        ctl.say('已施加模拟刺激：' + sel + '（不触发真实动作）');
      };
      const runAction = () => {
        if (!action) return ctl.say('该节段没有关联作用');
        if (action.stage) setPin(action.stage);
        ctl.say('执行关联作用：' + action.name + ' · ' + action.label);
        if (sel === 'C5') locate('input_box');
        else if (sel === 'T1') doSpine('gate', {}, '查让位闸', { readonly: true });
        else if (sel === 'T5') openPage('live');
        else if (sel === 'T9') openPage('timeline');
        else if (sel === 'L2') openPage('elements');
      };
      return h('div', null,
        h('div', { className: 'ns-webgl-wrap' },
          h('canvas', { ref: canvasRef, className: 'ns-webgl' }),
          status !== 'ready' ? h('div', { className: 'ns-webgl-msg' }, status === 'loading' ? '加载真实网格…' : ('3D 加载失败：' + err)) : null,
          h('span', { className: 'ns-webgl-hint' }, '拖拽旋转 · 滚轮缩放 · 点部件选中')),
        h('div', { className: 'ns-anat-actions ns-webgl-actions' },
          h('div', { className: 'ns-anat-sel' }, '选中：', h('b', null, sel), ' · ' + region + ' · ' + (sel === 'Cord' ? '脊髓' : sel === 'S' ? '骶骨' : '椎体')),
          h('div', { className: 'ns-anat-do' }, action ? ('关联：' + action.name + ' · ' + action.label) : '该节段没有关联动作；可模拟刺激或看记录。'),
          h('div', { className: 'ns-row' },
            h(Btn, { size: 'sm', onClick: stimulate }, '刺激（模拟）'),
            h(Btn, { size: 'sm', kind: action ? 'pri' : '', disabled: !action, onClick: runAction }, action ? '执行：' + action.label : '无关联作用'),
            h(Btn, { size: 'sm', onClick: () => openPage('timeline') }, '看记录')),
          h('div', { className: 'ns-anat-log' }, '刺激记录：' + (log.length ? log.join(' · ') : '—')),
          h('div', { className: 'ns-dim', style: { fontSize: 8, marginTop: 3 } }, '真实网格：BodyParts3D 4.3 · 26 parts · CC BY-SA 2.1 Japan (DBCLS)')));
    }

    // 单屏手术台：页面变成可放大的实时屏
    function Tile(props) {
      return h('section', { className: 'ns-tile', onClick: props.onClick, title: props.title + ' · 点击放大' },
        h('div', { className: 'ns-tile-hd' },
          h(Glyph, { kind: props.glyph, size: 12 }),
          h('b', null, props.title),
          h('span', null, props.sub),
          h('span', { className: 'r' }, '放大 ↗')),
        h('div', { className: 'ns-tile-bd' }, props.children));
    }

    function p50Of(traces) {
      const arr = (traces || []).map((t) => Number(t.ms) || 0).sort((a, b) => a - b);
      if (!arr.length) return 0;
      return arr[Math.floor(arr.length / 2)];
    }

    function DockChip(props) {
      return h('button', { type: 'button', className: 'ns-chip', onClick: props.onClick, title: props.label + ' · 打开' },
        h(Glyph, { kind: props.glyph, size: 12 }),
        h('span', { className: 'ns-chip-l' }, props.label),
        h('b', null, props.value));
    }

    // ===================== 0.3 工程图纸层 =====================
    // 图纸语言：图框 + 三视图（正位/侧位/俯位三投影）+ 零件表 BOM + 引线标注 + 标题栏。
    // 三视图 = 正交相机 + 消隐填充（每条边都不糊成噪点），几何全部来自真网格 spine.bin。

    const DRAW_CSS = `
.nw-root{--bg:#04050a;--bg2:#06080e;--panel:rgba(6,8,14,.9);--line:rgba(233,241,247,.14);--hair:rgba(233,241,247,.24);
  --ink:#e9f1f7;--dim:rgba(233,241,247,.56);--cy:#7fe3ff;--gn:#59e08f;--mg:#ff3d8b;--vi:#b9a6ff;--am:#ffc857;--rd:#ff6b7d;
  --nw-edge:rgba(233,241,247,.34);--nw-faint:rgba(233,241,247,.10);--nw-mg:#ff3d8b;
  position:relative;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden;color:var(--ink);
  font-family:ui-monospace,"Cascadia Mono",Consolas,Menlo,monospace;font-size:10px;
  background:radial-gradient(1200px 700px at 50% -30%,rgba(255,61,139,.06),transparent 62%),linear-gradient(180deg,#04050a,#030407);}
.nw-sheet{flex:1;min-height:0;min-width:0;overflow:hidden;display:grid;grid-template-columns:minmax(0,1fr);grid-template-rows:auto auto auto minmax(0,1fr) auto;margin:7px;
  border:1px solid rgba(233,241,247,.22);position:relative;
  box-shadow:inset 0 0 0 3px #04050a,inset 0 0 0 4px rgba(233,241,247,.07),0 0 0 1px rgba(0,0,0,.7),0 0 34px rgba(0,0,0,.65);
  background:linear-gradient(180deg,#070a11,#05070c);}
.nw-corner{position:absolute;font-size:7px;color:rgba(233,241,247,.30);letter-spacing:.16em;pointer-events:none;z-index:3}
.nw-corner.tl{left:5px;top:3px}.nw-corner.tr{right:5px;top:3px}.nw-corner.bl{left:5px;bottom:3px}.nw-corner.br{right:5px;bottom:3px}
.nw-bar{display:flex;align-items:center;gap:5px;padding:4px 7px;flex-wrap:wrap;min-width:0;overflow:hidden;border-bottom:1px solid rgba(233,241,247,.14);background:rgba(3,4,8,.9)}
.nw-brand{display:flex;flex-direction:column;line-height:1.12;margin-right:3px;padding-right:6px;border-right:1px solid rgba(233,241,247,.12)}
.nw-brand b{font-size:11px;letter-spacing:.16em;font-weight:700}
.nw-brand span{font-size:6.5px;color:var(--dim);letter-spacing:.22em}
.nw-kv{display:flex;flex-direction:column;line-height:1.3;padding:0 10px;border-left:1px solid rgba(233,241,247,.09)}
.nw-kv:first-of-type{border-left:0}
.nw-kv span{font-size:6.5px;color:var(--dim);letter-spacing:.16em}
.nw-kv b{font-size:11px;font-weight:600;letter-spacing:.04em}
.nw-btn{border:1px solid rgba(233,241,247,.24);background:rgba(6,8,14,.9);color:var(--ink);font:inherit;font-size:8.5px;
  letter-spacing:.08em;padding:3px 7px;cursor:pointer;border-radius:1px;line-height:1.2}
.nw-btn:hover{border-color:var(--mg);color:#fff}
.nw-btn:disabled{opacity:.38;cursor:not-allowed}
.nw-arm{border-color:rgba(255,61,139,.5);color:#ff9bc4}
.nw-arm.on{background:var(--mg);border-color:var(--mg);color:#fff;font-weight:700;box-shadow:0 0 12px rgba(255,61,139,.55)}
.nw-stop{border-color:rgba(255,107,125,.55);color:#ffb3bc}
.nw-stop.on{background:#ff3b52;border-color:#ff3b52;color:#fff;font-weight:700;box-shadow:0 0 12px rgba(255,59,82,.6)}
.nw-clock{margin-left:auto;font-size:8.5px;color:var(--dim);letter-spacing:.12em;font-variant-numeric:tabular-nums}
.nw-meta{display:flex;align-items:center;gap:10px;padding:2px 7px;font-size:7.5px;color:var(--dim);letter-spacing:.1em;
  border-bottom:1px solid rgba(233,241,247,.10);background:rgba(5,7,12,.9);flex-wrap:wrap}
.nw-meta b{color:var(--ink);font-weight:600}
.nw-meta .r{margin-left:auto;display:flex;align-items:center;gap:5px}
.nw-in{background:rgba(4,6,10,.95);border:1px solid rgba(233,241,247,.18);color:var(--ink);font:inherit;font-size:8px;
  padding:1px 4px;width:104px;border-radius:1px}
.nw-diag{display:flex;align-items:stretch;min-height:0;overflow:hidden;background:#06080e;border-bottom:1px solid rgba(233,241,247,.14)}
.nw-diag-h{flex:0 0 auto;width:74px;display:flex;flex-direction:column;justify-content:center;padding:0 9px;border-right:1px solid rgba(233,241,247,.10);background:rgba(255,61,139,.07)}
.nw-diag-h b{font-size:8px;letter-spacing:.16em;color:var(--mg)}
.nw-diag-h s{font-size:6.5px;color:var(--dim);letter-spacing:.12em;text-decoration:none}
.nw-diag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-content:center;gap:3px 16px;padding:6px 12px}
.nw-dg{display:flex;align-items:baseline;gap:5px;white-space:nowrap}
.nw-dg span{font-size:6.5px;color:var(--dim);letter-spacing:.1em}
.nw-dg b{font-size:11px;font-weight:600;letter-spacing:.02em}
.nw-dg.ok b{color:#59e08f}
.nw-dg.mg b{color:var(--mg)}
.nw-dg i.bar{display:inline-block;width:38px;height:3px;background:rgba(233,241,247,.12);position:relative;top:-1px}
.nw-dg i.bar u{display:block;height:100%;background:#9fe8c4;text-decoration:none}
.nw-dg.mg i.bar u{background:var(--mg)}
.nw-diag-r{flex:0 0 auto;display:flex;align-items:center;gap:14px;padding:0 14px;border-left:1px solid rgba(233,241,247,.10)}
.nw-diag-r .nw-lnk{font-size:7px;letter-spacing:.08em}
.nw-sheet.narrow .nw-diag-h{width:52px;padding:0 6px}
.nw-sheet.narrow .nw-diag-b{gap:2px 10px;padding:5px 8px}
.nw-sheet.narrow .nw-dg.hide{display:none}
.nw-sheet.narrow .nw-diag{flex-wrap:wrap}
.nw-sheet.narrow .nw-diag-r{flex:1 1 100%;gap:10px;padding:3px 8px;border-left:0;border-top:1px solid rgba(233,241,247,.10);justify-content:flex-start}
.nw-body{position:relative;display:grid;gap:1px;min-height:0;padding:1px;background:rgba(233,241,247,.10);
  grid-auto-flow:row;}
.nw-body.zoom>.nw-cell{display:none}
.nw-body.zoom>.nw-footwrap{display:none}
.nw-body.zoom>.zoom-on{display:flex}
  .nw-body.scrolly{overflow-y:auto;overflow-x:hidden}
.nw-cell{position:relative;min-width:0;min-height:0;display:flex;flex-direction:column;overflow:hidden;background:#06080e;
  background-image:radial-gradient(rgba(233,241,247,.05) .5px,transparent .5px);background-size:11px 11px}
.nw-cap{display:flex;align-items:center;gap:7px;padding:3px 7px;flex:0 0 auto;border-bottom:1px solid rgba(233,241,247,.09);
  background:rgba(4,5,9,.92);font-size:7px;letter-spacing:.14em;color:var(--dim);text-transform:uppercase}
.nw-cap .idx{color:var(--mg);font-weight:700;letter-spacing:.1em}
.nw-cap b{color:var(--ink);font-weight:600;letter-spacing:.1em}
.nw-cap .r{margin-left:auto;display:flex;align-items:center;gap:4px}
.nw-verbrow{display:flex;align-items:center;gap:5px;flex-wrap:wrap;padding:5px 7px;margin:6px 0 8px;border:1px solid rgba(233,241,247,.12);background:rgba(6,8,14,.6)}
.nw-verbrow .cap{font-size:7px;color:var(--dim);letter-spacing:.18em}
.nw-verbrow .hint{margin-left:auto;font-size:7px;color:var(--dim);letter-spacing:.06em}
.nw-zoom{border:1px solid rgba(233,241,247,.18);background:transparent;color:var(--dim);font:inherit;font-size:7px;
  padding:0 3px;cursor:pointer;border-radius:1px;line-height:1.5}
.nw-zoom:hover{color:var(--mg);border-color:var(--mg)}
.nw-cv{flex:1;min-height:0;position:relative;display:block;overflow:hidden}
.nw-cv canvas{position:absolute;inset:0;width:100%;height:100%;display:block;touch-action:none}
.nw-ov{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.nw-lead{stroke:var(--mg);stroke-width:.7;fill:none;stroke-dasharray:2 2;vector-effect:non-scaling-stroke}
.nw-dot{fill:var(--mg)}
.nw-lbl{position:absolute;right:7px;top:5px;max-width:54%;text-align:right;pointer-events:none;line-height:1.35;
  padding:2px 4px 3px;background:rgba(4,5,10,.82);border-right:1px solid rgba(255,61,139,.45);z-index:3}
.nw-lbl b{display:block;font-size:9px;letter-spacing:.06em;font-weight:600}
.nw-lbl i{display:block;font-style:normal;font-size:7px;color:var(--mg);letter-spacing:.12em}
.nw-lbl s{display:block;text-decoration:none;font-size:7px;color:var(--dim);letter-spacing:.1em}
.nw-lbl .fn2{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;color:rgba(233,241,247,.52);font-size:6.5px;letter-spacing:.01em;line-height:1.42;max-width:152px;margin:1px 0 0 auto;text-align:right}
.nw-lbl .fn{color:rgba(233,241,247,.62);font-size:6.5px;letter-spacing:.02em;max-width:150px;margin-left:auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nw-gridl{stroke:rgba(233,241,247,.05);stroke-width:.5;vector-effect:non-scaling-stroke}
.nw-gridl2{stroke:rgba(233,241,247,.11);stroke-width:.5;vector-effect:non-scaling-stroke;stroke-dasharray:2 4}
.nw-ruler{stroke:rgba(233,241,247,.20);stroke-width:.5;vector-effect:non-scaling-stroke}
.nw-rulerl{fill:rgba(233,241,247,.42);font-size:6px;letter-spacing:.1em;font-family:inherit}
.nw-scalebar{position:absolute;left:7px;bottom:6px;display:flex;align-items:center;gap:4px;font-size:7px;color:var(--dim);letter-spacing:.12em;pointer-events:none}
.nw-scalebar i{display:block;height:4px;width:44px;border:1px solid rgba(233,241,247,.35);border-top:0}
.nw-zoomctl{position:absolute;right:6px;bottom:5px;display:flex;align-items:center;gap:2px;font-size:7px;color:var(--dim);letter-spacing:.08em;z-index:2}
.nw-zoomctl button{border:1px solid rgba(233,241,247,.22);background:rgba(4,6,10,.9);color:var(--dim);font:inherit;
  font-size:9px;line-height:1;width:15px;height:14px;cursor:pointer;padding:0;border-radius:1px}
.nw-zoomctl button:hover{color:var(--mg);border-color:var(--mg)}
.nw-zoomctl button.rst{width:auto;padding:0 3px;font-size:6.5px;letter-spacing:.08em}
.nw-zoomctl span{min-width:30px;text-align:center;font-variant-numeric:tabular-nums}
.nw-gt{position:relative;background:transparent}
.nw-gt::after{content:'';position:absolute;background:rgba(233,241,247,.13)}
.nw-gt.v{cursor:col-resize}
.nw-gt.v::after{left:50%;top:0;bottom:0;width:1px;margin-left:-.5px}
.nw-gt.h{cursor:row-resize}
.nw-gt.h::after{top:50%;left:0;right:0;height:1px;margin-top:-.5px}
.nw-gt:hover::after{background:rgba(255,61,139,.68)}
.nw-presets{display:flex;align-items:center;gap:3px}
.nw-presets button{border:1px solid rgba(233,241,247,.2);background:transparent;color:var(--dim);font:inherit;
  font-size:6.5px;letter-spacing:.08em;padding:0 4px;line-height:1.5;cursor:pointer;border-radius:1px}
.nw-presets button:hover,.nw-presets button.on{color:var(--mg);border-color:var(--mg)}
.nw-rulerbox{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.nw-tick{position:absolute;height:1px;width:7px;background:rgba(233,241,247,.20)}
.nw-tick.k{width:12px;background:rgba(255,61,139,.50)}
.nw-ticklbl{position:absolute;font-size:6.5px;line-height:1;color:rgba(233,241,247,.56);letter-spacing:.06em;transform:translateY(-50%)}
.nw-ticklbl.k{color:rgba(255,61,139,.82);font-size:7px}
.nw-footwrap{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,.78fr);gap:1px;min-height:0;background:rgba(233,241,247,.10)}
.nw-bomtap{min-width:0;min-height:0;overflow:hidden;background:#06080e;display:flex;flex-direction:column}
.nw-bom{width:100%;border-collapse:collapse;font-size:9px;line-height:1.3}
.nw-bom th{position:sticky;top:0;background:#070a11;text-align:left;font-weight:600;color:var(--dim);font-size:7.5px;padding:3px 6px;
  letter-spacing:.14em;padding:1px 4px;border-bottom:1px solid rgba(233,241,247,.16)}
.nw-bom td{padding:3px 6px;border-bottom:1px solid rgba(233,241,247,.05);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nw-bom tr{cursor:pointer}
.nw-bom tbody tr:hover td{background:rgba(255,61,139,.07)}
.nw-bom tbody tr.on td{background:rgba(255,61,139,.15);color:#fff}
.nw-bom .pid{color:var(--mg);font-weight:700;letter-spacing:.04em}
.nw-bom .pk{color:var(--dim);font-size:7.5px}
.nw-bom .pc{text-align:right;color:var(--dim);font-variant-numeric:tabular-nums}
.nw-bom tr.on .pc{color:var(--mg)}
.nw-readgrid{flex:1;min-width:0;min-height:0;display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:minmax(0,1fr);gap:1px;background:rgba(233,241,247,.10);overflow:hidden}
.nw-readcell{background:#06080e;padding:4px 8px;display:flex;flex-direction:column;justify-content:center;gap:0;min-width:0;cursor:pointer;overflow:hidden}
.nw-readcell:hover{box-shadow:inset 0 0 0 1px rgba(255,61,139,.38)}
.nw-readcell span{font-size:7px;color:var(--dim);letter-spacing:.12em;white-space:nowrap;overflow:hidden}
.nw-readcell b{font-size:13px;font-weight:600;letter-spacing:.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nw-readcell b.mg{color:var(--mg)}
.nw-title{display:flex;align-items:stretch;border-top:1px solid rgba(233,241,247,.20);background:#05070c;font-size:7px;flex:0 0 auto}
.nw-title>div{min-width:0;padding:2px 7px;border-right:1px solid rgba(233,241,247,.10);display:flex;flex-direction:column;justify-content:center;gap:0;min-width:0}
.nw-title span{font-size:5.5px;color:rgba(233,241,247,.40);letter-spacing:.18em}
.nw-title b{font-size:8px;font-weight:600;letter-spacing:.04em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nw-title .grow{flex:1}
.nw-readwrap{min-width:0;min-height:0;display:flex;flex-direction:column;overflow:hidden}
.ns-foot{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:flex;gap:10px;padding:3px 10px;border-top:1px solid rgba(233,241,247,.12)}
.ns-expand-bd{padding:10px 12px}\n.nw-seg{display:flex;align-items:center;gap:7px;padding:3px 8px;border-bottom:1px solid rgba(233,241,247,.10);
  background:rgba(6,8,14,.92);font-size:8px;color:var(--dim);letter-spacing:.06em;flex-wrap:wrap;flex:0 0 auto}
.nw-seg .sid{color:var(--mg);font-weight:700;letter-spacing:.1em}
.nw-seg b{color:var(--ink);font-size:9px;font-weight:600}
.nw-seg .fn{color:rgba(233,241,247,.60)}
.nw-seg .r{margin-left:auto;display:flex;gap:4px;align-items:center;flex-wrap:wrap}
.nw-hdrx{display:flex;flex-direction:column;min-width:0;min-height:0}
.nw-hdrx>.nw-note{margin:3px 8px}
.nw-root .nw-lnk{cursor:pointer;color:var(--mg);letter-spacing:.06em;font-size:6.5px}
  .nw-root .nw-lnk:hover{color:var(--ink)}
  .nw-logs{flex:1;min-height:0;overflow:auto;font-family:ui-monospace,Consolas,monospace;font-size:7.5px;line-height:1.75;color:rgba(233,241,247,.62);padding:6px 8px}
  .nw-logs .ln{white-space:pre-wrap;word-break:break-all;padding:0 2px}
  .nw-logs .ln:hover{background:rgba(233,241,247,.05)}
  .nw-page{display:flex;flex-direction:column;height:100%;min-height:0;background:#06080e}
.nw-page-hd{display:flex;align-items:center;gap:7px;padding:4px 8px;border-bottom:1px solid rgba(233,241,247,.16);
  background:rgba(4,5,9,.9);font-size:8px;letter-spacing:.12em;color:var(--dim);flex:0 0 auto}
.nw-page-hd b{font-size:11px;color:var(--ink);letter-spacing:.1em;font-weight:600}
.nw-page-hd .idx{color:var(--mg);font-weight:700}
.nw-page-hd .r{margin-left:auto;display:flex;gap:5px;align-items:center}
.nw-page-bd{flex:1;min-height:0;overflow:auto;padding:6px 8px}
  .nw-dx{flex:1;min-height:0;overflow:hidden;padding:4px 8px;display:flex;flex-direction:row;gap:7px}
  .nw-dx-head{display:flex;align-items:baseline;gap:6px;padding-bottom:3px;border-bottom:1px solid rgba(233,241,247,.12)}
  .nw-dx-head b{font-size:11px;color:#e9f1f7;letter-spacing:.03em}
  .nw-dx-head span{font-size:6px;color:var(--dim);letter-spacing:.1em}
  .nw-dx-head .r{margin-left:auto;font-size:6.4px;color:#59e08f}
  .nw-dx-head .r.mg{color:#ff3d8b}
  .nw-dx-left{flex:1;min-width:0;display:flex;flex-direction:column;overflow:auto;gap:4px}
.nw-dx-code{width:37%;min-width:88px;max-width:200px;border-left:1px solid rgba(233,241,247,.14);padding:2px 0 0 7px;font-size:5.6px;color:rgba(233,241,247,.66);line-height:1.55;overflow:auto}
.nw-dcx-t{font-size:5.6px;letter-spacing:.14em;color:rgba(255,61,139,.85);margin-bottom:2px}
.nw-dcx-k{white-space:nowrap}
.nw-dcx-k b{color:#e9f1f7;font-size:7.4px}
.nw-dcx-k.dim{color:rgba(233,241,247,.4);margin-bottom:3px}
.nw-dcx-layers{margin-top:2px}
.nw-dcx-layers>div{display:flex;justify-content:space-between;gap:4px;white-space:nowrap}
.nw-dcx-layers b{color:rgba(159,232,196,.95);font-weight:600}
.nw-dcx-top{margin-top:4px;border-top:1px solid rgba(233,241,247,.10);padding-top:3px}
.nw-dcx-top>div{display:flex;justify-content:space-between;gap:4px;white-space:nowrap;overflow:hidden}
.nw-dcx-top i{color:rgba(233,241,247,.42);font-style:normal}
.nw-dcx-g{margin-top:3px}
.nw-dcx-gl{font-size:5.2px;color:rgba(233,241,247,.42);letter-spacing:.1em;display:flex;gap:4px;align-items:baseline}
.nw-dcx-gl b{color:rgba(159,232,196,.9);font-weight:600}
.nw-hfm{display:flex;justify-content:space-between;gap:4px;font-size:5.4px;color:rgba(233,241,247,.72);white-space:nowrap;overflow:hidden;line-height:1.5}
.nw-hfm span{overflow:hidden;text-overflow:ellipsis}
.nw-hfm i{color:rgba(233,241,247,.34);font-style:normal;flex:0 0 auto}
.nw-dcx-more{margin-top:4px;background:transparent;border:0;padding:0;color:var(--mg);font:inherit;font-size:5.8px;cursor:pointer;letter-spacing:.06em}
.nw-dx-grid{display:flex;flex-direction:column;gap:2px}
  .nw-dx-row{display:flex;align-items:baseline;gap:5px;white-space:nowrap;overflow:hidden}
  .nw-dx-row .k{width:10px;font-size:6px;color:var(--dim);letter-spacing:.08em}
  .nw-dx-row .nm{font-size:6.6px;color:rgba(233,241,247,.92)}
  .nw-dx-row .dsc{font-size:5.8px;color:rgba(233,241,247,.45);overflow:hidden;text-overflow:ellipsis}
  .nw-dot{width:4px;height:4px;border-radius:50%;background:#59e08f;display:inline-block;flex:0 0 auto}
  .nw-dot.mg{background:#ff3d8b}
  .nw-dot.off{background:rgba(233,241,247,.22)}
  .nw-dx-meta{display:flex;flex-direction:column;gap:1px;font-size:6px;color:rgba(233,241,247,.62);padding-top:3px;border-top:1px solid rgba(233,241,247,.10)}
  .nw-dx-meta b{color:#e9f1f7;font-weight:600}
  .nw-dx-meta b.mg{color:#ff3d8b}
  .nw-dx-foot{font-size:5.8px;color:rgba(233,241,247,.42);margin-top:auto}
.nw-dgbd{flex:1;min-height:0;overflow:auto;padding:6px 9px;display:flex;flex-direction:column;gap:3px}
.nw-dgrow{display:flex;align-items:baseline;gap:7px;white-space:nowrap}
.nw-dgrow span{font-size:6px;color:var(--dim);letter-spacing:.12em;min-width:34px}
.nw-dgrow b{font-size:12px;font-weight:600}
.nw-dgrow.ok b{color:#59e08f}
.nw-dgrow.mg b{color:var(--mg)}
.nw-dgrow i.bar{flex:1;min-width:20px;height:4px;background:rgba(233,241,247,.12);display:block}
.nw-dgrow i.bar u{display:block;height:100%;background:#9fe8c4}
.nw-dgrow.mg i.bar u{background:var(--mg)}
.nw-hits{margin:0 0 10px}
  .nw-hits svg{display:block;width:100%;height:min(42vh,400px);background:#070a11;border:1px solid rgba(233,241,247,.12)}
  .nw-impwrap{flex:1;min-height:0;overflow:auto;padding:2px 0}
  .nw-impsvg{display:block;width:100%;height:auto}
  .nw-imp-list{padding:1px 2px;color:rgba(233,241,247,.78)}
  .nw-imp-root{font-size:6.6px;color:var(--mg);letter-spacing:.04em;margin-bottom:2px}
  .nw-imp-g{margin:0 0 3px 6px;padding-left:5px;border-left:1px solid rgba(233,241,247,.18)}
  .nw-imp-gn{font-size:6.2px;color:#e9f1f7;letter-spacing:.03em}
  .nw-imp-i{font-size:5.8px;color:rgba(233,241,247,.62);line-height:1.5;padding-left:4px;cursor:pointer}
.nw-imp-i:hover{color:#fff}
.nw-imp-i.mk-done{color:#59e08f;text-decoration:line-through;opacity:.7}
.nw-imp-i.mk-skip{color:rgba(233,241,247,.3);text-decoration:line-through}
  .nw-holo-map{flex:1;min-height:0;overflow:auto;padding:2px 4px 4px}
  .nw-hl{font-size:5.4px;color:rgba(255,61,139,.9);letter-spacing:.16em;margin:5px 0 2px}
  .nw-hlrow{display:flex;flex-wrap:wrap;gap:3px}
  .nw-hfile{border:1px solid rgba(233,241,247,.18);padding:1.5px 4px;font-size:5.9px;color:#e9f1f7;cursor:pointer;line-height:1.35;background:rgba(5,7,12,.7)}
  .nw-hfile i{display:block;font-size:4.7px;color:rgba(233,241,247,.45);font-style:normal}
  .nw-hfile:hover{border-color:rgba(72,232,255,.55)}
  .nw-hfile.on{border-color:rgba(72,232,255,.85);background:rgba(20,70,92,.55);color:#9ff4ff}
  .nw-hdetail{margin-top:6px;border-top:1px solid rgba(233,241,247,.16);padding-top:3px;font-size:5.4px;color:rgba(233,241,247,.7);line-height:1.6;word-break:break-all}
  .nw-depsvg{display:block}
  .nw-hltabs{display:flex;gap:4px;padding:2px 4px 0}
  .nw-zoom.on{color:#ff3d8b;border-color:rgba(255,61,139,.55)}
  .nw-cell.zoom-on .nw-holo-map{padding:8px 12px}
  .nw-cell.zoom-on .nw-hl{font-size:8px;margin:8px 0 4px}
  .nw-cell.zoom-on .nw-hfile{font-size:9px;padding:3px 7px}
  .nw-cell.zoom-on .nw-hfile i{font-size:7px}
  .nw-cell.zoom-on .nw-hdetail{font-size:8px;margin-top:10px}
  .nw-hfn{display:flex;flex-wrap:wrap;gap:2px 9px;margin-top:3px}
  .nw-hfn code{font-size:6px;color:rgba(233,241,247,.78)}
  .nw-cell.zoom-on .nw-hfn code{font-size:8.5px;color:rgba(233,241,247,.9);border:1px solid rgba(233,241,247,.14);padding:1px 5px;border-radius:2px}
  .nw-cell.zoom-on .nw-depsvg{width:100%;height:auto}
  .nw-scan{position:absolute;inset:0;pointer-events:none;z-index:1;
    background:repeating-linear-gradient(0deg,rgba(72,232,255,.14) 0 1px,transparent 1px 5px);
    animation:nwscan 5.2s linear infinite}
  @keyframes nwscan{from{background-position:0 0}to{background-position:0 160px}}
  .nw-hits rect{cursor:pointer}
  .nw-ptab{width:100%;border-collapse:collapse;font-size:9px;line-height:1.35}
.nw-ptab th{position:sticky;top:0;background:#070a11;text-align:left;font-weight:600;color:var(--dim);font-size:6.5px;
  letter-spacing:.14em;padding:3px 5px;border-bottom:1px solid rgba(233,241,247,.16)}
.nw-ptab td{padding:2px 5px;border-bottom:1px solid rgba(233,241,247,.05);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nw-ptab tbody tr:hover td{background:rgba(255,61,139,.06)}
.nw-ptab .num{text-align:right;font-variant-numeric:tabular-nums}
.nw-ptab .mg{color:var(--mg)}
.nw-ptab .dim{color:var(--dim)}
  .nw-ptab .ok{color:#59e08f}
  .nw-ptab .off{color:var(--dim)}
  .nw-ptab .bad{color:var(--mg)}
.nw-ptab tr.on td{background:rgba(255,61,139,.13)}
.nw-kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(86px,1fr));gap:1px;background:rgba(233,241,247,.10);margin-bottom:8px}
.nw-kpi>div{background:#06080e;padding:5px 8px}
.nw-kpi span{display:block;font-size:6px;color:var(--dim);letter-spacing:.16em;margin-bottom:1px}
.nw-kpi b{font-size:15px;font-weight:600;letter-spacing:.02em}
.nw-kpi b.mg{color:var(--mg)}
.nw-tabs{display:flex;gap:6px;margin:2px 0 8px}
.nw-tab{background:transparent;border:1px solid rgba(233,241,247,.2);color:rgba(233,241,247,.6);font:inherit;font-size:8px;letter-spacing:.1em;padding:2px 10px;cursor:pointer}
.nw-tab:hover{color:#e9f1f7;border-color:rgba(233,241,247,.4)}
.nw-tab.on{color:var(--mg);border-color:rgba(255,61,139,.6)}
.nw-conf{border-top:1px solid rgba(233,241,247,.14);margin-top:8px}
.nw-sheet.narrow .nw-dx-code{display:none}
.nw-sheet.narrow .nw-dx-left{flex:1 1 auto}
.nw-dcx-rel{font-size:6.4px;color:var(--mg);letter-spacing:.04em;line-height:1.6;margin:1px 0 4px;word-break:break-all}
.nw-hfm.rel{border-color:rgba(255,61,139,.6);background:rgba(255,61,139,.12);color:#fff}
.nw-hfm.dim{opacity:.34}
.nw-trend{margin:10px 0 14px}
.nw-trendsvg{display:block;width:100%;height:auto;background:#06080e;border:1px solid rgba(233,241,247,.12)}
.nw-conf-row{display:flex;align-items:baseline;gap:10px;font-size:8px;padding:3px 2px;border-bottom:1px solid rgba(233,241,247,.07)}
.nw-conf-row .nm{flex:0 0 34%;color:#e9f1f7;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nw-conf-row .tg{width:66px;color:rgba(233,241,247,.45);flex:0 0 auto}
.nw-conf-row .ct{width:56px;color:var(--mg);flex:0 0 auto}
.nw-conf-row .wh{flex:1;color:rgba(233,241,247,.42);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:7px}
.nw-fail-list{border-top:1px solid rgba(233,241,247,.14);margin-top:8px}
.nw-fail-row{border-bottom:1px solid rgba(233,241,247,.08)}
.nw-fail-hd{display:flex;align-items:baseline;gap:10px;padding:4px 2px;cursor:pointer;font-size:8px}
.nw-fail-hd:hover{background:rgba(233,241,247,.04)}
.nw-fail-hd.on{background:rgba(255,61,139,.07)}
.nw-fail-hd .v{width:64px;color:rgba(233,241,247,.86);flex:0 0 auto}
.nw-fail-hd .r{flex:1;color:rgba(233,241,247,.6);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nw-fail-hd .n{width:86px;text-align:right;color:var(--mg);flex:0 0 auto}
.nw-fail-hd .ar{width:12px;text-align:right;color:rgba(233,241,247,.4);flex:0 0 auto}
.nw-fail-d{padding:2px 2px 8px 12px}
.nw-stages{margin:4px 0 0}
.nw-stage{display:flex;align-items:baseline;gap:8px;font-size:7px;padding:1px 0;color:rgba(233,241,247,.62)}
.nw-stage .d{width:5px;height:5px;border-radius:50%;background:#59e08f;flex:0 0 auto;transform:translateY(-1px)}
.nw-stage.bad .d{background:var(--mg)}
.nw-stage .n{width:56px;flex:0 0 auto;color:rgba(233,241,247,.8)}
.nw-stage b{width:50px;flex:0 0 auto;color:rgba(233,241,247,.45);font-weight:500}
.nw-stage .x{flex:1;color:rgba(233,241,247,.5);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nw-snaplink{font-size:7px;color:var(--mg);text-decoration:none;letter-spacing:.06em}
.nw-snaplink:hover{text-decoration:underline}
.nw-note{font-size:8px;color:var(--dim);line-height:1.65;margin:6px 0}
.nw-note.bad{color:#ff9bc4}
.nw-note.ok{color:var(--gn)}
.nw-btnrow{display:flex;gap:4px;flex-wrap:wrap;margin:6px 0}
.nw-loading{flex:1;display:flex;align-items:center;justify-content:center;gap:8px;color:var(--dim);font-size:9px;letter-spacing:.18em}
.nw-errbox{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:16px;text-align:center;
  color:#ff9bc4;font-size:9.5px;line-height:1.7;white-space:pre-wrap}
@media (max-width:920px){
  .nw-footwrap{grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,.9fr)}
  .nw-footwrap>.nw-readwrap{display:flex}
  .nw-clock{margin-left:auto;order:0;flex:0 0 auto;text-align:right;padding-top:0}
  .k-p50,.k-rec,.nw-meta .src,.nw-brand span{display:none}
  .nw-meta{gap:6px}
  .nw-grip,.nw-griph{display:none}
  .nw-bom th:nth-child(3),.nw-bom td:nth-child(3){display:none}
}
.nw-sheet.narrow .nw-footwrap{grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr) auto;overflow-y:auto}
.nw-sheet.narrow .nw-footwrap>.nw-readwrap{display:flex;flex:0 0 auto;border-top:1px solid rgba(233,241,247,.12)}
.nw-sheet.narrow .nw-readgrid{grid-template-columns:repeat(5,minmax(0,1fr));grid-auto-rows:minmax(0,1fr)}
.nw-sheet.narrow .nw-readcell{padding:2px 5px}
.nw-sheet.narrow .nw-readcell span{font-size:6.5px;letter-spacing:.04em}
.nw-sheet.narrow .nw-readcell b{font-size:10.5px}
.nw-sheet.narrow .nw-clock{margin-left:auto;order:0;flex:0 0 auto;text-align:right;padding-top:0}
.nw-sheet.narrow .nw-seg .fn{display:none}
.nw-sheet.narrow .nw-hdrx>.nw-note{font-size:7.5px;line-height:1.5;margin:2px 7px}
.nw-sheet.narrow .k-p50,.nw-sheet.narrow .k-rec,.nw-sheet.narrow .nw-meta .src,.nw-sheet.narrow .nw-brand span{display:none}
.nw-sheet.narrow .nw-meta{gap:6px}
.nw-sheet.narrow .nw-grip,.nw-sheet.narrow .nw-griph{display:none}
.nw-sheet.narrow .nw-bom th:nth-child(3),.nw-sheet.narrow .nw-bom td:nth-child(3){display:none}
.nw-sheet.narrow .nw-title>div:nth-child(2),.nw-sheet.narrow .nw-title>div:nth-child(3),
.nw-sheet.narrow .nw-title>div:nth-child(4){display:none}
  .nw-sheet.narrow .nw-arrange, .nw-sheet.narrow .nw-viewsv{display:none}
  .nw-sheet.narrow .nw-meta .nw-presets button{font-size:5.2px;padding:1px 3px}
.nw-sheet.narrow .nw-lbl b{font-size:8px}
  .nw-sheet.narrow .nw-lbl{max-width:58%}
  .nw-sheet.narrow .nw-lbl .fn2{display:none}
@media (max-width:640px){
  .nw-body{grid-template-rows:minmax(0,1.5fr) minmax(0,.52fr) minmax(0,.52fr) minmax(0,.8fr)}
  .nw-footwrap{grid-template-columns:minmax(0,1fr)}
  .nw-title>div:nth-child(2),.nw-title>div:nth-child(3),.nw-title>div:nth-child(4){display:none}
}
`;

    const CN_NUM = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '十一', '十二'];
    function partCn(id, fallback) {
      if (id === 'S') return '骶骨';
      if (id === 'Cord') return '脊髓';
      const m = /^([CTL])(\d+)$/.exec(String(id || ''));
      if (!m) return fallback || id;
      const n = Number(m[2]);
      if (m[1] === 'C' && n === 1) return '寰椎';
      if (m[1] === 'C' && n === 2) return '枢椎';
      const seg = m[1] === 'C' ? '颈椎' : m[1] === 'T' ? '胸椎' : '腰椎';
      return '第' + (CN_NUM[n] || n) + seg;
    }
    function partKindCn(k) { return k === 'cord' ? '脊髓' : '椎体'; }
    // 真实轨迹 ts 是毫秒（>1e12），兼容老数据的秒
    function fmtTs(ts) {
      const n = Number(ts);
      if (!n) return '—';
      const d = new Date(n > 1e12 ? n : n * 1000);
      if (isNaN(d.getTime())) return '—';
      return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') + ':' + String(d.getSeconds()).padStart(2, '0');
    }

    function geomOf(model) {
      const P = model.positions;
      const mn = [1e9, 1e9, 1e9], mx = [-1e9, -1e9, -1e9];
      for (let i = 0; i < P.length; i += 3) {
        for (let k = 0; k < 3; k++) {
          const v = P[i + k];
          if (v < mn[k]) mn[k] = v;
          if (v > mx[k]) mx[k] = v;
        }
      }
      let up = 0;
      for (let k = 1; k < 3; k++) if (mx[k] - mn[k] > mx[up] - mn[up]) up = k;
      const lat = [0, 1, 2].filter((k) => k !== up);
      const c = [(mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2, (mn[2] + mx[2]) / 2];
      return { mn, mx, c, up, ax: lat[0], az: lat[1] };
    }

    function m4Ortho(l, r, b, t, n, f) {
      return new Float32Array([
        2 / (r - l), 0, 0, 0,
        0, 2 / (t - b), 0, 0,
        0, 0, -2 / (f - n), 0,
        -(r + l) / (r - l), -(t + b) / (t - b), -(f + n) / (f - n), 1,
      ]);
    }
    const axisVec = (k, v) => { const a = [0, 0, 0]; a[k] = v; return a; };

    // 三投影：normal 指向观察者，up 为画面竖直方向
    function viewBasis(g, kind) {
      let n, u;
      if (kind === 'front') { n = axisVec(g.az, 1); u = axisVec(g.up, 1); }
      else if (kind === 'side' || kind === 'lat') { n = axisVec(g.ax, 1); u = axisVec(g.up, 1); }
      else { n = axisVec(g.up, 1); u = axisVec(g.az, 1); }
      const r = norm3(cross3(u, n));
      return { n, u, r };
    }

    // ---------------- 正交三视图（WebGL，静态渲染） ----------------
    const GL_VS = 'attribute vec3 aPos;attribute vec3 aNor;uniform mat4 uMVP;varying vec3 vN;void main(){vN=aNor;gl_Position=uMVP*vec4(aPos,1.0);}';
    const GL_FS = 'precision mediump float;varying vec3 vN;uniform vec3 uColor;void main(){vec3 n=normalize(vN);float d=max(dot(n,normalize(vec3(0.32,0.86,0.5))),0.0);gl_FragColor=vec4(uColor*(0.5+0.62*d),1.0);}';
    const GL_LVS = 'attribute vec3 aPos;uniform mat4 uMVP;void main(){gl_Position=uMVP*vec4(aPos,1.0);}';
    const GL_LFS = 'precision mediump float;uniform vec3 uColor;uniform float uAlpha;void main(){gl_FragColor=vec4(uColor,uAlpha);}';

    function OrthoView(p) {
      const { model, edges, g, kind, sel, onSel, onPos, onMap, isolate, zoom, onZoom, tint } = p;
      const canvasRef = useRef(null);
      const stRef = useRef(null);
      const [err, setErr] = useState('');
      const [ready, setReady] = useState(false);
      const selRef = useRef(sel);
      const posRef = useRef(onPos);
      const mapRef = useRef(onMap);
      const isoRef = useRef(isolate);
      const zoomRef = useRef(zoom || 1);
      const tintRef = useRef(tint);
      const panRef = useRef({ x: 0, y: 0 });
      const zoomCbRef = useRef(onZoom);
      useEffect(() => { posRef.current = onPos; mapRef.current = onMap; zoomCbRef.current = onZoom; });
      useEffect(() => { isoRef.current = isolate; if (stRef.current) stRef.current.draw(); }, [isolate]);
      useEffect(() => { zoomRef.current = zoom || 1; if (stRef.current) stRef.current.draw(); }, [zoom]);
      useEffect(() => { panRef.current = { x: 0, y: 0 }; if (stRef.current) stRef.current.draw(); }, [p.resetTick]);
      useEffect(() => {
        selRef.current = sel;
        if (stRef.current) stRef.current.draw();
      }, [sel]);

      useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas || !model || !g) return undefined;
        let disposed = false;
        let ro = null;
        let gl = null;
        let res = null;
        const vs = (type, src) => {
          const s = gl.createShader(type);
          gl.shaderSource(s, src);
          gl.compileShader(s);
          if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
          return s;
        };
        try {
          gl = canvas.getContext('webgl2', { antialias: true, alpha: true, premultipliedAlpha: false })
            || canvas.getContext('webgl', { antialias: true, alpha: true, premultipliedAlpha: false });
          if (!gl) throw new Error('这个环境没有 WebGL');
          const is2 = typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext;
          if (!is2 && !gl.getExtension('OES_element_index_uint')) throw new Error('WebGL 不支持 32 位索引');
          const prog = gl.createProgram();
          gl.attachShader(prog, vs(gl.VERTEX_SHADER, GL_VS));
          gl.attachShader(prog, vs(gl.FRAGMENT_SHADER, GL_FS));
          gl.linkProgram(prog);
          if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
          const lprog = gl.createProgram();
          gl.attachShader(lprog, vs(gl.VERTEX_SHADER, GL_LVS));
          gl.attachShader(lprog, vs(gl.FRAGMENT_SHADER, GL_LFS));
          gl.linkProgram(lprog);
          if (!gl.getProgramParameter(lprog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(lprog));
          const aPos = gl.getAttribLocation(prog, 'aPos');
          const uMVP = gl.getUniformLocation(prog, 'uMVP');
          const uColor = gl.getUniformLocation(prog, 'uColor');
          const lPos = gl.getAttribLocation(lprog, 'aPos');
          const lMVP = gl.getUniformLocation(lprog, 'uMVP');
          const lColor = gl.getUniformLocation(lprog, 'uColor');
          const lAlpha = gl.getUniformLocation(lprog, 'uAlpha');
          const vb = gl.createBuffer();
          gl.bindBuffer(gl.ARRAY_BUFFER, vb);
          gl.bufferData(gl.ARRAY_BUFFER, model.positions, gl.STATIC_DRAW);
          const ib = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, model.indices, gl.STATIC_DRAW);
          const lallBuf = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lallBuf);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, edges.all, gl.STATIC_DRAW);
          const lfeatBuf = gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lfeatBuf);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, edges.feat, gl.STATIC_DRAW);
          gl.enable(gl.DEPTH_TEST);
          gl.clearColor(0, 0, 0, 0);
          gl.enable(gl.BLEND);
          gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

          const basis = viewBasis(g, kind);
          const rng = [g.mx[0] - g.mn[0], g.mx[1] - g.mn[1], g.mx[2] - g.mn[2]];
          const extR = Math.abs(basis.r[0]) * rng[0] + Math.abs(basis.r[1]) * rng[1] + Math.abs(basis.r[2]) * rng[2];
          const extU = Math.abs(basis.u[0]) * rng[0] + Math.abs(basis.u[1]) * rng[1] + Math.abs(basis.u[2]) * rng[2];
          const camRef = { halfW: 1, halfH: 1, aspect: 1, dist: 1 };
          const span = Math.max(rng[0], rng[1], rng[2]) || 1;
          camRef.dist = span * 2 + 10;

          const draw = () => {
            if (disposed || !gl) return;
            const dpr = Math.min(2, (typeof devicePixelRatio !== 'undefined' ? devicePixelRatio : 1) || 1);
            const cw = Math.max(1, Math.round(canvas.clientWidth * dpr));
            const ch = Math.max(1, Math.round(canvas.clientHeight * dpr));
            if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
            const aspect = cw / ch;
            const iso = isoRef.current ? model.parts.find((q) => q.id === isoRef.current) : null;
            const base = iso ? [(iso.min[0] + iso.max[0]) / 2, (iso.min[1] + iso.max[1]) / 2, (iso.min[2] + iso.max[2]) / 2] : g.c;
            const pn = panRef.current;
            const ctr = [
              base[0] + basis.r[0] * pn.x + basis.u[0] * pn.y,
              base[1] + basis.r[1] * pn.x + basis.u[1] * pn.y,
              base[2] + basis.r[2] * pn.x + basis.u[2] * pn.y,
            ];
            const rg = iso ? [iso.max[0] - iso.min[0], iso.max[1] - iso.min[1], iso.max[2] - iso.min[2]] : rng;
            const eR = Math.abs(basis.r[0]) * rg[0] + Math.abs(basis.r[1]) * rg[1] + Math.abs(basis.r[2]) * rg[2];
            const eU = Math.abs(basis.u[0]) * rg[0] + Math.abs(basis.u[1]) * rg[1] + Math.abs(basis.u[2]) * rg[2];
            const halfW = Math.max(eR / 2, (eU / 2) * aspect) * (iso ? 1.30 : 1.10) * (zoomRef.current || 1);
            const halfH = halfW / aspect;
            const dist = iso ? (Math.max(rg[0], rg[1], rg[2]) || 1) * 2 + 10 : camRef.dist;
            camRef.aspect = aspect; camRef.halfW = halfW; camRef.halfH = halfH; camRef.ctr = ctr;
            gl.viewport(0, 0, cw, ch);
            gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
            const eye = [
              ctr[0] + basis.n[0] * dist, ctr[1] + basis.n[1] * dist, ctr[2] + basis.n[2] * dist,
            ];
            const view = m4LookAt(eye, ctr, basis.u);
            const proj = m4Ortho(-halfW, halfW, -halfH, halfH, dist * 0.02, dist * 3);
            const mvp = m4Mul(proj, view);
            const s = selRef.current;
            gl.useProgram(prog);
            gl.uniformMatrix4fv(uMVP, false, mvp);
            gl.bindBuffer(gl.ARRAY_BUFFER, vb);
            gl.enableVertexAttribArray(aPos);
            gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);
            gl.enable(gl.POLYGON_OFFSET_FILL);
            gl.polygonOffset(1.2, 1.2);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
            for (const q of model.parts) {
              if (iso && q.id !== iso.id) continue;
              const on = q.id === s;
              gl.uniform3fv(uColor, on ? [0.055, 0.015, 0.03] : [0.016, 0.024, 0.036]);
              gl.drawElements(gl.TRIANGLES, q.icount, gl.UNSIGNED_INT, q.istart * 4);
            }
            gl.disable(gl.POLYGON_OFFSET_FILL);
            gl.useProgram(lprog);
            gl.uniformMatrix4fv(lMVP, false, mvp);
            gl.bindBuffer(gl.ARRAY_BUFFER, vb);
            gl.enableVertexAttribArray(lPos);
            gl.vertexAttribPointer(lPos, 3, gl.FLOAT, false, 0, 0);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lallBuf);
            for (const q of model.parts) {
              if (iso && q.id !== iso.id) continue;
              const on = q.id === s;
              gl.uniform3fv(lColor, on ? [1, 0.24, 0.55] : [0.80, 0.87, 0.93]);
              gl.uniform1f(lAlpha, on ? 0.30 : 0.10);
              gl.drawElements(gl.LINES, q.lallCount, gl.UNSIGNED_INT, q.lallStart * 4);
            }
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lfeatBuf);
            for (const q of model.parts) {
              if (iso && q.id !== iso.id) continue;
              const on = q.id === s;
              gl.uniform3fv(lColor, tintRef.current === 'holo'
                ? (on ? [0.86, 1.0, 1.0] : (q.kind === 'cord' ? [0.22, 0.82, 0.98] : [0.46, 0.96, 1.0]))
                : (on ? [1, 0.30, 0.60] : (q.kind === 'cord' ? [1, 0.30, 0.60] : [0.96, 0.98, 1])));
              gl.uniform1f(lAlpha, on ? 1 : (q.kind === 'cord' ? 0.42 : 0.88));
              gl.drawElements(gl.LINES, q.lfeatCount, gl.UNSIGNED_INT, q.lfeatStart * 4);
            }
            // 选中部件与全部部件的屏幕位置（给引线、刻度尺用）
            if (mapRef.current) {
              const map = {};
              for (const q of model.parts) {
                const mx = (q.min[0] + q.max[0]) / 2, my = (q.min[1] + q.max[1]) / 2, mz = (q.min[2] + q.max[2]) / 2;
                const dx2 = mx - ctr[0], dy2 = my - ctr[1], dz2 = mz - ctr[2];
                const px2 = dx2 * basis.r[0] + dy2 * basis.r[1] + dz2 * basis.r[2];
                const py2 = dx2 * basis.u[0] + dy2 * basis.u[1] + dz2 * basis.u[2];
                map[q.id] = { x: (px2 / halfW + 1) / 2, y: (1 - py2 / halfH) / 2 };
              }
              mapRef.current(map);
            }
            const sp = model.parts.find((q) => q.id === s);
            if (sp && posRef.current) {
              const mid = [(sp.min[0] + sp.max[0]) / 2, (sp.min[1] + sp.max[1]) / 2, (sp.min[2] + sp.max[2]) / 2];
              const dx = mid[0] - ctr[0], dy = mid[1] - ctr[1], dz = mid[2] - ctr[2];
              const px = dx * basis.r[0] + dy * basis.r[1] + dz * basis.r[2];
              const py = dx * basis.u[0] + dy * basis.u[1] + dz * basis.u[2];
              posRef.current({ x: (px / halfW + 1) / 2, y: (1 - py / halfH) / 2 });
            }
          };

          const pick = (clientX, clientY) => {
            const rect = canvas.getBoundingClientRect();
            const nx = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
            const ny = 1 - ((clientY - rect.top) / Math.max(1, rect.height)) * 2;
            const isoP = isoRef.current ? model.parts.find((q) => q.id === isoRef.current) : null;
            const pc = camRef.ctr || (isoP ? [(isoP.min[0] + isoP.max[0]) / 2, (isoP.min[1] + isoP.max[1]) / 2, (isoP.min[2] + isoP.max[2]) / 2] : g.c);
            const pd = isoP ? (Math.max(isoP.max[0] - isoP.min[0], isoP.max[1] - isoP.min[1], isoP.max[2] - isoP.min[2]) || 1) * 2 + 10 : camRef.dist;
            const o = [
              pc[0] + basis.r[0] * nx * camRef.halfW + basis.u[0] * ny * camRef.halfH + basis.n[0] * pd,
              pc[1] + basis.r[1] * nx * camRef.halfW + basis.u[1] * ny * camRef.halfH + basis.n[1] * pd,
              pc[2] + basis.r[2] * nx * camRef.halfW + basis.u[2] * ny * camRef.halfH + basis.n[2] * pd,
            ];
            const dir = [-basis.n[0], -basis.n[1], -basis.n[2]];
            let best = null, bestT = 1e9;
            for (const q of model.parts) {
              if (isoP && q.id !== isoP.id) continue;
              if (!rayBox(o, dir, q.min, q.max)) continue;
              for (let i = q.istart; i < q.istart + q.icount; i += 3) {
                const ia = model.indices[i] * 3, ib2 = model.indices[i + 1] * 3, ic = model.indices[i + 2] * 3;
                const t = rayTri(o, dir,
                  [model.positions[ia], model.positions[ia + 1], model.positions[ia + 2]],
                  [model.positions[ib2], model.positions[ib2 + 1], model.positions[ib2 + 2]],
                  [model.positions[ic], model.positions[ic + 1], model.positions[ic + 2]]);
                if (t > 0 && t < bestT) { bestT = t; best = q.id; }
              }
            }
            if (best && onSel) onSel(best);
          };

          const onClick = (e) => pick(e.clientX, e.clientY);
          const applyZoom = (next) => {
            const z = Math.max(0.55, Math.min(2.6, next));
            zoomRef.current = z;
            if (zoomCbRef.current) zoomCbRef.current(z);
            draw();
          };
          const onWheel = (e) => {
            e.preventDefault();
            const px2w = (camRef.halfH * 2) / Math.max(1, canvas.clientHeight);
            const lim = Math.max(rng[0], rng[1], rng[2]) * 1.1;
            const pn2 = panRef.current;
            pn2.y = Math.max(-lim, Math.min(lim, pn2.y - e.deltaY * px2w * 0.32));
            pn2.x = Math.max(-lim, Math.min(lim, pn2.x - e.deltaX * px2w * 0.32));
            draw();
          };
          const onDbl = () => {
            panRef.current.x = 0; panRef.current.y = 0;
            applyZoom(1);
          };
          canvas.addEventListener('pointerdown', onClick);
          canvas.addEventListener('wheel', onWheel, { passive: false });
          canvas.addEventListener('dblclick', onDbl);
          ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => draw()) : null;
          if (ro) ro.observe(canvas.parentElement || canvas);
          window.addEventListener('resize', draw);
          res = {
            draw,
            dispose() {
              canvas.removeEventListener('pointerdown', onClick);
              canvas.removeEventListener('wheel', onWheel);
              canvas.removeEventListener('dblclick', onDbl);
              window.removeEventListener('resize', draw);
              if (ro) ro.disconnect();
              gl.deleteBuffer(vb); gl.deleteBuffer(ib); gl.deleteBuffer(lallBuf); gl.deleteBuffer(lfeatBuf);
              gl.deleteProgram(prog); gl.deleteProgram(lprog);
            },
          };
          stRef.current = res;
          draw();
          if (!disposed) setReady(true);
        } catch (e) {
          if (!disposed) { setErr(String((e && e.message) || e)); setReady(false); }
          return undefined;
        }
        return () => {
          disposed = true;
          if (res) res.dispose();
          stRef.current = null;
        };
      }, [model, g.up, g.ax, g.az, kind]);

      return h(React.Fragment, null,
        h('canvas', { ref: canvasRef }),
        err ? h('div', { style: { position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#ff9bc4', fontSize: 9, padding: 12, textAlign: 'center', lineHeight: 1.6 } }, '视图加载失败：' + err) : null);
    }

    // 图纸网格 + 刻度尺 + 选中引线（覆盖在画布上的 SVG）
    function SheetOverlay(p) {
      const { pos } = p;
      return h('svg', { className: 'nw-ov', viewBox: '0 0 1000 1000', preserveAspectRatio: 'none' },
        [0.25, 0.5, 0.75].map((f) => h('line', { key: 'gx' + f, className: 'nw-gridl', x1: 1000 * f, y1: 0, x2: 1000 * f, y2: 1000 })),
        [0.25, 0.5, 0.75].map((f) => h('line', { key: 'gy' + f, className: 'nw-gridl', x1: 0, y1: 1000 * f, x2: 1000, y2: 1000 * f })),
        h('line', { className: 'nw-gridl2', x1: 500, y1: 0, x2: 500, y2: 1000 }),
        pos ? h('g', null,
          h('polyline', {
            className: 'nw-lead',
            points: (pos.x * 1000) + ',' + (pos.y * 1000) + ' ' + (pos.x * 1000 + 40) + ',' + (pos.y * 1000 - 30) + ' 880,40 940,40',
          }),
          h('circle', { className: 'nw-dot', cx: pos.x * 1000, cy: pos.y * 1000, r: 3.4 }),
          h('circle', { cx: pos.x * 1000, cy: pos.y * 1000, r: 9, fill: 'none', stroke: 'rgba(255,61,139,.5)', strokeWidth: 0.8 })) : null);
    }

    // ---------------- 图纸零件 ----------------

    function SafeBar(p) {
      const [now, setNow] = useState(() => new Date());
      useEffect(() => {
        const t = setInterval(() => setNow(new Date()), 1000);
        return () => clearInterval(t);
      }, []);
      const ts = now.toTimeString().slice(0, 8);
      const ds = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
      const stage = p.stage || '—';
      const online = !!p.health;
      return h('div', { className: 'nw-bar' },
        h('div', { className: 'nw-brand' }, h('b', null, 'NEURO-SPINE'), h('span', null, 'ENGINEERING DRAWING')),
        h('div', { className: 'nw-kv' }, h('span', null, 'STAGE 阶段'), h('b', null, stage)),
        h('div', { className: 'nw-kv k-p50', title: p.p50note || '' }, h('span', null, 'P50 耗时'), h('b', null, fmtMs(p.p50))),
        h('div', { className: 'nw-kv k-rec' }, h('span', null, 'REC 记录'), h('b', null, String(p.rec))),
        h('div', { className: 'nw-kv' },
          h('span', null, '脊髓统 · 8813'),
          h('b', {
            style: { color: online ? 'var(--gn)' : 'var(--rd)' },
            title: online
              ? ('引擎 ' + ((p.health && p.health.engine) || '脊髓统.py') + ' · v' + ((p.health && p.health.version) || '?') + ' · pid ' + ((p.health && p.health.pid) || '?'))
              : '脊髓统未连上',
          }, online ? ((p.health && p.health.engine) || 'ONLINE') : 'OFFLINE')),
        h('button', {
          type: 'button', className: 'nw-btn nw-arm' + (p.armed ? ' on' : ''), title: '运动通路使能：开启后才能下真动作',
          onClick: () => p.setArmed(!p.armed),
        }, p.armed ? 'ARM 已使能' : 'ARM 未使能'),
        h('button', {
          type: 'button', className: 'nw-btn nw-stop' + (p.stop ? ' on' : ''), title: '急停：写 STOP 闸，所有动手动词被拒',
          onClick: () => p.setStop(!p.stop),
        }, p.stop ? '急停 · 已抑制' : '急停 · 正常'),
        h('span', { className: 'nw-clock' }, ds + ' ' + ts));
    }

    function MetaBar(p) {
      return h('div', { className: 'nw-meta' },
        h('span', { className: 'nw-presets nw-arrange' }, '排法',
          [['stack', '上下'], ['row', '并排']].map(([k, label]) => h('button', {
            key: k, type: 'button', className: p.arrange === k ? 'on' : '',
            title: k === 'stack' ? '正位在左，侧位/轴位在右侧上下叠（分隔条可拖）' : '三视图横向并排（分隔条可拖）',
            onClick: () => p.onArrange && p.onArrange(k),
          }, label))),
        h('span', { className: 'nw-presets' }, '视图',
          [['front', '正位'], ['lat', '侧位'], ['top', '轴位'], ['diag', '诊断'], ].map(([k, label]) => h('button', {
            key: k, type: 'button', className: p.vis && p.vis[k] ? 'on' : '',
            title: '显示 / 隐藏「' + label + '」；关掉的不占位也不渲染',
            onClick: () => p.onToggle && p.onToggle(k),
          }, label))),
        h('span', null, 'DWG ', h('b', null, 'NS-3D-001')),
        h('span', { className: 'nw-viewsv' }, 'VIEWS 正位 / 侧位 / 轴位 A-A'),
        h('span', null, 'SCALE ', h('b', null, '1:1')),
        h('span', { className: 'src' }, 'SRC ', h('b', null, 'BodyParts3D 4.3 · 26 parts · CC BY-SA 2.1 JP (DBCLS)')),
        h('span', { className: 'r' },
          h('span', null, 'TARGET'),
          h('input', {
            className: 'nw-in', value: p.win, placeholder: '@fg 或窗口标题', title: '靶窗',
            onChange: (e) => p.setWin(e.target.value),
          }),
          h('span', { className: 'nw-btn', style: { cursor: 'default', opacity: .85 } }, p.pf ? (p.pf.ready ? '核对通过' : '有阻断') : '未核对'),
          h('button', { type: 'button', className: 'nw-btn', disabled: p.pfBusy, onClick: p.runPreflight }, p.pfBusy ? '核对中' : '核对'),
          h('button', { type: 'button', className: 'nw-btn', onClick: p.refresh }, '刷新')));
    }

    // 视图格：正交线稿 + 图纸网格 + 节段刻度 + 选中标注 + 比例尺
    function DiagCell(p) {
      const [tab, setTab] = useState('dx');
      const boxRef = useRef(null);
      const [short, setShort] = useState(false);
      useEffect(() => {
        const el = boxRef.current;
        if (!el || typeof ResizeObserver === 'undefined') return;
        const ro = new ResizeObserver(() => setShort(el.clientHeight > 0 && el.clientHeight < 126));
        ro.observe(el);
        return () => ro.disconnect();
      }, []);
      const seg = p.sel || 'T6';
      const segCn = partCn(seg);
      const reg = typeof anatRegion === 'function' ? anatRegion(seg) : '';
      const rec = (p.counts && p.counts[seg]) || 0;
      const act = (typeof ANAT_ACTION !== 'undefined' && ANAT_ACTION[seg]) || null;
      const blocked = !!p.stop;
      const segN = parseInt(String(seg).replace(/^[A-Za-z]+/, ''), 10) || 0;
      const lum = String(seg).charAt(0);
      const clin = SPINE_CLIN[seg] || ['——', '——'];
      const motor = clin[0];
      const sensDesc = clin[1];
      const auton = ((lum === 'T' && segN >= 1 && segN <= 12) || (lum === 'L' && segN <= 2)) ? '交感链（血管/汗腺/内脏）' : lum === 'S' ? '副交感（膀胱/直肠）' : '无自主节段';
      const reflex = rec > 0 ? '有记录 ' + rec + ' 次' : '无记录';
      const dxRow = (code, name, desc, tone) => h('div', { className: 'nw-dx-row' },
        h('span', { className: 'k' }, code),
        h('i', { className: 'nw-dot ' + tone }),
        h('span', { className: 'nm' }, name),
        h('span', { className: 'dsc' }, desc));

      const codeStat = (function () {
        const ls = typeof HOLO_LAYERS !== 'undefined' ? HOLO_LAYERS : [];
        let files = 0, defs = 0, lines = 0;
        ls.forEach(function (l) {
          (l[1] || []).forEach(function (f) { files += 1; defs += f[2] || 0; lines += f[1] || 0; });
        });
        const groups = ls.map(function (l) {
          return { name: String(l[0]).split(' ')[1] || l[0], items: (l[1] || []).map(function (f) { return { n: f[0], ln: f[1], df: f[2], desc: f[3] || '', fns: f[4] || '' }; }) };
        });
        return { files, defs, lines, groups };
      })();
      const relFiles = segFiles(seg);
      const relSet = {};
      relFiles.forEach(function (n) { relSet[n] = 1; });
      const codeCol = h('div', { className: 'nw-dx-code' },
        h('div', { className: 'nw-dcx-t' }, '代码 · ' + codeStat.files + ' 文件 / ' + codeStat.defs + ' 函数'),
        h('div', { className: 'nw-dcx-rel' }, '本段相关 ' + relFiles.length + ' 个：' + relFiles.map(function (n) { return n.replace(/\.py$/, ''); }).join(' · ')),
        codeStat.groups.map(function (g) {
          return h('div', { key: g.name, className: 'nw-dcx-g' },
            h('div', { className: 'nw-dcx-gl' }, g.name, h('b', null, String(g.items.length))),
            g.items.map(function (f) {
              return h('div', { key: f.n, className: 'nw-hfm' + (relSet[f.n] ? ' rel' : ' dim'), title: f.desc + ' · ' + String(f.fns || '').slice(0, 120) },
                h('span', null, f.n.replace(/\.py$/, '')),
                h('i', null, f.ln + ''));
            }));
        }),
        h('button', { className: 'nw-dcx-more', onClick: function (e) { e.stopPropagation(); setTab('holo'); } }, '依赖图 ›'));
      const dx = h('div', { className: 'nw-dx', ref: boxRef },
        h('div', { className: 'nw-dx-left' },
          h('div', { className: 'nw-dx-head' },
            h('b', null, seg + ' · ' + segCn),
            h('span', null, reg + ' · ' + (seg === 'Cord' ? '脊髓' : '椎体')),
            h('span', { className: 'r' + (blocked ? ' mg' : '') }, blocked ? '● 已抑制' : '● 正常')),
          h('div', { className: 'nw-dx-grid' },
            dxRow('M', '运动', motor, blocked ? 'mg' : rec > 0 ? 'ok' : 'off'),
            dxRow('S', '感觉', sensDesc, blocked ? 'mg' : 'ok'),
            dxRow('A', '自主', auton, blocked ? 'mg' : 'ok'),
            dxRow('R', '反射', reflex, blocked ? 'mg' : rec > 0 ? 'ok' : 'off')),
          short ? null : h('div', { className: 'nw-dx-meta' },
            h('div', null, '局部记录 ', h('b', null, String(rec)), ' 次 · 占全量 ', h('b', null, p.recTotal ? (rec / p.recTotal * 100).toFixed(2) + '%' : '—')),
            h('div', null, '节段功能 ', h('b', null, segShort(seg))),
            h('div', null, '引擎动作 ', h('b', null, act ? act.label : '无直接动作')),
            h('div', null, '阻滞判定 ', h('b', { className: blocked ? 'mg' : '' }, blocked ? '已抑制（全局 STOP）' : '未阻滞'))),
          short ? null : h('div', { className: 'nw-dx-foot' }, '全局 · 放电率 ' + p.rate + '% · P50 ' + fmtMs(p.p50) + ' · 元素 ' + (p.elements == null ? '—' : p.elements))),
        short ? null : codeCol);

      const rows = [];
      const on = !!(p.health && p.health.ok);
      const eng = p.health && p.health.engine ? p.health.engine : '—';
      const clickPct = p.clickReal && p.clickReal.total ? Math.round(p.clickReal.ok / p.clickReal.total * 100) : null;
      const add = (label, val, tone, bar) => rows.push({ label, val, tone: tone || '', bar: bar == null ? null : bar });
      add('引擎', on ? eng : '离线', on ? 'ok' : 'mg');
      const s8811 = p.health ? p.health.service8811 : null;
      add('面板 8811', s8811 ? '通' : '断', s8811 ? 'ok' : 'mg');
      add('放电率', p.rate + '%', p.rate >= 95 ? 'ok' : 'mg', p.rate);
      add('真实点击', clickPct == null ? '—' : clickPct + '%', clickPct != null && clickPct < 70 ? 'mg' : 'ok', clickPct);
      add('P50', fmtMs(p.p50));
      add('P95', fmtMs(p.p95));
      add('元素', String(p.elements == null ? '—' : p.elements));
      add('反射', String(p.arcCount == null ? '—' : p.arcCount));
      add('STOP', p.stop ? '已抑制' : '正常', p.stop ? 'mg' : 'ok');
      add('GATE', p.gate ? '放行' : '占用', p.gate ? 'ok' : 'mg');
      add('空闲', p.idleTxt || '—');
      add('版本', (p.health && (p.health.spine_version || p.health.version)) || '—');
      const tabs = [['dx', '诊断'], ['kpi', '全局'], ['improve', '改进'], ['holo', '依赖']];
      const body = tab === 'dx'
        ? dx
        : tab === 'kpi'
          ? h('div', { className: 'nw-dgbd' }, rows.map((r, i) => h('div', { key: i, className: 'nw-dgrow' + (r.tone ? ' ' + r.tone : '') },
            h('span', null, r.label),
            h('b', null, r.val),
            r.bar == null ? null : h('i', { className: 'bar' }, h('u', { style: { width: Math.max(0, Math.min(100, Number(r.bar))) + '%' } })))))
          : tab === 'improve'
            ? h(ImproveCell, { bare: true })
            : h(HoloCell, { bare: true, initialTab: 'deps' });
      return h('section', { className: 'nw-cell nw-dgcell' + (p.open ? ' zoom-on' : ''), style: p.style },
        h('div', { className: 'nw-cap' },
          h('span', { className: 'idx' }, p.idx),
          h('b', null, p.title),
          h('span', null, tab === 'dx' ? seg + ' · DIAGNOSIS' : tab === 'kpi' ? '全局指标' : tab === 'improve' ? '待改进 ' + (IMPROVE_ROWS.length - 6) + ' 项' : '代码结构 / 依赖'),
          h('span', { className: 'r' },
            tabs.map(([k, t]) => h('button', { key: k, type: 'button', className: 'nw-zoom' + (tab === k ? ' on' : ''), onClick: () => setTab(k) }, t)),
            h('button', { type: 'button', className: 'nw-zoom', onClick: p.onZoom }, p.open ? '还原' : '放大'))),
        body);
    }

    function HitsCell(p) {
      const [items, setItems] = useState(null);
      const [sel, setSel] = useState(-1);
      useEffect(() => {
        let dead = false;
        api.get('/api/elements').then((d) => { if (!dead && d && d.ok) setItems(d.items || []); }).catch(() => {});
        return () => { dead = true; };
      }, []);
      const list = items || [];
      const cur = sel >= 0 ? list[sel] : null;
      return h('div', { className: 'nw-cell', style: p.style },
        h('div', { className: 'nw-cap' }, h('span', { className: 'idx' }, p.idx), h('b', null, p.title),
          h('span', null, cur ? cur.name : (items ? list.length + ' 热区 · ' + list.filter((x) => x.name).length + ' 有名' : '载入中'))),
        h('div', { className: 'nw-hitcell' },
          h('svg', { viewBox: '0 0 1920 1080', preserveAspectRatio: 'xMidYMid meet' },
            list.map((it, i) => {
              const b = it.box || [0, 0, 4, 4];
              const isSel = i === sel;
              const on = it.name;
              return h('rect', {
                key: i, x: b[0], y: b[1], width: Math.max(b[2], 2), height: Math.max(b[3], 2),
                fill: isSel ? 'rgba(255,61,139,.6)' : on ? (it.status === 'candidate' ? 'rgba(255,61,139,.18)' : 'rgba(159,232,196,.22)') : 'rgba(233,241,247,.04)',
                stroke: isSel ? '#ff3d8b' : on ? (it.status === 'candidate' ? 'rgba(255,61,139,.65)' : 'rgba(159,232,196,.6)') : 'rgba(233,241,247,.10)',
                strokeWidth: isSel ? 3 : 1,
                onClick: () => setSel(i),
              }, h('title', null, (it.name || it.template || '无标签') + ' ' + b.join(',')));
            }))));
    }


    const IMPROVE_ROWS = [
      ['引擎待改进', 0],
      ['状态与自检', 1],
      ['/task 只有 done/failed/queued，无 error', 2],
      ['token 每次重启重写，旧 token 401', 2],
      ['8813 ↔ 8811 无版本自检', 2],
      ['观测性', 1],
      ['STOP 灯与 epoch 提示缺失', 2],
      ['队列时序不可见（排队 / 执行 / 超时）', 2],
      ['humans / 占用状态未展示', 2],
      ['识别质量', 1],
      ['effect=screen 不证效果对', 2],
      ['mode=ax 只算候选', 2],
      ['桌面图标 rect 是整格而非 44×44', 2],
      ['同名多个 → 不猜（find 失败主因）', 2],
      ['性能', 1],
      ['text 探针默认关（UIA 曾 60s）', 2],
      ['真实点击 57%（124 / 216）', 2],
      ['数据口径', 1],
      ['P50/P95 只算短动作（已排除长动作）', 2],
      ['元素热区未归并（115 有名 / 208）', 2],
    ];

    function ImproveCell(p) {
      const cut = (t) => (t.length > 27 ? t.slice(0, 26) + '…' : t);
      const wrapRef = useRef(null);
      const [compact, setCompact] = useState(false);
      useEffect(() => {
        const el = wrapRef.current;
        if (!el || typeof ResizeObserver === 'undefined') return;
        const ro = new ResizeObserver(() => setCompact(el.clientWidth > 0 && el.clientWidth < 430));
        ro.observe(el);
        return () => ro.disconnect();
      }, []);
      const [marks, setMarks] = useState(function () {
        try { return JSON.parse(localStorage.getItem('nw-imp-marks') || '{}') || {}; } catch (e) { return {}; }
      });
      useEffect(function () {
        try { localStorage.setItem('nw-imp-marks', JSON.stringify(marks)); } catch (e) {}
      }, [marks]);
      const cycle = (t) => setMarks(function (m) {
        const next = Object.assign({}, m);
        if (!next[t]) next[t] = 'done';
        else if (next[t] === 'done') next[t] = 'skip';
        else delete next[t];
        return next;
      });
      const LVX = [4, 128, 258];
      const W = [104, 112, 232];
      const step = 15;
      let cur = 8;
      const Y = IMPROVE_ROWS.map(() => null);
      for (let i = 0; i < IMPROVE_ROWS.length; i++) if (IMPROVE_ROWS[i][1] === 2) { Y[i] = cur; cur += step; }
      let lastG = -1;
      const kids = {};
      for (let i = 0; i < IMPROVE_ROWS.length; i++) {
        const lv = IMPROVE_ROWS[i][1];
        if (lv === 1) lastG = i;
        else if (lv === 2 && lastG >= 0) (kids[lastG] = kids[lastG] || []).push(i);
      }
      Object.keys(kids).forEach((g) => { const ys = kids[g].map((i) => Y[i]); Y[Number(g)] = ys.reduce((a, b) => a + b, 0) / ys.length; });
      const rootKids = IMPROVE_ROWS.map((r, i) => (r[1] === 1 ? i : -1)).filter((i) => i >= 0);
      Y[0] = rootKids.map((i) => Y[i]).reduce((a, b) => a + b, 0) / rootKids.length;
      const links = [];
      Object.keys(kids).forEach((g) => kids[g].forEach((ci) => links.push([Number(g), ci])));
      rootKids.forEach((i) => links.push([0, i]));
      const line = (a, b) => {
        const x1 = LVX[IMPROVE_ROWS[a][1]] + W[IMPROVE_ROWS[a][1]];
        const y1 = Y[a];
        const x2 = LVX[IMPROVE_ROWS[b][1]];
        const y2 = Y[b];
        const mid = (x1 + x2) / 2;
        return h('path', { key: 'l' + a + '-' + b, d: 'M' + x1 + ' ' + y1 + ' H' + mid + ' V' + y2 + ' H' + x2, fill: 'none', stroke: 'rgba(233,241,247,.20)', strokeWidth: .8 });
      };
      const box = (i) => {
        const [label, lv] = IMPROVE_ROWS[i];
        const x = LVX[lv];
        const w = W[lv];
        const y = Y[i] - 6;
        const mk = lv === 2 ? (marks[label] || '') : '';
        return h('g', { key: 'n' + i, style: { cursor: lv === 2 ? 'pointer' : 'default' }, opacity: mk === 'skip' ? 0.35 : 1, onClick: lv === 2 ? function () { cycle(label); } : undefined },
          h('rect', { x, y, width: w, height: 12, fill: 'rgba(5,7,12,.94)', stroke: mk === 'done' ? 'rgba(89,224,143,.6)' : lv === 0 ? 'rgba(255,61,139,.85)' : lv === 1 ? 'rgba(233,241,247,.40)' : 'rgba(233,241,247,.16)' }),
          h('text', { x: x + 4, y: y + 8.6, fill: mk === 'done' ? '#59e08f' : lv === 0 ? '#ff3d8b' : lv === 1 ? '#e9f1f7' : 'rgba(233,241,247,.72)', style: { fontSize: lv === 2 ? 5.6 : 6.4, letterSpacing: '.02em' } }, (mk === 'done' ? '✓ ' : mk === 'skip' ? '× ' : '') + cut(label)));
      };
      const H = cur + 6;
      const groups = rootKids.map((gi) => ({
        name: IMPROVE_ROWS[gi][0],
        items: (kids[gi] || []).map((ci) => IMPROVE_ROWS[ci][0]),
      }));
      const list = h('div', { className: 'nw-imp-list' },
        h('div', { className: 'nw-imp-root' }, '● ' + IMPROVE_ROWS[0][0],
          groups.map((g0) => h('div', { className: 'nw-imp-g', key: g0.name },
            h('div', { className: 'nw-imp-gn' }, '▸ ' + g0.name),
            g0.items.map(function (t, j) {
              const mk = marks[t] || '';
              return h('div', {
                className: 'nw-imp-i' + (mk ? ' mk-' + mk : ''), key: j,
                title: '点一下：已解决 → 不做 → 取消',
                onClick: function () { cycle(t); },
              }, (mk === 'done' ? '✓ ' : mk === 'skip' ? '× ' : '· ') + t);
            })))));
      const body = h('div', { className: 'nw-impwrap', ref: wrapRef },
        compact
          ? list
          : h('svg', { viewBox: '0 0 512 ' + H, preserveAspectRatio: 'xMinYMin meet', className: 'nw-impsvg' },
            links.map(([a, b]) => line(a, b)),
            IMPROVE_ROWS.map((r, i) => box(i))));
      if (p.bare) return body;
      return h('section', { className: 'nw-cell nw-improve' + (p.open ? ' zoom-on' : ''), style: p.style },
        h('div', { className: 'nw-cap' },
          h('span', { className: 'idx' }, p.idx),
          h('b', null, p.title),
          h('span', null, p.sub),
          h('span', { className: 'r', style: { fontSize: 5.6, color: 'var(--dim)' } },
            h('button', { type: 'button', className: 'nw-zoom', onClick: p.onZoom }, p.open ? '还原' : '放大'),
            ' 待改进 ' + (IMPROVE_ROWS.length - 6) + ' 项' +
            (function () {
              const vals = Object.keys(marks).map(function (k) { return marks[k]; });
              const d = vals.filter(function (v) { return v === 'done'; }).length;
              const sk = vals.filter(function (v) { return v === 'skip'; }).length;
              return (d || sk) ? (' · ✓' + d + ' ×' + sk) : '';
            })())),
        body);
    }

    const HOLO_LAYERS = [
      ['入口 ENTRY', [
        ['反射服务.py', 1096, 46, '鉴权 token / 闸 / 常驻 / 队列', '_auth_setting, auth_mode, _read_version, _stop_exists, _legacy_token, _token_ok, _own_dead_keep, _own_load, _own_save, _own_live'],
        ['面板/服务.py', 961, 43, '8813 API：health / model / stats / trace / elements', '_read_version, ver_live, _tokens_now, _bearer, _same_origin, _auth_ok, _ensure_token, log, _title, hwnd_for'],
        ['自检.py', 234, 13, '断言 / 快照比对', 'sh, j, mk_img, veq, vge, vtrue, vhas, vfield, vparse, vhasany'],
      ]],
      ['引擎 ENGINE', [
        ['脊髓统.py', 3208, 89, 'trace / mark / 分类失败 / 软窗口 / 教训', '_trace_id, model_flags, trace_begin, _live, mark, _parse_json_blob, classify_fail, soft_window, lesson_hint, lessons_cmd'],
        ['脊髓.py', 1136, 35, 'CDP / UIA 深度 / 窗口归属 / 端口占用', 'probe_cdp, hwnd_pid, pid_exe, ancestor_pids, listen_owners, window_cdp_info, uia_depth, Win32Focus, win32_foreground'],
        ['脊髓2.py', 620, 20, '并入脊髓统前的旧层', ''],
        ['脊髓教训.py', 260, 6, '教训条目沉淀', ''],
      ]],
      ['感知 · 动作', [
        ['目标.py', 2777, 85, '枚举窗口 / 注册表挑选 / 预算', '_over_budget, _json, _pid_of, enum_windows, pick_window, _exe_of, _reg_mod, _registry_plan, Helper, _get_helper'],
        ['手眼.py', 1178, 49, '抓图 / 变化判据 / ROI', 'log, diff_ratio, changed_coarse_paths, changed_coarse, changed_coarse_roi, _grab_image, grab_array, client_roi, region_judge, capture'],
        ['弧.py', 877, 31, 'PS1 / 入口 / 进程', 'log, ps1, _tmp_begin, _tmp_make, _tmp_cleanup, _tmp_resolve, win_ps, exe_of, find, pid_of'],
        ['动.py', 260, 17, 'SendInput / 移动 / 键', 'gate_check, lock_take, lock_release, pos, move, move_path'],
        ['点并验.py', 252, 7, '点完再验（噪声门）', '_fuse_noise, _thr_from_noise, _rules, _load_noise_state, _save_noise_state, fg_window_title, main'],
        ['点到位.py', 203, 10, '落点校验 / 对话框阻挡', 'fg_title, win_titles, elem_record, episode, fg_class, state_key, click, dialogs_blocking, verify, main'],
      ]],
      ['数据 · 判据', [
        ['卫生.py', 975, 49, '进程存活 / 未保存检测', 'owner_table, owner_block, is_unsaved, title_whitelisted, ours_title, _blocked_by_skip, alive'],
        ['解析器v0.py', 1061, 44, '名字归一 / 候选 / 否决', '_now, _ms, _short, _cand, _node_rect, group_of, _names_of, _norm_name, _name_sim, veto_names'],
        ['路径规划.py', 530, 25, '图 / dijkstra', 'arg, has, load_graph, save_graph, add_node, add_edge, center, seed_ths, dijkstra, plan_to'],
        ['元素库.py', 289, 14, '目标去重 / 合并窗口', '_now, load, targets_of, _target_key, dedupe_targets, add_target, merge_windows, note_window, save, find_item'],
        ['注册表.py', 291, 11, 'exe 归一 / 分区 / 顺序', '_load, norm_exe, norm_cls, _find_window, _infer_zone, _env_state, _plan_for_window, pick_order, _finish, is_over_budget'],
        ['语义.py', 289, 12, 'win32 动作 / 顶层窗口', '_win32_windows, _hwnd_for, _rect4, _state_ok, _wait_state, win32_action, top_windows, pick_pid, pick, walk'],
        ['变化判据.py', 246, 8, '帧差 / 掩膜 / blob', 'rect_for, frames, calibrate, anim_mask, diff_mask, blob_info, max_blob, main'],
        ['闸门.py', 136, 9, '空闲钩子 / 权限', 'api_ok, last_input, mine_ts, mark, perm_allows, hook_idle, check, main'],
        ['闸.py', 99, 3, '标题归一 / 守卫', 'norm_title, sig, Guard'],
      ]],
    ];

    const HOLO_LABS = [
      ['_研究', '~180', '实验 / 探针 / 基准：_dbg_* / _probe_* / 实验_* / 验_* / 统计_*'],
      ['_验收', '12', '验收脚本：_验收_动作模型.py 66KB、_验收_解析器v0.py 25KB 等'],
      ['_test_harden', '9', '加固测试：t_click / t_epoch / t_harden / t_midstop'],
      ['_bak_dpi', '8', 'DPI 备份：反射服务 / 脊髓 / 弧 / 手眼 / 序列 / 自主'],
      ['回放基准', '2', 'collect_snapshot.py / replay_eval.py'],
      ['面板/_测试', '3', '测接口.py 25KB / 审刹车.py 32KB / 自测.py'],
    ];
    const HOLO_DEPS = [
      ['反射服务.py', '脊髓统.py', 1],
      ['反射服务.py', '脊髓.py', 0],
      ['反射服务.py', '目标.py', 0],
      ['反射服务.py', '手眼.py', 0],
      ['反射服务.py', '弧.py', 0],
      ['反射服务.py', '卫生.py', 0],
      ['面板/服务.py', '脊髓统.py', 0],
      ['面板/服务.py', '目标.py', 0],
      ['面板/服务.py', '脊髓.py', 0],
      ['面板/服务.py', '手眼.py', 0],
      ['脊髓统.py', '卫生.py', 0],
      ['脊髓统.py', '元素库.py', 0],
      ['脊髓统.py', '注册表.py', 0],
      ['点并验.py', '动.py', 0],
      ['点并验.py', '手眼.py', 0],
      ['点到位.py', '动.py', 0],
      ['点到位.py', '目标.py', 0],
      ['语义.py', '目标.py', 0],
      ['语义.py', '动.py', 0],
      ['弧.py', '卫生.py', 1],
      ['目标.py', '解析器v0.py', 1],
      ['自检.py', '脊髓统.py', 0],
      ['自检.py', '面板/服务.py', 0],
    ];

    function HoloCell(p) {
      const [tab, setTab] = useState(p.initialTab || 'map');
      const [pick, setPick] = useState('脊髓统.py');
      const [labs, setLabs] = useState(false);
      const [depPick, setDepPick] = useState(null);
      let cur = null;
      HOLO_LAYERS.forEach(([g, items]) => items.forEach((it) => { if (it[0] === pick) cur = it; }));
      const total = HOLO_LAYERS.reduce((a, l) => a + l[1].length, 0);
      const totalDefs = HOLO_LAYERS.reduce((a, l) => a + l[1].reduce((x, it) => x + it[2], 0), 0);

      const mapTab = h('div', { className: 'nw-holo-map' },
        HOLO_LAYERS.map(([gname, items]) => h('div', { key: gname },
          h('div', { className: 'nw-hl' }, gname),
          h('div', { className: 'nw-hlrow' }, items.map((it) => h('div', {
            key: it[0], className: 'nw-hfile' + (pick === it[0] ? ' on' : ''), title: it[3],
            onClick: () => setPick(it[0]),
          }, it[0], h('i', null, it[1] + ' 行 · ' + it[2] + ' def')))))),
        h('div', { className: 'nw-hl', style: { marginTop: 6, cursor: 'pointer' }, onClick: () => setLabs(!labs) },
          (labs ? '▾ ' : '▸ ') + '实验区 LABS · ' + HOLO_LABS.length + ' 个目录（点击展开）'),
        labs ? h('div', { className: 'nw-hlrow' }, HOLO_LABS.map(([d, n, note]) => h('div', {
          key: d, className: 'nw-hfile', title: note,
        }, d, h('i', null, n + ' 个文件')))) : null,
        h('div', { className: 'nw-hdetail' },
          h('div', { style: { color: '#ff3d8b', fontSize: 6 } }, cur ? cur[0] : pick),
          h('div', null, cur ? cur[3] : ''),
          h('div', { className: 'nw-hfn' }, String((cur && cur[4]) || '').split(/[,，、]\s*/).filter(Boolean).map((f, i) => h('code', { key: i }, f)))));

      let depTab = null;
      if (tab === 'deps') {
        const LG = ['入口', '引擎', '感知动作', '数据判据'];
        const pos = {};
        const nodes = [];
        HOLO_LAYERS.forEach(([g, items], lv) => {
          items.forEach((it, i) => {
            const x = 14 + lv * 196;
            const y = 14 + i * 34;
            pos[it[0]] = { x, y };
            nodes.push({ name: it[0], lv, x, y });
          });
        });
        const upSet = {}, downSet = {};
        if (depPick) {
          HOLO_DEPS.forEach(function (e) {
            if (e[1] === depPick) upSet[e[0]] = 1;
            if (e[0] === depPick) downSet[e[1]] = 1;
          });
        }
        const maxRows = Math.max.apply(null, HOLO_LAYERS.map((l) => l[1].length));
        const H2 = 14 + maxRows * 34 + 8;
        const W2 = 14 + 4 * 196 + 118;
        depTab = h('div', { className: 'nw-holo-map' },
          h('div', { className: 'nw-hl' }, depPick
            ? ('上游 ' + (Object.keys(upSet).join(' / ') || '—') + ' → ' + depPick + ' → 下游 ' + (Object.keys(downSet).join(' / ') || '—') + '（再点一次取消）')
            : '调用 / 引用关系 · 实线=实测 import，虚线=推断 · 点节点看上下游'),
          h('svg', { width: W2, height: H2, viewBox: '0 0 ' + W2 + ' ' + H2, className: 'nw-depsvg' },
            HOLO_DEPS.map(([a, b, hard], i) => {
              const A = pos[a], B = pos[b];
              if (!A || !B) return null;
              const x1 = A.x + 108, y1 = A.y + 9, x2 = B.x, y2 = B.y + 9;
              const mid = (x1 + x2) / 2;
              return h('path', {
                key: 'e' + i, d: 'M' + x1 + ' ' + y1 + ' C' + mid + ' ' + y1 + ',' + mid + ' ' + y2 + ',' + x2 + ' ' + y2,
                fill: 'none', stroke: hard ? 'rgba(255,61,139,.75)' : 'rgba(72,232,255,.34)',
                strokeWidth: (depPick && (a === depPick || b === depPick)) ? 1.7 : (hard ? 1.1 : 0.7),
                strokeDasharray: hard ? '' : '2 2',
                opacity: !depPick ? 1 : (a === depPick || b === depPick ? 1 : 0.13),
              });
            }),
            nodes.map((n) => {
              const isSelf = depPick === n.name;
              const isRel = depPick && !isSelf && (upSet[n.name] || downSet[n.name]);
              const fade = depPick && !isSelf && !isRel;
              return h('g', { key: n.name, style: { cursor: 'pointer', opacity: fade ? 0.24 : 1 }, onClick: () => setDepPick(isSelf ? null : n.name) },
              h('rect', { x: n.x, y: n.y, width: 108, height: 18, rx: 1, fill: isSelf ? 'rgba(255,61,139,.22)' : 'rgba(5,7,12,.94)', stroke: isSelf ? 'rgba(255,61,139,.9)' : (isRel ? 'rgba(255,61,139,.55)' : (n.lv === 1 ? 'rgba(72,232,255,.6)' : 'rgba(233,241,247,.24)')) }),
              h('text', { x: n.x + 5, y: n.y + 12, fill: isSelf ? '#ffd0e4' : (isRel ? '#ff9bc4' : (n.lv === 1 ? '#9ff4ff' : 'rgba(233,241,247,.85)')), style: { fontSize: 6.4 } }, n.name));
        })));
      }

      const body = tab === 'map' ? mapTab : depTab;
      if (p.bare) {
        return h('div', { style: { flex: '1 1 0%', minHeight: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' } },
          h('div', { className: 'nw-hltabs' },
            h('button', { type: 'button', className: 'nw-zoom' + (tab === 'map' ? ' on' : ''), onClick: () => setTab('map') }, '结构'),
            h('button', { type: 'button', className: 'nw-zoom' + (tab === 'deps' ? ' on' : ''), onClick: () => setTab('deps') }, '依赖'),
            h('span', { style: { fontSize: 5.2, color: 'rgba(72,232,255,.75)', marginLeft: 4 } }, total + ' 文件 · ' + totalDefs + ' 函数')),
          body);
      }
      return h('section', { className: 'nw-cell nw-holo' + (p.open ? ' zoom-on' : ''), style: p.style },
        h('div', { className: 'nw-cap' },
          h('span', { className: 'idx' }, p.idx),
          h('b', null, p.title),
          h('span', null, p.sub),
          h('span', { className: 'r' },
            h('button', { type: 'button', className: 'nw-zoom', onClick: () => setTab('map') }, '结构'),
            h('button', { type: 'button', className: 'nw-zoom', onClick: () => setTab('deps') }, '依赖'),
            h('button', { type: 'button', className: 'nw-zoom', onClick: p.onZoom }, p.open ? '还原' : '放大'),
            h('span', { style: { fontSize: 5.4, color: 'rgba(72,232,255,.8)', marginLeft: 4 } }, total + ' 文件 · ' + totalDefs + ' 函数'))),
        tab === 'map' ? mapTab : depTab);
    }


    function ViewCell(p) {
      const { geo, kind, idx, title, sub, sel, setSel, open, onZoom, region, kindCn, counts, pulse } = p;
      const [pos, setPos] = useState(null);
      const [map, setMap] = useState(null);
      const baseScale = kind === 'front' ? 1 : kind === 'lat' ? 1.15 : 1.25;
      const [resetTick, setResetTick] = useState(0);
      const [scale, setScale] = useState(baseScale);
      const cnt = (counts && counts[sel]) || 0;
      const KEY = ['C1', 'C5', 'T1', 'T5', 'T9', 'L1', 'L5', 'S'];
      return h('section', { className: 'nw-cell nw-' + kind + (open ? ' zoom-on' : ''), style: p.style },
        h('div', { className: 'nw-cap' },
          h('span', { className: 'idx' }, idx),
          h('b', null, title),
          h('span', null, sub),
          h('span', { className: 'r' }, h('button', {
            type: 'button', className: 'nw-zoom', title: open ? '还原图幅' : '放大这一格',
            onClick: onZoom,
          }, open ? '还原' : '放大'))),
        h('div', { className: 'nw-cv' },
          h(OrthoView, {
            model: geo.model, edges: geo.edges, g: geo.geom, kind, sel,
            onSel: setSel, onPos: setPos, onMap: kind === 'front' ? setMap : undefined,
            isolate: kind === 'top' ? sel : undefined,
            zoom: scale, onZoom: setScale, resetTick,
          }),
          h(SheetOverlay, { pos, sel, region, kindCn, narrow: p.narrow }),
          kind === 'front' && map ? h('div', { className: 'nw-rulerbox' },
            geo.model.parts.filter((q) => q.id !== 'Cord').map((q) => {
              const m = map[q.id];
              if (!m) return null;
              const isK = KEY.indexOf(q.id) >= 0;
              const top = (m.y * 100) + '%';
              return h(React.Fragment, { key: q.id },
                h('span', { className: 'nw-tick' + (isK ? ' k' : ''), style: { top, left: '1.2%' } }),
                h('span', { className: 'nw-tick' + (isK ? ' k' : ''), style: { top, left: '95%' } }),
                (isK || !p.narrow) ? h('span', { className: 'nw-ticklbl' + (isK ? ' k' : ''), style: { top, left: '3.4%' } }, q.id) : null,
                (isK || !p.narrow) ? h('span', { className: 'nw-ticklbl' + (isK ? ' k' : ''), style: { top, left: '88.6%' } }, q.id) : null);
            })) : null,
          h('div', { className: 'nw-lbl' },
            h('b', null, sel + ' · ' + partCn(sel)),
            h('i', null, (region || '') + ' · ' + (kindCn || '')),
            h('s', { className: 'fn', title: segFunc(sel) }, (ANAT_ACTION[sel] ? '★ ' : '') + segShort(sel)),
            h('s', { className: 'fn2' }, segFunc(sel)),
            h('s', null, 'REC ' + cnt + ' · 刺激 ' + (pulse || 0))),
          h('div', { className: 'nw-scalebar' }, '1:' + (1 / scale).toFixed(2) + ' ', h('i', null)),
          h('div', { className: 'nw-zoomctl' },
            h('button', { type: 'button', title: '放大', onClick: () => setScale(Math.max(0.55, +(scale / 1.15).toFixed(3))) }, '+'),
            h('span', null, (1 / scale).toFixed(2) + '×'),
            h('button', { type: 'button', title: '缩小', onClick: () => setScale(Math.min(2.6, +(scale * 1.15).toFixed(3))) }, '−'),
            h('button', { type: 'button', className: 'rst', title: '滚轮平移 · 双击复位', onClick: () => { setScale(baseScale); setResetTick((x) => x + 1); } }, '复位'))));
    }

    function BomTap(p) {
      const { items, sel, setSel, from, to, winN } = p;
      return h('div', { className: 'nw-bomtap' },
        h('div', { className: 'nw-cap' }, h('span', { className: 'idx' }, 'BOM'), h('b', null, '零件表'), h('span', null, from + '–' + to), p.right || null),
        h('div', { style: { flex: 1, minHeight: 0, overflow: 'auto' } },
          h('table', { className: 'nw-bom' },
            h('thead', null, h('tr', null,
              h('th', { style: { width: 33 } }, '编号'),
              h('th', null, '名称'),
              h('th', { style: { width: 62 } }, '功能'),
              h('th', { style: { width: 28, textAlign: 'right' } }, 'REC'))),
            h('tbody', null, items.map((it) => h('tr', {
              key: it.id, className: sel === it.id ? 'on' : '', onClick: () => setSel(it.id),
              title: it.id + ' · ' + partCn(it.id) + ' · ' + segShort(it.id) + (ANAT_ACTION[it.id] ? ('（★ ' + ANAT_ACTION[it.id].label + '）') : '') + '\n' + segFunc(it.id) + '\nREC = 该节对应动词在最近 ' + (winN || '?') + ' 条 trace 中的次数',
            },
              h('td', { className: 'pid' }, it.id),
              h('td', null, partCn(it.id)),
              h('td', { className: 'pk' }, segShort(it.id)),
              h('td', { className: 'pc' }, String(it.n || 0))))))));
    }

    // 选中节段的作用条：神经功能 + 可施加的作用
    function SegBar(p) {
      const { sel, region, kindCn, act, rec, onStim, onRun, onRec } = p;
      return h('div', { className: 'nw-seg' },
        h('span', { className: 'sid' }, sel),
        h('b', null, partCn(sel)),
        h('span', null, (region || '') + ' · ' + (kindCn || '')),
        h('span', { className: 'fn' }, segFunc(sel)),
        h('span', { className: 'r' },
          act ? h('span', { style: { color: 'var(--mg)' } }, '★ ' + act.name + ' · ' + act.label) : h('span', { style: { color: 'var(--dim)' }, title: '该节功能：' + segShort(sel) + '（没有可直接执行的动作）' }, '无绑定动作'),
          h('span', null, 'REC ' + rec),
          h('button', { type: 'button', className: 'nw-btn', onClick: onStim, title: '只闪一下，不发请求、不点屏幕' }, '刺激（模拟）'),
          act ? h('button', { type: 'button', className: 'nw-btn', onClick: onRun }, '执行') : null,
          h('button', { type: 'button', className: 'nw-btn', onClick: onRec }, '看记录')));
    }

    function ReadGrid(p) {
      return h('div', { className: 'nw-readgrid' }, p.cells.map((x) => h('div', {
        key: x.k, className: 'nw-readcell', onClick: x.onClick, title: x.t || x.k,
      },
        h('span', null, x.k),
        h('b', { className: x.mg ? 'mg' : '' }, x.v))));
    }

    function DiagBand(p) {
      const dg = (label, val, tone, barPct, title, cls) => h('div', { className: 'nw-dg' + (tone ? ' ' + tone : '') + (cls ? ' ' + cls : ''), title: title || label },
        h('span', null, label),
        h('b', null, val),
        barPct == null ? null : h('i', { className: 'bar' }, h('u', { style: { width: Math.max(0, Math.min(100, Number(barPct))) + '%' } })));
      const on = !!(p.health && p.health.ok);
      const eng = p.health && p.health.engine ? p.health.engine : '—';
      const clickTone = p.clickReal == null ? '' : (p.clickReal.ok && p.clickReal.total ? (p.clickReal.ok / p.clickReal.total * 100 < 70 ? 'mg' : 'ok') : '');
      const clickPct = p.clickReal && p.clickReal.total ? Math.round(p.clickReal.ok / p.clickReal.total * 100) : null;
      const ver = (p.health && (p.health.spine_version || p.health.version)) || '—';
      const rver = (p.reflex && p.reflex.version) || '';
      const verTxt = rver && rver !== ver ? ver + ' / 8811 ' + rver : ver;
      const verTone = rver && ver !== '—' && rver !== ver ? 'mg' : null;
      return h('div', { className: 'nw-diag' },
        h('div', { className: 'nw-diag-h' }, h('b', null, 'DIA'), h('s', null, '诊断')),
        h('div', { className: 'nw-diag-b' },
          dg('引擎', on ? eng : '离线', on ? 'ok' : 'mg', null, '脊髓统引擎'),
          dg('在线', on ? '8813' : '—', on ? 'ok' : 'mg', null, '面板服务端口', 'hide'),
          dg('放电率', p.rate == null ? '—' : p.rate + '%', p.rate == null ? '' : (p.rate >= 95 ? 'ok' : 'mg'), p.rate == null ? 0 : p.rate, '全量动作成功率'),
          dg('真实点击', clickPct == null ? '—' : clickPct + '%', clickTone, clickPct, p.clickReal ? ('click_real ' + p.clickReal.ok + '/' + p.clickReal.total) : 'click_real 无数据', 'hide'),
          dg('P50', fmtMs(p.p50), null, null, '短动作中位耗时', 'hide'),
          dg('P95', fmtMs(p.p95), null, null, '短动作 P95', 'hide'),
          dg('元素', String(p.elements == null ? '—' : p.elements), null, null, '突触库元素', 'hide'),
          dg('反射', String(p.arcCount == null ? '—' : p.arcCount), null, null, '习得反射', 'hide'),
          dg('STOP', p.stop ? '已抑制' : '正常', p.stop ? 'mg' : 'ok', null, '急停状态'),
          dg('GATE', p.gate ? '放行' : '占用', p.gate ? 'ok' : 'mg', null, '稳态门', 'hide'),
          dg('空闲', p.idleTxt || '—', null, null, '引擎空闲时长', 'hide'),
          dg('版本', verTxt, verTone, null, '8813 引擎 / 8811 反射服务（不一致标红；重启 8811 可对齐）', 'hide')),
        h('div', { className: 'nw-diag-r' },
          p.staleSec === -1 ? h('span', { className: 'nw-lnk mg', title: '8813 一直没有成功响应' }, '数据未连接 ›') : null,
          p.staleSec > 12 ? h('span', { className: 'nw-lnk mg', title: '最近一次成功读取距今；引擎无响应时保留旧值' }, '数据过期 ' + p.staleSec + 's ›') : null,
          ));
    }

    function TitleBlock(p) {
      return h('div', { className: 'nw-title' },
        h('div', null, h('span', null, 'TITLE 图名'), h('b', null, '脊髓控制台 · 神经工程图')),
        h('div', null, h('span', null, 'DWG NO.'), h('b', null, 'NS-3D-001')),
        h('div', null, h('span', null, 'VERSION'), h('b', null, 'v' + VER)),
        h('div', null, h('span', null, 'SCALE 比例'), h('b', null, '1:1')),
        h('div', null, h('span', null, 'DATE'), h('b', null, p.date)),
        h('div', { className: 'grow' }, h('span', null, 'PROJECTION / SOURCE'),
          h('b', null, '第一角投影 · 正位/侧位/轴位 A-A ｜ 真网格 BodyParts3D 26 部件 ｜ 脊髓 CC BY-SA 2.1 Japan (DBCLS)')));
    }

    // ---------------- 图纸主组件 ----------------
    function DrawingSheet(props) {
      const { ctl, armed, setArmed, live, traces, stats, health, reflex, stop, note, win, setWin, pf, runPreflight, pfBusy, openPage, doSpine, locate, refresh, healthErr, setStop, staleSec } = props;
      const [geo, setGeo] = useState(null);
      const [geoNonce, setGeoNonce] = useState(0);
      const [sel, setSel] = useState('T6');
      const [zoom, setZoom] = useState(null);
      const [log, setLog] = useState([]);
      const [pulse, setPulse] = useState(0);
      const [arcCount, setArcCount] = useState(null);
      const [cols, setCols] = useState([1.35, 1, 0.92, 1]);
      useEffect(() => {
        let dead = false;
        api.get('/api/arcs').then((d) => {
          if (!dead && d && d.ok) setArcCount(((d.arcs) || []).length);
        }).catch(() => {});
        return () => { dead = true; };
      }, []);
      const [footH, setFootH] = useState(0.62);
      const [splitV, setSplitV] = useState(0.50);
      const [splitD, setSplitD] = useState(0.76);
      const [vis, setVis] = useState({ front: true, lat: true, top: true, diag: false });
      const [arrange, setArrange] = useState('stack');
      const [narrow, setNarrow] = useState(false);
      const bodyRef = useRef(null);
      const dragRef = useRef(null);

      useEffect(() => {
        const el = bodyRef.current;
        if (!el || typeof ResizeObserver === 'undefined') return undefined;
        const ro = new ResizeObserver((es) => {
          const w = (es[0] && es[0].contentRect && es[0].contentRect.width) || 0;
          setNarrow(w > 0 && w < 900);
        });
        ro.observe(el);
        return () => ro.disconnect();
      }, [geo]);
      const toggleVis = (k) => {
        const next = Object.assign({}, vis, { [k]: !vis[k] });
        if (!next.front && !next.lat && !next.top && !next.diag) {
          ctl.say('至少留一个视图；点「正位」能加回来');
          return;
        }
        if (zoom && !next[zoom]) setZoom(null);
        setVis(next);
      };

      useEffect(() => {
        const move = (e) => {
          const d = dragRef.current;
          const el = bodyRef.current;
          if (!d || !el) return;
          const rect = el.getBoundingClientRect();
          if (d.kind === 'col') {
            const sum = d.cols[0] + d.cols[1] + d.cols[2];
            const dx = (e.clientX - d.x) / Math.max(1, rect.width) * sum;
            const a = Math.max(0.30, d.cols[d.i] + dx);
            const b = Math.max(0.30, d.cols[d.i + 1] - dx);
            const next = d.cols.slice();
            next[d.i] = Math.round(a * 100) / 100;
            next[d.i + 1] = Math.round(b * 100) / 100;
            setCols(next);
          } else if (d.kind === 'vsplit') {
            const viewH = 1 / (1 + d.foot * 1.1);
            const delta = ((e.clientY - d.y) / Math.max(1, rect.height)) / Math.max(0.2, viewH);
            setSplitV(Math.max(0.20, Math.min(0.80, Math.round((d.split - delta) * 100) / 100)));
          } else if (d.kind === 'vsplit2') {
            const viewH = 1 / (1 + d.foot * 1.1);
            const delta = ((e.clientY - d.y) / Math.max(1, rect.height)) / Math.max(0.2, viewH);
            setSplitD(Math.max(0.12, Math.min(0.88, Math.round((d.split - delta) * 100) / 100)));
          } else {
            const dy = (e.clientY - d.y) / Math.max(1, rect.height);
            setFootH(Math.max(0.22, Math.min(0.95, Math.round((d.foot - dy * 1.4) * 100) / 100)));
          }
        };
        const up = () => { dragRef.current = null; };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        return () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
      }, []);


      useEffect(() => {
        let dead = false;
        fetch(API + '/api/model', { cache: 'no-store' })
          .then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
          .then((buf) => {
            if (dead) return;
            const t0 = performance.now();
            const model = parseSpineBin(buf);
            const edges = buildEdges(model);
            const g = geomOf(model);
            if (dead) return;
            setGeo({ model, edges, geom: g, ms: Math.round(performance.now() - t0) });
          })
          .catch((e) => { if (!dead) setGeo({ err: String((e && e.message) || e) }); });
        return () => { dead = true; };
      }, []);

      const stages = (live && live.stages) || [];
      const last = stages.length ? stages[stages.length - 1] : null;
      const okCount = (traces || []).filter((t) => t.ok).length;
      const rate = stats && stats.total ? Math.round((stats.rate || 0) * 100) : null;
      const p50 = stats && stats.ms_p50 != null ? stats.ms_p50 : null;
      const recTotal = stats && stats.total != null ? stats.total : null;
      const models = (health && health.models) || {};
      const receptor = Object.keys(models).filter((k) => models[k]).length;
      const mAll = Object.keys(models).length;
      const p50note = stats
        ? ('P50 只统计 ' + (stats.ms_samples || 0) + ' 条短动作；长动作 ' + (stats.long_excluded || 0) + ' 条未计入（全量 ' + (stats.total || 0) + '）')
        : 'P50 统计未加载';
      const clickReal = stats && stats.by_kind && stats.by_kind.click_real ? stats.by_kind.click_real : null;
      const idleMs = health && health.idle_ms != null ? health.idle_ms : null;
      const idleTxt = idleMs == null ? '—' : idleMs < 60000 ? Math.round(idleMs / 1000) + 's' : idleMs < 3600000 ? (idleMs / 60000).toFixed(1) + 'm' : (idleMs / 3600000).toFixed(1) + 'h';

      const model = geo && geo.model;
      const part = model ? model.parts.find((q) => q.id === sel) : null;
      const region = typeof anatRegion === 'function' ? anatRegion(sel) : '';
      const kindCn = partKindCn(part ? part.kind : 'bone');
      const action = (typeof ANAT_ACTION !== 'undefined' && ANAT_ACTION) ? ANAT_ACTION[sel] : null;

      // 每节 REC = 该节对应动词在最近 traces.length 条 trace 里的次数（窗口真实计数；以前按不存在的 trace.slot 恒 0）
      const VERB_OF = {
        C1: ['status', 'preflight', 'vitals', 'models'],
        C2: [], C3: [], C4: ['elements'], C5: ['see'], C6: ['icons'], C7: ['find'],
        T1: ['gate'], T2: [], T3: [], T4: [],
        T5: ['click', 'rclick', 'dbl', 'drag', 'hover', 'type', 'key', 'scroll'],
        T6: [], T7: [], T8: [], T9: ['observe', 'wait'], T10: [], T11: [], T12: [],
        L1: ['learn'], L2: ['elements'], L3: ['arc'], L4: ['plan'], L5: [], S: [], Cord: null,
      };
      const counts = {};
      // 没有对应动词的节，REC 显示「—」而不是假的 0
      Object.keys(VERB_OF).forEach((k) => { if (VERB_OF[k] !== null && (VERB_OF[k] || []).length === 0) counts[k] = '—'; });
      (traces || []).forEach((t) => {
        const v = t && t.verb;
        if (!v) return;
        Object.keys(VERB_OF).forEach((k) => {
          if (VERB_OF[k] === null || (VERB_OF[k] || []).indexOf(v) >= 0) counts[k] = (counts[k] || 0) + 1;
        });
      });

      const stimulate = () => {
        setPulse((n) => n + 1);
        setLog((prev) => [sel + ' 刺激', ...prev].slice(0, 3));
        ctl.say('已施加模拟刺激：' + sel + '（不触发真实动作）');
      };
      const runAction = () => {
        if (!action) return ctl.say('该节段没有关联作用');
        ctl.say('执行关联作用：' + action.name + ' · ' + action.label);
        if (sel === 'C5' && locate) locate('input_box');
        else if (sel === 'T1') doSpine('gate', {}, '查让位闸', { readonly: true });
        else if (sel === 'T5') openPage('live');
        else if (sel === 'T9') openPage('timeline');
        else if (sel === 'L2') openPage('elements');
      };

      const _now = new Date();
      const dateStr = _now.getFullYear() + '-' + String(_now.getMonth() + 1).padStart(2, '0') + '-' + String(_now.getDate()).padStart(2, '0');

      if (!geo) return h('div', { className: 'nw-sheet' },
          h(SafeBar, { stage: last && last.name, p50, p50note, rec: recTotal, health, armed, setArmed, stop, setStop }),
          h(MetaBar, { win, setWin, pf, runPreflight, pfBusy, refresh }),
          h('div', { className: 'nw-loading' }, '图纸生成中 · 载入真实网格 spine.bin'),
          note && note.ok === false ? h('div', { className: 'nw-note bad' }, '动作失败：' + (note.why || '引擎未说明原因')) : null,
          h(TitleBlock, { date: dateStr }));

      if (geo.err) return h('div', { className: 'nw-sheet' },
          h(SafeBar, { stage: last && last.name, p50, p50note, rec: recTotal, health, armed, setArmed, stop, setStop }),
          h(MetaBar, { win, setWin, pf, runPreflight, pfBusy, refresh }),
          note && note.ok === false ? h('div', { className: 'nw-note bad' }, '动作失败：' + (note.why || '引擎未说明原因')) : null,
          h('div', { className: 'nw-errbox' },
            h('div', null, '网格载入失败：' + geo.err),
            h('div', { style: { fontSize: 8, color: 'var(--dim)', letterSpacing: '.1em' } }, '检查 8813 与 /dsh-spine/api/model'),
            h('button', { type: 'button', className: 'nw-btn', onClick: () => { setGeo(null); setGeoNonce((n) => n + 1); refresh(); } }, '重新载入网格')),
          h(TitleBlock, { date: dateStr }));

      const parts = model.parts;
      const half = Math.ceil(parts.length / 2);
      const bomItems = (a) => a.map((q) => ({ id: q.id, kind: q.kind, n: counts[q.id] || 0 }));
      const toggle = (k) => setZoom((z) => (z === k ? null : k));

      const viewDefs = [
        ['front', '1', '正位', 'FRONT · AP'],
        ['lat', '2', '侧位', 'LATERAL'],
        ['top', '3', '轴位', 'SECTION A-A · ' + sel],
        ['diag', '4', '诊断', 'DIAGNOSTIC · 指标/改进/代码'],
      ];
      const visKeys = viewDefs.filter((d) => vis[d[0]]);
      const n = visKeys.length || 1;
      const G = '5px';
      const rmin = n >= 4 ? 'minmax(104px,' : 'minmax(0,';
      const layout = (() => {
        const noH = { handles: [] };
        if (zoom) {
          return Object.assign({
            cols: 'minmax(0,1fr)', rows: 'minmax(0,1fr)',
            cell: () => ({ gridColumn: '1', gridRow: '1' }), foot: { display: 'none' },
          }, noH);
        }
        if (narrow) {
          const rowsArr = [];
          const handles = [];
          visKeys.forEach((d, i) => {
            rowsArr.push(rmin + '1fr)');
            if (i < n - 1) rowsArr.push(G);
          });
          rowsArr.push(G);
          rowsArr.push('minmax(0,.85fr)');
          handles.push({ key: 'foot', kind: 'row', cls: 'nw-gt h', style: { gridColumn: '1', gridRow: String(2 * n) } });
          return Object.assign({
            cols: 'minmax(0,1fr)',
            rows: rowsArr.join(' '),
            cell: (i) => ({ gridColumn: '1', gridRow: String(2 * i + 1) }),
            foot: { gridColumn: '1', gridRow: String(2 * n + 1) },
          }, { handles });
        }
        if (arrange === 'stack' && n > 1) {
          const restN = n - 1;
          const rowsArr = [];
          const handles = [];
          const wt = (k) => (k === 'lat' ? 1.0 : k === 'top' ? 0.62 : k === 'diag' ? 1.95 : 0.8);
          if (restN === 1) {
            rowsArr.push('minmax(0,1fr)');
          } else {
            const first = Math.min(0.75, Math.max(0.3, splitV));
            const r = 1 - first;
            if (restN === 2) {
              rowsArr.push(rmin + first.toFixed(4) + 'fr)');
              rowsArr.push(G);
              rowsArr.push(rmin + r.toFixed(4) + 'fr)');
            } else {
              const d = Math.min(0.88, Math.max(0.12, splitD));
              rowsArr.push(rmin + first.toFixed(4) + 'fr)');
              rowsArr.push(G);
              rowsArr.push(rmin + (r * (1 - d)).toFixed(4) + 'fr)');
              rowsArr.push(G);
              rowsArr.push(rmin + (r * d).toFixed(4) + 'fr)');
            }
          }
          rowsArr.push(G);
          rowsArr.push('minmax(0,' + (footH * 1.1) + 'fr)');
          const viewRows = restN === 1 ? 1 : 2 * restN - 1;
          handles.push({ key: 'col', kind: 'col', cls: 'nw-gt v', style: { gridColumn: '2', gridRow: '1/' + (viewRows + 1) } });
          if (restN > 1) handles.push({ key: 'vsplit', kind: 'vsplit', cls: 'nw-gt h', style: { gridColumn: '3', gridRow: '2' } });
          if (restN > 2) handles.push({ key: 'vsplit2', kind: 'vsplit2', cls: 'nw-gt h', style: { gridColumn: '3', gridRow: '4' } });
          handles.push({ key: 'foot', kind: 'row', cls: 'nw-gt h', style: { gridColumn: '1/-1', gridRow: String(viewRows + 1) } });
          return Object.assign({
            cols: 'minmax(0,' + cols[0] + 'fr) ' + G + ' minmax(0,' + cols[1] + 'fr)',
            rows: rowsArr.join(' '),
            cell: (i) => (i === 0
              ? { gridColumn: '1', gridRow: '1/' + (viewRows + 1) }
              : { gridColumn: '3', gridRow: restN === 1 ? '1/' + (viewRows + 1) : String(2 * i - 1) }),
            foot: { gridColumn: '1/-1', gridRow: String(viewRows + 2) },
          }, { handles, scroll: n >= 4 });
        }
        const colArr = [];
        const handles = [];
        for (let i = 0; i < n; i++) {
          colArr.push('minmax(0,' + (n === 2 ? (i === 0 ? cols[0] : cols[1]) : cols[i]) + 'fr)');
          if (i < n - 1) colArr.push(G);
        }
        for (let i = 0; i < n - 1; i++) {
          handles.push({ key: 'c' + i, kind: 'col', i, cls: 'nw-gt v', style: { gridColumn: String(2 * i + 2), gridRow: '1' } });
        }
        handles.push({ key: 'foot', kind: 'row', cls: 'nw-gt h', style: { gridColumn: '1/-1', gridRow: '2' } });
        return Object.assign({
          cols: colArr.join(' '),
          rows: 'minmax(0,1fr) ' + G + ' minmax(0,' + footH + 'fr)',
          cell: (i) => ({ gridColumn: String(2 * i + 1), gridRow: '1' }),
          foot: { gridColumn: '1/-1', gridRow: '3' },
        }, { handles });
      })();

      return h('div', { className: 'nw-sheet' + (narrow ? ' narrow' : '') },
        h('span', { className: 'nw-corner tl' }, 'N'),
        h('span', { className: 'nw-corner tr' }, 'A1'),
        h('span', { className: 'nw-corner bl' }, 'SHEET 1/1'),
        h('span', { className: 'nw-corner br' }, 'B4'),
        h(SafeBar, { stage: last && last.name, p50, p50note, rec: recTotal, health, armed, setArmed, stop, setStop }),
        h(MetaBar, {
          win, setWin, pf, runPreflight, pfBusy, refresh,
          vis, onToggle: toggleVis, arrange, onArrange: setArrange,
        }),
        h('div', { className: 'nw-hdrx' },
        note && note.ok === false ? h('div', { className: 'nw-note bad' }, '动作失败：' + (note.why || '引擎未说明原因')) : null,
        pf && (pf.checks || []).some((c) => c && c.ok === false)
          ? h('div', { className: 'nw-note bad' }, '核对阻断：' + (pf.checks || []).filter((c) => c && c.ok === false).map((c) => (c.name || c.k || c.id || '检查') + '（' + (c.why || c.detail || '未通过') + '）').join('；'))
          : null,
        h(DiagBand, {
          health, reflex, rate, p50, p95: stats && stats.ms_p95, elements: health && health.elements,
          stop, gate: health && health.gate, arcCount, clickReal, idleTxt, staleSec,
          onPage: openPage,
        })),
        h('div', {
          ref: bodyRef,
          className: 'nw-body' + (zoom ? ' zoom' : '') + (layout.scroll ? ' scrolly' : ''),
          style: { gridTemplateColumns: layout.cols, gridTemplateRows: layout.rows },
        },
          visKeys.map(([k, idx, title, sub], i) => (k === 'diag'
            ? h(DiagCell, {
              key: k, idx, title, sub, style: layout.cell(i), narrow,
              health, rate, p50, p95: stats && stats.ms_p95, elements: health && health.elements,
              stop, gate: health && health.gate, arcCount, clickReal, idleTxt, onPage: openPage,
              stats, reflex, staleSec,
              sel, counts, recTotal: stats && stats.total,
              open: zoom === k, onZoom: () => toggle(k),
            })
              : h(ViewCell, {
                key: k, geo, kind: k, idx, title, sub, sel, setSel,
                open: zoom === k, onZoom: () => toggle(k), region, kindCn, counts, pulse,
                style: layout.cell(i), narrow,
              }))),
          h('div', { className: 'nw-footwrap', style: layout.foot },
            narrow
              ? h(BomTap, { items: bomItems(parts), sel, setSel, from: '1', to: String(parts.length), winN: (traces || []).length, })
              : h(React.Fragment, null,
                h(BomTap, { items: bomItems(parts.slice(0, half)), sel, setSel, from: '1', to: String(half), winN: (traces || []).length }),
                h(BomTap, { items: bomItems(parts.slice(half)), sel, setSel, from: String(half + 1), to: String(parts.length), winN: (traces || []).length })),
            h('div', { className: 'nw-readwrap' },
              h('div', { className: 'nw-cap' }, h('span', { className: 'idx' }, 'DAT'), h('b', null, '读数'), h('span', null, 'LIVE')),
              h(ReadGrid, {
                cells: [
                  { k: '放电率 FIRING', v: rate == null ? '—' : rate + '%', mg: rate != null && rate < 95, onClick: () => openPage('stats'), t: 'stats 全量口径；<95% 洋红，打开放电率' },
                  { k: 'P50 耗时', v: fmtMs(p50), onClick: () => openPage('timeline'), t: p50note },
                  { k: '记录 TRACE', v: recTotal == null ? '—' : String(recTotal), onClick: () => openPage('timeline'), t: '全量 stats 条数；记录页展示最近 60 条' },
                  { k: '突触 SYNAPSE', v: String(health ? health.elements : '?'), onClick: () => openPage('elements'), t: '打开突触库' },
                  { k: '受体 RECEPTOR', v: health ? (mAll ? receptor + '/' + mAll : '—') : '—', onClick: () => openPage('health'), t: '有突触权重的受体 / 全部受体' },
                  { k: '抑制 STOP', v: stop ? '已抑制' : '正常', mg: !!stop, onClick: () => openPage('health'), t: '打开稳态' },
                  { k: '习得反射 ARC', v: arcCount == null ? '—' : String(arcCount), onClick: () => openPage('arcs'), t: '打开习得反射' },
                  { k: '稳态 GATE', v: health ? (health.gate ? '放行' : '占用') : '—', mg: health ? !health.gate : false, onClick: () => openPage('health'), t: '打开稳态' },
                  { k: '真实点击 CLICK', v: clickReal && clickReal.total ? Math.round((clickReal.ok || 0) / clickReal.total * 100) + '%' : '—', mg: clickReal && clickReal.total ? (clickReal.ok / clickReal.total) < 0.7 : false, onClick: () => openPage('stats'), t: clickReal ? ('click_real ' + clickReal.ok + '/' + clickReal.total + ' 成功') : 'click_real 未统计' },
                  { k: '空闲 IDLE', v: idleTxt, onClick: () => openPage('health'), t: '距上次动作 ' + (idleMs == null ? '未知' : idleMs + 'ms') },
                ],
              }))),
          (layout.handles || []).map((hd) => h('div', {
            key: hd.key,
            className: hd.cls,
            style: hd.style,
            title: hd.kind === 'row' ? '拖动调整零件表高度' : hd.kind === 'vsplit' ? '拖动调整侧位/轴位上下分界' : '拖动调整左右分界',
            onPointerDown: (e) => {
              e.preventDefault();
              if (hd.kind === 'row') dragRef.current = { kind: 'row', y: e.clientY, foot: footH };
              else if (hd.kind === 'vsplit') dragRef.current = { kind: 'vsplit', y: e.clientY, split: splitV, foot: footH };
          else if (hd.kind === 'vsplit2') dragRef.current = { kind: 'vsplit2', y: e.clientY, split: splitD, foot: footH };
              else dragRef.current = { kind: 'col', i: hd.i || 0, x: e.clientX, cols: cols.slice() };
            },
          }))),
        h(TitleBlock, { date: dateStr }));
    }

    // ---------------- 图纸放大页（页头图签 + 表格，不用卡片） ----------------
    function SheetPage(p) {
      return h('div', { className: 'nw-page' },
        h('div', { className: 'nw-page-hd' },
          h('span', { className: 'idx' }, 'SHEET'),
          h('b', null, p.title),
          h('span', null, p.sub || ''),
          h('span', { className: 'r' }, p.right || null)),
        h('div', { className: 'nw-page-bd' }, p.children));
    }

    function PTab(p) {
      return h('table', { className: 'nw-ptab' },
        h('thead', null, h('tr', null, p.cols.map((c) => h('th', {
          key: c.k, style: c.w ? { width: c.w } : undefined, className: c.num ? 'num' : '',
        }, c.label)))),
        h('tbody', null, p.rows.length ? p.rows.map((r, i) => h('tr', {
          key: r.key != null ? r.key : i, className: r.on ? 'on' : '', onClick: r.onClick, style: r.onClick ? { cursor: 'pointer' } : undefined,
        }, (r.cells || []).map((c, j) => h('td', {
          key: j, className: (p.cols[j] && p.cols[j].num ? 'num ' : '') + (typeof c === 'object' && c && c.cls ? c.cls : ''),
        }, typeof c === 'object' && c && c.text != null ? c.text : c)))) : h('tr', null, h('td', { colSpan: p.cols.length, className: 'dim' }, p.empty || '没有数据'))));
    }

    function SheetStats(p) {
      const [tVerb, setTVerb] = useState('');
      const [st, setSt] = useState(null);
      const [err, setErr] = useState('');
      const [trend, setTrend] = useState(null);
      useEffect(() => {
        let dead = false;
        api.get('/api/trace?n=400').then((d) => {
          if (dead) return;
          if (d && d.ok) setTrend(d.items || []);
        }).catch(() => {});
        return () => { dead = true; };
      }, []);
      useEffect(() => {
        let dead = false;
        api.get('/api/stats').then((d) => {
          if (dead) return;
          if (d && d.ok) setSt(d); else setErr((d && d.why) || '读取失败');
        }).catch((e) => { if (!dead) setErr(String((e && e.message) || e)); });
        return () => { dead = true; };
      }, []);
      const total = st && st.total != null ? st.total : 0;
      const okN = st && st.ok_count != null ? st.ok_count : 0;
      const rate = st && st.rate != null ? Math.round(st.rate * 1000) / 10 : 0;
      const byKind = (st && st.by_kind) || {};
      const kinds = Object.keys(byKind).sort((a, b) => (byKind[b].total || 0) - (byKind[a].total || 0));
      const tp = (function () {
        const arr = (trend || []).filter((r) => r && r.ts && (!tVerb || r.verb === tVerb));
        if (arr.length < 10) return [];
        const by = {};
        arr.forEach((r) => { const hk = Math.floor(r.ts / 3600000); (by[hk] = by[hk] || []).push(r); });
        return Object.keys(by).map(Number).sort((a, b) => a - b).map((hk) => {
          const rows = by[hk];
          const ok = rows.filter((r) => r.ok).length;
          const ms = rows.filter((r) => r.ms != null).map((r) => r.ms).sort((a, b) => a - b);
          return { hk: hk, n: rows.length, rate: rows.length ? ok / rows.length : 0, p50: ms.length ? ms[Math.floor(ms.length / 2)] : 0 };
        });
      })();
      const verbFilters = h('div', { className: 'nw-verbrow' },
        h('span', { className: 'cap' }, '筛选 VERB'),
        ['', 'find', 'click', 'see', 'vision-watch'].map((v) => h('button', {
          key: v || 'all', type: 'button',
          className: 'nw-zoom' + (tVerb === v ? ' on' : ''),
          onClick: () => setTVerb(v),
        }, v || '全部')),
        h('span', { className: 'hint' }, '按动词过滤下面趋势与分桶'));
      const trendSvg = (function () {
        if (tp.length < 2) return h('div', { className: 'nw-note' }, '趋势：' + (tVerb ? '「' + tVerb + '」' : '') + '最近样本不足（跑一阵再来看）。');
        const W = 1000, H = 120, PAD = 16;
        const maxP = Math.max.apply(null, tp.map((x) => x.p50)) || 1;
        const px = (i) => PAD + (W - PAD * 2) * (tp.length === 1 ? 0.5 : i / (tp.length - 1));
        const yR = (v) => H - PAD - (H - PAD * 2) * v;
        const yP = (v) => H - PAD - (H - PAD * 2) * (v / maxP);
        const line = (fn) => tp.map((x, i) => (i ? 'L' : 'M') + px(i).toFixed(1) + ' ' + fn(x).toFixed(1)).join(' ');
        return h('div', { className: 'nw-trend' },
          h('div', { className: 'nw-cap' },
            h('span', null, '趋势 TREND · 按小时'),
            h('span', { className: 'r' }, tp.length + ' 小时 · 样本 ' + tp.reduce((a, x) => a + x.n, 0))),
          h('svg', { viewBox: '0 0 ' + W + ' ' + H, className: 'nw-trendsvg' },
            h('line', { x1: PAD, y1: yR(1), x2: W - PAD, y2: yR(1), stroke: 'rgba(233,241,247,.14)', strokeWidth: 1 }),
            h('line', { x1: PAD, y1: yR(0), x2: W - PAD, y2: yR(0), stroke: 'rgba(233,241,247,.14)', strokeWidth: 1 }),
            h('text', { x: PAD, y: yR(1) - 4, fill: 'rgba(233,241,247,.5)', fontSize: 9 }, '成功率 100%'),
            h('path', { d: line((x) => yR(x.rate)), fill: 'none', stroke: '#9fe8c4', strokeWidth: 1.6 }),
            h('path', { d: line((x) => yP(x.p50)), fill: 'none', stroke: '#ff3d8b', strokeWidth: 1.2, strokeDasharray: '3 2' }),
            h('text', { x: W - PAD, y: 12, fill: 'rgba(255,61,139,.75)', fontSize: 9, textAnchor: 'end' }, 'P50 峰值 ' + fmtMs(maxP))),
          h('div', { className: 'nw-note' }, '实线=每小时成功率（左轴 0–100%）；虚线=每小时 P50 耗时（按峰值缩放）。数据源 /api/trace?n=400。'));
      })();
      return h(SheetPage, { title: '放电率', sub: 'FIRING · STATS' },
        err ? h('div', { className: 'nw-note bad' }, '统计没取到：' + err) : null,
        h('div', { className: 'nw-kpi' },
          h('div', null, h('span', null, '放电率 RATE'), h('b', { className: 'mg' }, rate + '%')),
          h('div', null, h('span', null, '总数 TOTAL'), h('b', null, String(total))),
          h('div', null, h('span', null, 'P50'), h('b', null, fmtMs(st && st.ms_p50))),
          h('div', null, h('span', null, 'P95'), h('b', null, fmtMs(st && st.ms_p95))),
          h('div', null, h('span', null, '通过 OK'), h('b', null, String(okN))),
          h('div', null, h('span', null, '失败 FAIL'), h('b', { className: (total - okN) ? 'mg' : '' }, String(total - okN)))),
        verbFilters,
        trendSvg,
        h(PTab, {
          cols: [
            { k: 'k', label: '类型 KIND' },
            { k: 't', label: '总数', num: true, w: 58 },
            { k: 'o', label: '通过', num: true, w: 58 },
            { k: 'p', label: '占比', num: true, w: 56 },
            { k: 'r', label: '成功率', num: true, w: 60 },
          ],
          rows: kinds.map((k) => {
            const o = byKind[k] || {};
            const t2 = o.total || 0, ok2 = o.ok || 0;
            return {
              key: k,
              cells: [
                k, String(t2), String(ok2),
                total ? (Math.round(t2 / total * 1000) / 10) + '%' : '—',
                t2 ? Math.round(ok2 / t2 * 100) + '%' : '—',
              ],
            };
          }),
          empty: st ? '没有类型统计' : '读取中…',
        }),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/stats（全量轨迹统计）。P50/P95 只统计短动作——vision-watch / observe 这类长动作已按 long_excluded 排除；点击延迟要看 click_real 的成功率与耗时。'));
    }


    function SheetResearch(p) {
      const { stats, traces, health } = p;
      const [arcN, setArcN] = useState(null);
      useEffect(() => {
        let dead = false;
        api.get('/api/arcs').then((d) => { if (!dead && d && d.ok) setArcN((d.arcs || []).length); }).catch(() => {});
        return () => { dead = true; };
      }, []);
      const kind = (stats && stats.by_kind) || {};
      const cr = kind.click_real || { total: 0, ok: 0 };
      const okRate = stats && stats.rate != null ? Math.round(stats.rate * 1000) / 10 : 0;
      const milestones = [
        ['11-18', '立项：两层模型（反射层 + 脊髓层）；先做打表与多模板匹配，不先训 YOLO', '知识/工作流/反射-脊髓-思路.md'],
        ['11-19', '能看能点：UIA 与 CDP 双路；「能看不能点」五种手段对照（论文 4.14）', '交接/反射层-操作手册.md'],
        ['11-20', '四件套：动.py（执行层）+ 闸门.py（让位）+ 验.py（谓词）+ 闸.py（抑制）；独立会话三轮挖出 11+ 缺陷', '交接/脊髓-神经学借镜.md'],
        ['11-21', '可信内核：点击判据改 UIA 链 + 窗口守卫 + strict-type；真实点击评测专项 124/124（限 UIA 可枚举）', '训练/ui-detect/实验数据.jsonl'],
        ['11-22', 'CDP 端口归属核对 + 前台 win32 兜底；B站投稿页 dry 五元素全通（不发布）', '交接/脊髓-投稿页dry-run报告-20261122.md'],
        ['11-23', '功能地图 + 本控制台 26 节能力映射；find/arc 的 mark 参数崩溃已修', '交接/脊髓-功能地图.md'],
      ];
      return h(SheetPage, { title: '研究进展', sub: 'RESEARCH · PROGRESS' },
        h('div', { className: 'nw-kpi' },
          h('div', { title: '限定 UIA 可枚举 / 大按钮 / 固定位置' }, h('span', null, '专项真实点击'), h('b', null, '124/124')),
          h('div', { title: '含探索与不可点控件' }, h('span', null, '全量 click_real'), h('b', { className: 'mg' }, cr.ok + '/' + cr.total)),
          h('div', { title: '全量累计成功 ' + okRate + '%' }, h('span', null, 'trace'), h('b', null, String((stats && stats.total) || 0))),
          h('div', { title: '2026-11-23 02:01 实测（移开 STOP）' }, h('span', null, '自检'), h('b', null, '17/17')),
          h('div', { title: '独立会话三轮；能当回归，不能当唯一收口' }, h('span', null, '验收清单'), h('b', null, '24 项')),
          h('div', { title: '突触 / 习得反射' }, h('span', null, '元素库 / 弧'), h('b', null, (health ? health.elements : '?') + ' / ' + (arcN == null ? '—' : arcN)))),
        h('div', { className: 'nw-cap', style: { marginTop: 8 } }, h('span', { className: 'idx' }, 'LOG'), h('b', null, '里程碑'), h('span', null, '每条可追到文件')),
        h(PTab, {
          cols: [{ k: 'd', label: '日期', w: 46 }, { k: 'm', label: '进展' }, { k: 'e', label: '证据', w: 300 }],
          rows: milestones.map((m) => ({ key: m[0], cells: [m[0], m[1], { text: m[2], cls: 'dim' }] })),
        }),
        h('div', { className: 'nw-note' },
          '论文：《反射·脊髓》851 行（知识/工作流/反射脊髓-论文-20261118.md）；四轮检验（自审 → 不知情审稿 desk reject → 陌生读者抓矛盾 → 终验）；n=1、真实发布 9 次、无对照组 → 只能 arXiv/workshop。'),
        h('div', { className: 'nw-note bad' },
          '口径：专项 124/124 是「UIA 可枚举 + 大按钮 + 固定位置」的评测；全量 click_real 会低很多，两个数不能混。未验：真游戏窗口、投稿页端到端、纯图形区像素 diff。'));
    }

    function SheetTimeline(p) {
      const [rows, setRows] = useState(null);
      const [err, setErr] = useState('');
      const [open, setOpen] = useState(null);
      useEffect(() => {
        api.get('/api/trace?n=400').then((d) => { if (d && d.ok) setRows(d.items || []); else setErr((d && d.why) || '读取失败'); })
          .catch((e) => setErr(String(e.message || e)));
      }, []);
      const traces = rows || p.traces || [];
      return h(SheetPage, { title: '记录', sub: 'TRACE · SPIKES' },
        err ? h('div', { className: 'nw-note bad' }, '记录没取到：' + err) : null,
        h(PTab, {
          cols: [
            { k: 't', label: '时间', w: 62 }, { k: 'v', label: '动词', w: 60 },
            { k: 'm', label: '耗时', num: true, w: 62 }, { k: 'r', label: '结果', w: 54 },
            { k: 'w', label: '原因 / 阶段' },
          ],
          rows: traces.map((t) => {
            const st = (t.stages || []).map((s) => s.name + ' ' + fmtMs(s.ms) + (s.ok === false ? '✗' : '')).join(' · ');
            const isOpen = open === t.id;
            return {
              key: t.id, on: isOpen, onClick: () => setOpen(isOpen ? null : t.id),
              cells: [
                fmtTs(t.ts),
                t.verb || '?',
                fmtMs(t.ms),
                t.ok ? '✓' : { text: '✗', cls: 'mg' },
                isOpen ? (st || t.why || '—') : (t.why || (t.category_name || '')),
              ],
            };
          }),
          empty: '还没有轨迹记录',
        }),
        h('div', { className: 'nw-note' }, '点一行展开阶段明细。本页取最近 ' + traces.length + ' 条（/api/trace?n=400）；DAT「记录」是累计总数。'));
    }

    function SheetFails() {
      const [rows, setRows] = useState(null);
      const [err, setErr] = useState('');
      const [view, setView] = useState('why');
      const [els, setEls] = useState(null);
      const [elsErr, setElsErr] = useState('');
      const [expMsg, setExpMsg] = useState('');
      useEffect(() => {
        if (view !== 'conflict' || els) return;
        setElsErr('');
        api.get('/api/elements').then(function (d) { if (d && d.ok) setEls(d.items || []); else setElsErr((d && d.why) || '读取失败'); })
          .catch(function (e) { setElsErr(String(e.message || e)); });
      }, [view, els]);
      useEffect(() => {
        api.get('/api/trace?n=400').then((d) => { if (d && d.ok) setRows(d.items || []); else setErr((d && d.why) || '读取失败'); }).catch((e) => setErr(String(e.message || e)));
      }, []);
      const all = rows || [];
      const bad = all.filter((r) => !r.ok);
      const agg = {};
      for (const r of bad) {
        const full = r.why || '(无 why)';
        const k = r.verb + '|' + full.slice(0, 44);
        if (!agg[k]) agg[k] = { key: k, verb: r.verb, full, n: 0, sample: r };
        agg[k].n++;
      }
      const list = Object.values(agg).sort((a, b) => b.n - a.n);
      const [openKey, setOpenKey] = useState(null);
      const conflict = (function () {
        const arr = els || [];
        const byName = {};
        arr.forEach(function (e) {
          const nm = String(e.name || '').trim();
          if (!nm) return;
          (byName[nm] = byName[nm] || []).push(e);
        });
        const dupes = Object.keys(byName).filter(function (n) { return byName[n].length > 1; })
          .map(function (n) {
            const it = byName[n];
            return { name: n, n: it.length, tag: it[0].tag || '', where: it.map(function (x) { return '(' + (x.box || []).slice(0, 2).join(',') + ')'; }).join(' ') };
          }).sort(function (a, b) { return b.n - a.n; });
        const tiny = arr.filter(function (e) { const b = e.box || []; return (b[2] || 0) <= 2 || (b[3] || 0) <= 2; });
        const noname = arr.filter(function (e) { return !String(e.name || '').trim(); });
        return { dupes: dupes, tiny: tiny, noname: noname, total: arr.length };
      })();
      const conflictBody = h('div', null,
        h('div', { className: 'nw-kpi' },
          h('div', null, h('span', null, '元素'), h('b', null, String(conflict.total))),
          h('div', null, h('span', null, '重名'), h('b', { className: conflict.dupes.length ? 'mg' : '' }, String(conflict.dupes.length))),
          h('div', null, h('span', null, '过小'), h('b', { className: conflict.tiny.length ? 'mg' : '' }, String(conflict.tiny.length))),
          h('div', null, h('span', null, '无名'), h('b', null, String(conflict.noname.length)))),
        elsErr ? h('div', { className: 'nw-note bad' }, '元素库没取到：' + elsErr) : null,
        !els && !elsErr ? h('div', { className: 'nw-note' }, '读取中…') : null,
        els ? h('div', { className: 'nw-btnrow' },
          h('button', {
            className: 'nw-btn', type: 'button',
            onClick: function () {
              const payload = {
                source: '8813 /api/elements',
                mergeRule: '按 name 分组；同组保留中心 box 最稳定的一条，其余并作候选；window/used_count/last_used 需要引擎侧补字段后才能定中心。',
                groups: conflict.dupes.map(function (d) {
                  const items = (els || []).filter(function (e) { return String(e.name || '').trim() === d.name; });
                  return { name: d.name, tag: d.tag, n: d.n, boxes: items.map(function (e) { return { box: e.box || [], score: e.score, attempts: e.attempts, success: e.success, status: e.status, template: e.template }; }) };
                }),
              };
              const txt = JSON.stringify(payload, null, 2);
              try {
                const blob = new Blob([txt], { type: 'application/json' });
                const a = document.createElement('a');
                a.href = URL.createObjectURL(blob);
                a.download = 'spine-elements-dupes.json';
                a.click();
                setTimeout(function () { URL.revokeObjectURL(a.href); }, 3000);
                setExpMsg('已导出 spine-elements-dupes.json（' + conflict.dupes.length + ' 组）');
              } catch (e) {
                if (navigator.clipboard && navigator.clipboard.writeText) {
                  navigator.clipboard.writeText(txt).then(function () { setExpMsg('已复制 ' + conflict.dupes.length + ' 组合并清单到剪贴板'); })
                    .catch(function (e2) { setExpMsg('导出失败：' + String(e2.message || e2)); });
                } else { setExpMsg('导出失败：' + String(e.message || e)); }
              }
            },
          }, '导出重名清单 JSON'),
          expMsg ? h('span', { className: 'nw-note' }, expMsg) : null) : null,
        conflict.dupes.length ? h('div', { className: 'nw-conf' }, conflict.dupes.map(function (d) {
          return h('div', { key: d.name, className: 'nw-conf-row' },
            h('span', { className: 'nm' }, d.name),
            h('span', { className: 'tg' }, d.tag),
            h('span', { className: 'ct' }, d.n + ' 个'),
            h('span', { className: 'wh' }, d.where));
        })) : (els ? h('div', { className: 'nw-note' }, '没有重名元素。') : null),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/elements。重名 = 同名元素出现多次（find 遇到会「不猜」）；过小 = 宽或高 ≤ 2px 的热区；无名 = 没有 name 只有模板。合并只能在引擎侧做：接口现在只有 name/box/score，没有 window / used_count，导出的 JSON 是给维修师的合并输入，不在控制台改元素库。'));
      const detail = (g) => {
        const s = g.sample || {};
        const st = s.stages || [];
        const base = String(s.snap || '').split('/').pop();
        return h('div', { className: 'nw-fail-d' },
          h('div', { className: 'nw-note' }, '样本 ' + (s.id || '—') + ' · ' + s.verb + ' · ' + (s.ms == null ? '—' : s.ms + 'ms') + ' · ' + (s.window || '—')),
          h('div', { className: 'nw-stages' }, st.map((x, i) => h('div', { key: i, className: 'nw-stage' + (x.ok ? '' : ' bad') },
            h('i', { className: 'd' }),
            h('span', { className: 'n' }, x.name || '—'),
            h('b', null, (x.ms == null ? '' : x.ms + 'ms')),
            h('span', { className: 'x' }, Object.keys(x).filter((k) => ['name', 'ok', 'ms'].indexOf(k) < 0).map((k) => k + '=' + String(x[k])).join(' · '))))),
          base ? h('a', { className: 'nw-snaplink', href: '/dsh-spine/api/snap?name=' + encodeURIComponent(base), target: '_blank', rel: 'noopener' }, '打开失败截图 ›') : h('div', { className: 'nw-note' }, '这条没有留存截图'));
      };
      return h(SheetPage, { title: '失败归因', sub: 'FAILURES · WHY' },
        h('div', { className: 'nw-tabs' },
          h('button', { className: 'nw-tab' + (view === 'why' ? ' on' : ''), onClick: function () { setView('why'); } }, '按原因'),
          h('button', { className: 'nw-tab' + (view === 'conflict' ? ' on' : ''), onClick: function () { setView('conflict'); } }, '元素冲突')),
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        view === 'conflict' ? conflictBody : null,
        view === 'conflict' ? null : h('div', null,
        h('div', { className: 'nw-kpi' },
          h('div', null, h('span', null, '窗口内'), h('b', null, String(all.length))),
          h('div', null, h('span', null, '失败'), h('b', { className: 'mg' }, String(bad.length))),
          h('div', null, h('span', null, '失败率'), h('b', { className: 'mg' }, all.length ? Math.round(bad.length / all.length * 100) + '%' : '—')),
          h('div', null, h('span', null, '不同原因'), h('b', null, String(list.length)))),
        h('div', { className: 'nw-fail-list' }, list.map((x, xi) => h('div', { key: x.key + '-' + xi, className: 'nw-fail-row' },
          h('div', { className: 'nw-fail-hd' + (openKey === x.key ? ' on' : ''), onClick: () => setOpenKey(openKey === x.key ? null : x.key) },
            h('span', { className: 'v' }, x.verb),
            h('span', { className: 'r' }, x.full),
            h('span', { className: 'n' }, String(x.n) + ' × ' + (bad.length ? Math.round(x.n / bad.length * 100) + '%' : '—')),
            h('span', { className: 'ar' }, openKey === x.key ? '▾' : '▸')),
          openKey === x.key ? detail(x) : null))),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/trace?n=400（最近 400 条动作），按 why 前 44 字归并；点一行看该原因的样本阶段链与失败截图。')));
    }

    function SheetModels() {
      const [d, setD] = useState(null);
      const [err, setErr] = useState('');
      const [busy, setBusy] = useState('');
      const load = () => { setErr(''); return api.get('/api/models').then((x) => { if (x && x.ok) setD(x); else setErr((x && x.why) || '读取失败'); }).catch((e) => setErr(String(e.message || e))); };
      useEffect(() => { load(); }, []);
      const flip = (k, v) => {
        setBusy(k);
        api.post('/api/models', { set: { [k]: v } }).then(() => load())
          .catch((e) => setErr('切换失败：' + String(e.message || e)))
          .finally(() => setBusy(''));
      };
      const ms = (d && d.models) || {};
      return h(SheetPage, { title: '模型', sub: 'MODELS · ONNX' },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h(PTab, {
          cols: [{ k: 'n', label: '名称', w: 150 }, { k: 'e', label: '开关', w: 70 }, { k: 's', label: '文件', w: 90 }, { k: 'm', label: '更新时间', w: 140 }, { k: 'b', label: '大小', w: 90 }],
          rows: Object.keys(ms).map((k) => {
            const m = ms[k];
            return { key: k, onClick: busy ? undefined : () => flip(k, !m.enabled), cells: [k, { text: m.enabled ? '● 开' : '○ 关', cls: m.enabled ? 'ok' : 'off' }, { text: m.exists ? '存在' : '缺失', cls: m.exists ? 'ok' : 'bad' }, m.mtime || '—', m.size ? (m.size / 1048576).toFixed(1) + ' MB' : '—'] };
          }),
        }),
        h('div', { className: 'nw-note' }, '点一行切换开关（写 flags.json，下一次 locate 生效；8811 若在跑旧代码需重启一次）。'));
    }

    function SheetHits() {
      const [d, setD] = useState(null);
      const [err, setErr] = useState('');
      const [sel, setSel] = useState(-1);
      useEffect(() => {
        api.get('/api/elements').then((x) => { if (x && x.ok) setD(x); else setErr((x && x.why) || '读取失败'); }).catch((e) => setErr(String((e && e.message) || e)));
      }, []);
      const items = (d && d.items) || [];
      const named = items.filter((it) => it.name);
      const cand = items.filter((it) => it.status === 'candidate');
      const dis = items.filter((it) => it.disabled);
      const cur = sel >= 0 ? items[sel] : null;
      const scr = (typeof window !== 'undefined' && window.screen) || {};
      const SW = Math.max(640, Math.round(Number(scr.width) || 1920));
      const SH = Math.max(480, Math.round(Number(scr.height) || 1080));
      return h(SheetPage, { title: '点击热区', sub: 'HIT MAP · ELEMENTS', right: cur ? h('span', { style: { fontSize: 8, color: 'var(--mg)' } }, cur.name + '  @ ' + (cur.box || []).join(',')) : null },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h('div', { className: 'nw-kpi' },
          h('div', null, h('span', null, '元素 ELEMENTS'), h('b', null, String(items.length))),
          h('div', null, h('span', null, '有名 NAMED'), h('b', null, String(named.length))),
          h('div', null, h('span', null, '候选 CANDIDATE'), h('b', { className: cand.length ? 'mg' : '' }, String(cand.length))),
          h('div', null, h('span', null, '禁用 DISABLED'), h('b', null, String(dis.length))),
          h('div', null, h('span', null, '屏幕 SCREEN'), h('b', null, SW + '×' + SH))),
        h('div', { className: 'nw-hits' },
          h('svg', { viewBox: '0 0 ' + SW + ' ' + SH, preserveAspectRatio: 'xMidYMid meet' },
            h('rect', { x: 0, y: 0, width: SW, height: SH, fill: '#070a11' }),
            h('line', { x1: 0, y1: SH / 2, x2: SW, y2: SH / 2, stroke: 'rgba(233,241,247,.07)' }),
            h('line', { x1: SW / 2, y1: 0, x2: SW / 2, y2: SH, stroke: 'rgba(233,241,247,.07)' }),
            items.map((it, i) => {
              const b = it.box || [0, 0, 4, 4];
              const on = it.name;
              const isSel = i === sel;
              return h('rect', {
                key: i, x: b[0], y: b[1], width: Math.max(b[2], 2), height: Math.max(b[3], 2),
                fill: isSel ? 'rgba(255,61,139,.55)' : on ? (it.status === 'candidate' ? 'rgba(255,61,139,.12)' : 'rgba(159,232,196,.16)') : 'rgba(233,241,247,.03)',
                stroke: isSel ? '#ff3d8b' : on ? (it.status === 'candidate' ? 'rgba(255,61,139,.6)' : 'rgba(159,232,196,.55)') : 'rgba(233,241,247,.12)',
                strokeWidth: isSel ? 3 : 1,
                onClick: () => setSel(i),
              }, h('title', null, (it.name || it.template || '无标签') + '  ' + b.join(',')));
            }))),
        h(PTab, {
          cols: [{ k: 'n', label: '名称', w: 260 }, { k: 't', label: '标签 / 模板', w: 200 }, { k: 'k', label: '类型', w: 110 }, { k: 'b', label: '位置 x,y,w,h', w: 190 }, { k: 's', label: '状态', w: 100 }, { k: 'a', label: '出勤 / 成功', num: true }],
          rows: named.map((it, i) => ({ key: 'e' + i, cells: [it.name, it.tag || it.template || '—', it.kind || '—', (it.box || []).join(', '), it.disabled ? '禁用' : (it.status || '—'), String(it.attempts || 0) + ' / ' + String(it.success || 0)] })),
          empty: '没有命名元素',
        }),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/elements（' + items.length + ' 个热区，其中 ' + named.length + ' 个有名字）。屏幕坐标系按当前屏幕 ' + SW + '×' + SH + '；点方块看名字，紫框=候选、绿框=可点。'));
    }

    function SheetPlans() {
      const [d, setD] = useState(null);
      const [err, setErr] = useState('');
      useEffect(() => {
        api.get('/api/plans').then((x) => { if (x && x.ok) setD(x); else setErr((x && x.why) || '读取失败'); }).catch((e) => setErr(String(e.message || e)));
      }, []);
      const list = (d && d.plans) || [];
      return h(SheetPage, { title: '序列计划', sub: 'PLANS · SEQUENCE' },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h(PTab, {
          cols: [{ k: 'n', label: '名称', w: 210 }, { k: 's', label: '步骤', num: true, w: 50 }, { k: 'd', label: '说明' }, { k: 't', label: '保存于', w: 130 }],
          rows: list.map((a) => ({ key: a.file || a.name, cells: [a.name, String(a.steps == null ? '—' : a.steps), a.desc || '—', a.saved || '—'] })),
        }),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/plans（' + list.length + ' 条序列计划）。'));
    }

    function SheetLogs() {
      const [lines, setLines] = useState(null);
      const [err, setErr] = useState('');
      useEffect(() => {
        api.get('/api/logs?n=200').then((x) => { if (x && x.ok) setLines(x.lines || []); else setErr('读取失败'); }).catch((e) => setErr(String(e.message || e)));
      }, []);
      return h(SheetPage, { title: '日志', sub: 'LOGS · ENGINE' },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h('div', { className: 'nw-logs' }, (lines || []).map((t, i) => h('div', { key: i, className: 'ln' }, t))),
        h('div', { className: 'nw-note' }, '数据源：8813 /api/logs?n=200（最近 200 行）。'));
    }

    function SheetArcs(p) {
      const [items, setItems] = useState(null);
      const [err, setErr] = useState('');
      const [open, setOpen] = useState(null);
      const [detail, setDetail] = useState(null);
      const [detailErr, setDetailErr] = useState('');
      const [fireMsg, setFireMsg] = useState('');
      const [busy, setBusy] = useState('');
      useEffect(() => {
        api.get('/api/arcs').then((d) => {
          if (d && d.ok) setItems(d.arcs || []); else setErr((d && d.why) || '读取失败');
        }).catch((e) => setErr(String(e.message || e)));
      }, []);
      useEffect(() => {
        if (!open) { setDetail(null); setDetailErr(''); return undefined; }
        let dead = false;
        setDetail(null); setDetailErr('');
        api.get('/api/arc?name=' + encodeURIComponent(open))
          .then((d) => { if (dead) return; if (d && d.ok) setDetail(d.arc); else setDetailErr((d && d.why) || '读取失败'); })
          .catch((e) => { if (!dead) setDetailErr(String(e.message || e)); });
        return () => { dead = true; };
      }, [open]);
      const fire = (name) => {
        if (!(p.ctl && p.ctl.armed)) { setFireMsg('未开 ARM：先在顶栏「ARM 未使能」上点一下再激发。'); return; }
        if (!window.confirm('整条激发「' + name + '」会真的驱动桌面，确定？')) return;
        setBusy(name); setFireMsg('');
        api.post('/api/spine', { verb: 'arc', args: { name } })
          .then((d) => { setFireMsg(d && d.ok ? '已激发：引擎已执行这条弧' : '激发失败：' + ((d && d.why) || '引擎未确认')); })
          .catch((e) => setFireMsg('激发失败：' + String(e.message || e)))
          .finally(() => setBusy(''));
      };
      return h(SheetPage, { title: '习得反射', sub: 'LEARNED ARC' },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h(PTab, {
          cols: [{ k: 'n', label: '名称', w: 190 }, { k: 's', label: '步骤', num: true, w: 46 }, { k: 'd', label: '说明' }],
          rows: (items || []).map((a) => ({
            key: a.name, on: open === a.name, onClick: () => setOpen(open === a.name ? null : a.name),
            cells: [a.name, String(a.steps == null ? '—' : a.steps), a.desc || '—'],
          })),
          empty: items ? '没有习得反射' : '读取中…',
        }),
        open ? h('div', null,
          h('div', { className: 'nw-btnrow' },
            h('button', { type: 'button', className: 'nw-btn', disabled: busy === open, onClick: () => fire(open) }, busy === open ? '激发中…' : '整条激发'),
            h('span', { className: 'nw-note', style: { margin: 0 } }, '弧由 弧.py 解释：只读展示 + 整条激发；没有单步/回滚。')),
          detail ? h(PTab, {
            cols: [{ k: 'i', label: '#', w: 30 }, { k: 'v', label: '动词', w: 90 }, { k: 'a', label: '参数 / 说明' }],
            rows: (detail.steps || []).map((s, i) => ({
              key: i, cells: [String(i + 1), s.verb || '?', JSON.stringify(s.args || {})],
            })),
          }) : h('div', { className: 'nw-note' + (detailErr ? ' bad' : '') }, detailErr || '读取步骤…'),
          fireMsg ? h('div', { className: 'nw-note' }, fireMsg) : null) : null,
        h('div', { className: 'nw-note' }, '共 ' + (items ? items.length : '—') + ' 条弧。'));
    }

    function SheetHealth(p) {
      const { health, healthErr, stop } = p;
      const models = (health && health.models) || {};
      const rows = health ? [
        { k: '服务 SERVICE', v: '8813 在线' },
        { k: 'PID', v: String(health.pid || '—') },
        { k: '版本 VERSION', v: String(health.spine_version || health.version || '—') },
        { k: '让位闸 IDLE', v: (health.gate ? '放行' : '占用') + ' · ' + fmtMs(health.idle_ms) },
        { k: '空闲来源', v: String(health.idle_src || '—') },
        { k: '急停 STOP', v: stop ? '已抑制' : '正常' },
        { k: '元素库', v: String(health.elements == null ? '—' : health.elements) },
        { k: '8811', v: health.service8811 ? '在线' : '离线' },
      ] : [];
      return h(SheetPage, { title: '稳态', sub: 'HOMEOSTASIS' },
        healthErr ? h('div', { className: 'nw-note bad' }, '服务没连上：' + healthErr) : null,
        h(PTab, {
          cols: [{ k: 'k', label: '项目', w: 120 }, { k: 'v', label: '值' }],
          rows: rows.map((r) => ({ key: r.k, cells: [r.k, r.v] })),
          empty: '没有健康数据',
        }),
        h('div', { className: 'nw-note' }, '模型状态（只读；开关在「模型」页）'),
        h(PTab, {
          cols: [{ k: 'm', label: '模型' }, { k: 'e', label: '状态', w: 70 }],
          rows: Object.keys(models).map((k) => ({ key: k, cells: [k, models[k] ? '开' : '关'] })),
          empty: '没有模型信息',
        }),
        h('div', { className: 'nw-note' },
          '口径：UIA/CDP 来源标 suspect（Invoke 可能假绿，要看本体回读）；窗口被盖住时截图会标 covered；动作程序没有通用回滚。'));
    }

    function SheetElements(p) {
      const [data, setData] = useState(null);
      const [err, setErr] = useState('');
      const [q, setQ] = useState('');
      useEffect(() => {
        api.get('/api/elements').then((d) => {
          if (d && d.ok) setData(d.items || []); else setErr((d && d.why) || '读取失败');
        }).catch((e) => setErr(String(e.message || e)));
      }, []);
      const items = (data || []).filter((it) => {
        if (!q) return true;
        const s = q.toLowerCase();
        return String(it.name || '').toLowerCase().indexOf(s) >= 0 || String(it.tag || '').toLowerCase().indexOf(s) >= 0;
      });
      return h(SheetPage, {
        title: '突触库', sub: 'SYNAPSES',
        right: h('input', {
          className: 'nw-in', style: { width: 130 }, value: q, placeholder: '搜名称 / tag',
          onChange: (e) => setQ(e.target.value),
        }),
      },
        err ? h('div', { className: 'nw-note bad' }, err) : null,
        h(PTab, {
          cols: [
            { k: 'n', label: '名称' }, { k: 't', label: 'tag', w: 80 },
            { k: 'a', label: '尝试', num: true, w: 50 }, { k: 's', label: '成功', num: true, w: 50 },
            { k: 'w', label: '权重', num: true, w: 52 }, { k: 'st', label: '状态', w: 54 },
          ],
          rows: items.map((it) => {
            const att = it.attempts || 0, suc = it.success || 0;
            return {
              key: (it.name || 'x') + '#' + (it.i == null ? '?' : it.i),
              cells: [
                (it.name && String(it.name).trim()) || (it.template ? '(' + it.template + ')' : '(无标签)'), it.tag || '—', String(att), String(suc),
                att ? Math.round(suc / att * 100) + '%' : '—',
                it.disabled ? { text: '抑制', cls: 'mg' } : '可用',
              ],
            };
          }),
          empty: data ? '没有匹配的元素' : '读取中…',
        }),
        h('div', { className: 'nw-note' }, '共 ' + items.length + ' / ' + (data ? data.length : '—') + ' 个元素；权重=成功/尝试。'));
    }
    // ---------------- root boundary ----------------
    class Boundary extends React.Component {
      constructor(p) { super(p); this.state = { err: null }; }
      static getDerivedStateFromError(e) { return { err: e }; }
      render() {
        if (this.state.err) {
          return h('div', { className: 'nw-root' }, h('div', { className: 'nw-errbox' },
            '图纸渲染出错：' + String((this.state.err && this.state.err.message) || this.state.err) + '\n\n切到别的页签通常能恢复；把这段截图发我。'));
        }
        return this.props.children;
      }
    }
    function Console(props) {
      const ctx = props.ctx;
      const rootRef = useRef(null);
      const viewRef = useRef(null);
      const toastRef = useRef(null);
      const [wide, setWide] = useState(false);
      const [expanded, setExpanded] = useState(() => {
        const v = typeof window !== 'undefined' ? window.__NS_VIEW__ : null;
        return v && v !== 'table' ? v : null;
      });
      const [pf, setPf] = useState(null);
      const [pfBusy, setPfBusy] = useState(false);
      const [armed, setArmed] = useState(false);
      const [full, setFull] = useState(false);
      const [health, setHealth] = useState(null);
      const [reflex, setReflex] = useState(null);
      const [healthErr, setHealthErr] = useState('');
      const [stop, setStop] = useState(false);
      const [live, setLive] = useState(null);
      const [traces, setTraces] = useState([]);
      const [stats, setStats] = useState(null);
      const [shot, setShot] = useState(null);
      const [cands, setCands] = useState([]);
      const [note, setNote] = useState(null);
      const [busy, setBusy] = useState('');
      const [toast, setToast] = useState('');
      const [win, setWin] = useState('@fg');
      const [auto, setAuto] = useState(false);

      useEffect(() => {
        if (!rootRef.current || typeof ResizeObserver === 'undefined') return undefined;
        const ro = new ResizeObserver((es) => {
          const w = (es[0] && es[0].contentRect && es[0].contentRect.width) || 0;
          setWide(w >= 860);
        });
        ro.observe(rootRef.current);
        return () => ro.disconnect();
      }, []);

      const say = (m) => {
        setToast(String(m || ''));
        clearTimeout(toastRef.current);
        toastRef.current = setTimeout(() => setToast(''), 3000);
      };

      const refreshHealth = async () => {
        try {
          const d = await api.get('/api/health');
        try { const rx = await api.get('/api/reflex'); setReflex(rx && rx.ok ? rx : null); } catch (e2) { setReflex(null); }
          if (d && d.ok) { setHealth(d); setHealthErr(''); setStop(!!d.stop); }
          else { setHealth(null); setHealthErr((d && d.why) || '8813 未启动'); }
        } catch (e) { setHealth(null); setHealthErr(String(e.message || e)); }
      };
      const [staleSec, setStaleSec] = useState(0);
      const lastOkRef = useRef(0);
      const markOk = () => { lastOkRef.current = Date.now(); setStaleSec(0); };
      const markStale = () => {
        if (lastOkRef.current) setStaleSec(Math.max(1, Math.round((Date.now() - lastOkRef.current) / 1000)));
        else setStaleSec(-1);
      };
      const refreshLive = async () => {
        try {
          const d = await api.get('/api/trace/live');
          if (d && d.ok) { setLive(d.live || null); markOk(); } else markStale();
        } catch (e) { markStale(); }
      };
      const refreshTraces = async () => {
        try {
          const d = await api.get('/api/trace?n=60');
          if (d && d.ok) { setTraces(d.items || []); markOk(); } else markStale();
        } catch (e) { markStale(); }
      };
      const refreshStats = async () => {
        try { const d = await api.get('/api/stats'); if (d && d.ok) { setStats(d); markOk(); } else markStale(); } catch (e) { markStale(); }
      };
      const refresh = () => { refreshHealth(); refreshLive(); refreshTraces(); refreshStats(); };

      const runPreflight = async () => {
        setPfBusy(true);
        try {
          const d = await api.post('/api/spine', { verb: 'preflight', args: { window: win || '@fg' } });
          if (d && d.data && d.data.checks) setPf(d.data);
          else setNote({ ok: false, why: (d && d.why) || '术前核对失败' });
        } catch (e) {
          setNote({ ok: false, why: String(e.message || e) });
        } finally { setPfBusy(false); }
      };
      // 不在挂载时自动跑 preflight：它会真的驱动引擎、写 trace、占 8811；由顶栏「核对」显式触发。
      useEffect(() => { if (viewRef.current) viewRef.current.scrollTop = 0; }, []);

      usePoll(refreshHealth, 5000, true);
      usePoll(refreshLive, 900, true);
      usePoll(refreshTraces, 2500, true);
      usePoll(refreshStats, 5000, true);

      const takeShot = async (all, silent, winOverride) => {
        if (!silent) setBusy('截屏');
        try {
          const d = await api.post('/api/shot', { window: all ? '' : (winOverride || win) });
          if (d && d.ok) {
            setShot(d);
            setCands([]);
            if (!silent) setNote({ ok: true, why: (d.window || 'screen') + ' · ' + d.w + '×' + d.h + (d.covered ? ' · 被盖住' : ''), ms: d.ms });
          } else {
            setNote({ ok: false, why: (d && d.why) || '截屏失败' });
          }
          return d;
        } catch (e) {
          setNote({ ok: false, why: String(e.message || e) });
          return null;
        } finally {
          if (!silent) setBusy('');
        }
      };
      usePoll(() => takeShot(false, true), 3000, auto);

      const locate = async (kind) => {
        setBusy('定位');
        try {
          if (!shot) await takeShot(false, true);
          const d = await api.post('/api/locate', { kind, window: win || '@fg', want: 8 });
          const list = (d && d.candidates) || [];
          setCands(list);
          setNote({ ok: !!(d && d.ok), why: (d && d.why) || (list.length ? ('受体 ' + list.length + ' 个 · 来源 ' + list.map((c) => c.src).join('/')) : '没有受体命中'), ms: d && d.ms });
          refreshLive();
        } catch (e) {
          setNote({ ok: false, why: String(e.message || e) });
        } finally { setBusy(''); }
      };

      const doSpine = async (verb, args, label, opts) => {
        const ro = opts && opts.readonly;
        if (!armed && !ro) { say('运动通路未使能：先点 ARM'); return null; }
        setBusy(label || verb);
        try {
          const d = await api.post('/api/spine', { verb, args: args || {} });
          const why = (d && d.why) || (d && d.data && d.data.why) || '';
          setNote({ ok: !!(d && d.ok), why, ms: d && d.ms, verb });
          refresh();
          return d;
        } catch (e) {
          setNote({ ok: false, why: String(e.message || e) });
          return null;
        } finally { setBusy(''); }
      };

      const setStopSafe = async (on) => {
        if (!on && !window.confirm('解除抑制后引擎可以继续动作，确定？')) return;
        try {
          const d = await api.post('/api/stop', { on: !!on });
          if (d && d.ok) { setStop(!!d.stop); say(d.stop ? '已抑制：所有动手动词被拒' : '抑制已解除'); refreshHealth(); }
          else say((d && d.why) || '抑制切换失败（引擎未确认）');
        } catch (e) {
          say('抑制切换失败：' + String(e.message || e));
        }
      };

      const ctl = { armed, setStop: setStopSafe, doSpine, say, refresh, busy };

      const renderPage = (id) => {
        if (id === 'flow') return h(SheetPage, { title: '反射弧', sub: 'SPINAL REFLEX ARC' }, h(FlowView, { live, traces, health, stop }));
        if (id === 'timeline') return h(SheetTimeline, { live, traces });
        if (id === 'elements') return h(SheetElements, { ctl });
        if (id === 'arcs') return h(SheetArcs, { ctl });
        if (id === 'stats') return h(SheetStats, { traces });
        if (id === 'health') return h(SheetHealth, { health, healthErr, ctl, stop });
        if (id === 'research') return h(SheetResearch, { stats, traces, health });
        if (id === 'plans') return h(SheetPlans, {});
        if (id === 'logs') return h(SheetLogs, {});
        if (id === 'fails') return h(SheetFails, {});
        if (id === 'models') return h(SheetModels, {});
        if (id === 'hits') return h(SheetHits, {});
        return h(SheetPage, { title: '手术野', sub: 'OPERATIVE FIELD' },
          h(LiveView, { ctl, shot, cands, setCands, note, win, setWin, auto, setAuto, takeShot, locate, doSpine, traces }));
      };
      const pageMeta = expanded ? TABS.find((t) => t.id === expanded) : null;
      let pageBody = null;
      try {
        pageBody = expanded ? renderPage(expanded) : null;
      } catch (e) {
        pageBody = h('div', { className: 'ns-err' }, '页面渲染失败：' + String(e.message || e));
      }
      const receptorCount = health && health.models ? Object.keys(health.models).filter((k) => health.models[k]).length : '?';

      return h('div', { className: 'nw-root', ref: rootRef },
        h('style', null, CSS + '\n' + DRAW_CSS),
        h(DrawingSheet, {
          rootRef,
          ctl, armed, setArmed, live, traces, stats, health, stop, note, win, setWin,
          pf, runPreflight, pfBusy, openPage: setExpanded, doSpine, locate, refresh, healthErr,
          setStop: setStopSafe, staleSec, reflex,
        }),
        expanded && pageBody ? h('div', {
          className: 'ns-expand',
          style: { position: 'absolute', inset: 0, zIndex: 30, display: 'flex', flexDirection: 'column', background: '#04060b' },
        },
          h('div', { className: 'ns-expand-hd', style: { background: '#05070c', flex: '0 0 auto' } },
            h(Btn, { size: 'sm', onClick: () => setExpanded(null) }, '‹ 返回图纸'),
            h(Glyph, { kind: pageMeta.glyph, size: 14 }),
            h('b', null, pageMeta.label),
            h('span', { className: 'ns-dim', style: { fontSize: 8 } }, pageMeta.sub),
            h('span', { className: 'r' }, h(Btn, { size: 'sm', onClick: () => setExpanded(null) }, '关闭'))),
          h('div', { className: 'ns-expand-bd', style: { flex: '1 1 0%', minHeight: 0, overflow: 'auto' } }, h(Boundary, null, pageBody))) : null,
        h('footer', { className: 'ns-foot' },
          h('span', { className: 'ns-mono' }, 'NEURO-SPINE v' + VER + ' · DRAWING'),
          h('span', null, '脊髓统.py ' + (health ? '在线' : (healthErr ? '离线' : '…')) + (health ? ' · pid ' + health.pid : '') + (health && health.service8811 === false ? ' · 8811 离线' : '')),
          h('span', null, (health ? health.elements : '?') + ' 突触'),
          h('span', null, '受体 ' + (health ? receptorCount + '/' + Object.keys(health.models || {}).length : '—')),
          h('span', null, 'ARM ' + (armed ? '开' : '关')),
          h('span', null, '抑制 ' + (stop ? '已停' : '正常')),
          h('span', { style: { marginLeft: 'auto' } }, busy || toast || '正位·侧位·轴位 A-A ｜ 真网格 26 部件')),
        toast ? h('div', { className: 'ns-toast' }, toast) : null);
    }

    // ---------------- plugin ----------------
    function apply(ctx) {
      ctx.effect(() => ctx.sidebarRightTabs.register({
        id: 'dsh-spine-console',
        kind: 'dsh-spine-console',
        title: () => '脊髓',
        guide: [{
          id: 'console',
          order: 10,
          title: () => '脊髓',
          description: () => '神经工程学 · 反射弧操控台',
        }],
      }));
      ctx.effect(() => ctx.slots.inject('sidebar.right.pane.tab', () => ctx.slots.register(
        { name: 'sidebar.right.pane.tab', key: 'dsh-spine-console' },
        (p) => h(Console, Object.assign({ ctx }, p)))));
    }

    return { inject: ['slots', 'sidebarRightTabs', 'layout'], apply };
  },
});
