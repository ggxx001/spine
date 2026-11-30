# -*- coding: utf-8 -*-
"""变更监听.py —— 脊髓核心文件一变就写提醒文件（0 token，不唤醒、不联网）。

由 工具\看门.ps1 每轮调用（约 60 秒一次）。只做三件事：
  1) 对关键文件算 sha256，和 .watch.json 里的基线比；
  2) 有变化 → 追加写 交接\脊髓-变更提醒.md（时间、文件、版本、是否 bump 版本）；
  3) 更新基线。
不调用模型、不发总线、不写记忆，纯本地。
"""
import hashlib, json, os, time, importlib.util

BASE = r'<SPINE_HOME>'
ROOT = r'<WORKSPACE>'
STATE = os.path.join(BASE, '.watch.json')
NOTE = os.path.join(ROOT, '交接', '脊髓-变更提醒.md')
VERSION = os.path.join(BASE, 'VERSION')
FILES = [
    os.path.join(BASE, '脊髓统.py'),
    os.path.join(BASE, '脊髓.py'),
    os.path.join(BASE, 'plugin', 'index.js'),
    os.path.join(ROOT, '.agents', 'skills', 'spine', 'SKILL.md'),
    VERSION,
]


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def version():
    try:
        return open(VERSION, encoding='utf-8').read().strip()
    except OSError:
        return ''


def status_block_ok():
    """脊髓状态块是否与 VERSION 一致（复用 发布.py 的判定，避免两套规则漂）。"""
    try:
        spec = importlib.util.spec_from_file_location('spine_release', os.path.join(BASE, '发布.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return (not mod.check()), mod.check()
    except Exception as e:
        return False, ['发布.py 跑不动：%s' % e]


def main():
    cur = {}
    for p in FILES:
        if os.path.exists(p):
            cur[p] = sha(p)
    st = {}
    if os.path.exists(STATE):
        try:
            st = json.load(open(STATE, encoding='utf-8'))
        except Exception:
            st = {}
    old = st.get('files', {})
    prev_ok = st.get('status_ok')  # 注意：这块必须是整个 state，不是 files 子字典（11-23 踩过）
    changed = [p for p, h in cur.items() if old.get(p) != h]
    ok, why = status_block_ok()
    if not ok and prev_ok is not False:
        os.makedirs(os.path.dirname(NOTE), exist_ok=True)
        with open(NOTE, 'a', encoding='utf-8') as f:
            f.write('\n## %s  脊髓状态块过期（会话开工看不到新版本）\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
            for w in why:
                f.write('- %s\n' % w)
            f.write('- 修：py -3.11 工具\\界面反射\\发布.py --apply\n')
    elif ok and prev_ok is False:
        with open(NOTE, 'a', encoding='utf-8') as f:
            f.write('\n## %s  脊髓状态块已恢复（v%s）\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), version()))
    if old and changed:
        os.makedirs(os.path.dirname(NOTE), exist_ok=True)
        with open(NOTE, 'a', encoding='utf-8') as f:
            f.write('\n## %s  检测到 %d 个文件变化（仅提醒，未写版本）\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), len(changed)))
            f.write('- 当前 VERSION：%s\n' % (version() or '(空)'))
            for p in changed:
                f.write('- %s  sha256=%s\n' % (os.path.relpath(p, ROOT), cur[p][:16]))
            f.write('- 若这是有意的改动：bump VERSION、记 交接\\脊髓-变更日志.md；改到工具描述要重启。\n')
    json.dump({'files': cur, 'status_ok': ok, 'at': int(time.time())}, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('changed', len(changed))


if __name__ == '__main__':
    main()