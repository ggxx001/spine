# -*- coding: utf-8 -*-
"""privacy_scan.py —— 开播/录屏前的隐私自检。
只做一件事：把当前所有可见窗口列出来，按「能不能上屏」分类，给出 GO / NO-GO。
宁严勿松：拿不准的一律算 NO-GO。
"""
import ctypes, sys
from ctypes import wintypes as wt
sys.stdout.reconfigure(encoding='utf-8')

u = ctypes.windll.user32
u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]

RISK = {
    'DSH': ['DeepSeek Harness', 'DSH NEXT'],
    '聊天': ['微信', 'WeChat', 'QQ', '钉钉', 'Telegram', 'Discord'],
    '文件': ['文件资源管理器', 'File Explorer', '此电脑', '资源管理器'],
    '浏览器': ['Edge', 'Chrome', 'Firefox', '浏览器', 'Bilibili', '哔哩哔哩', '搜索'],
    '账号': ['登录', '账号', '密码', '安全', '银行', '支付宝', '支付', '钱包'],
    'IDE/终端': ['Visual Studio', 'Code', 'Terminal', '终端', 'PowerShell', '命令提示符', 'cmd'],
    '文档': ['Word', 'Excel', '.docx', '.xlsx', '.pdf', 'OneNote'],
}

def titles():
    out = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(h, b, 512)
            t = b.value.strip()
            if t and t not in ('', 'Program Manager', 'Default IME'):
                r = wt.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                w, hh = r.right - r.left, r.bottom - r.top
                if w > 200 and hh > 120:
                    out.append((t, w, hh))
        return True
    u.EnumWindows(cb, 0)
    return out

ALLOW = ['桌宠', 'dsh-pet', 'Cortico']   # 我自己的形象，可以上屏

def classify(t):
    for a in ALLOW:
        if a.lower() in t.lower():
            return None
    for cat, kws in RISK.items():
        for k in kws:
            if k.lower() in t.lower():
                return cat
    return None

wins = titles()
bad = []
for t, w, h in wins:
    cat = classify(t)
    if cat:
        bad.append((cat, t, w, h))

print('可见窗口 %d 个' % len(wins))
for t, w, h in wins:
    print('  · %s  (%dx%d)' % (t, w, h))
print('')
if bad:
    print('NO-GO：下面这些不能出现在画面里')
    for cat, t, w, h in bad:
        print('  ✗ [%s] %s' % (cat, t))
    print('')
    print('处理办法：① 用 OBS 的「窗口采集」只抓游戏窗口，不要用「显示器采集」；② 把这些窗口最小化或关掉；③ 再跑一次本脚本，直到 NO-GO 消失。')
    sys.exit(1)
print('GO：没有发现不能上屏的窗口（仍建议只用窗口采集）')
sys.exit(0)
