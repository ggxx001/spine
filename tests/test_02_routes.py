# -*- coding: utf-8 -*-
"""不变量 2：/v1 前缀覆盖 + 旧路径仍可用但标明废弃。

判据用「同一路径打内环与打网关，读数必须一致」—— 这比逐个断言 200 更硬：
网关只是剥 3 个字符，多一条少一条、剥错一个字符，状态码或 body 立刻分叉。
路由清单不写死在测试里，从包内引擎源码里读，免得源码加了路由这里忘改。
"""
from __future__ import annotations

import json
import re

from _kit import ENGINE, http

SRC = ENGINE / "反射服务.py"


def engine_routes() -> list[str]:
    text = SRC.read_text(encoding="utf-8")
    found = set(re.findall(r'path\.startswith\("(/[^"]*)"\)', text))
    found |= set(re.findall(r'path\s*==\s*"(/[^"]*)"', text))
    # 2026-12-06 复审 m2：`if path in ("/metrics", "/metrics/"):` 这种写法原来漏掉了，
    # /metrics（包内状态条）整条逃出了「/v1 与内环一致」的比对。
    for group in re.findall(r'path\s+in\s*\(([^)]*)\)', text):
        found |= set(re.findall(r'"(/[^"]*)"', group))
    # /shutdown 会关服务，/task/<id> 之类要 id，不参与「GET 可达」比对
    skip = {"/shutdown"}
    out = []
    for r in sorted(found):
        if r in skip:
            continue
        out.append(r)
    return out


def test_engine_has_expected_public_routes():
    routes = engine_routes()
    for must in ("/health", "/healthz", "/status", "/interfaces", "/tasks", "/epoch", "/do", "/perceive",
                 "/metrics"):
        assert must in routes, "引擎路由清单里没有 %s（正则或源码变了，先看这一句）" % must
    # 抽取器本身也要设防：漏了一种写法，路由数会突然掉下去，这条先红
    assert len(routes) >= 20, "只抽出 %d 条路由，抽取器八成漏了写法" % len(routes)


def test_every_get_route_has_v1_counterpart(serve):
    mismatches = []
    for route in engine_routes():
        if route.endswith("/"):  # 前缀路由（/task/），裸路径不是合法请求
            path = route + "00000000"
        else:
            path = route
        st_i, _, body_i = http(serve.inner + path, timeout=30)
        st_g, _, body_g = http(serve.gateway + "/v1" + path, timeout=30)
        same_status = st_i == st_g
        # body 可能带网关自己的字段（deprecated），所以只比「业务主体」：状态码 + 引擎自己的 ok/error 键
        try:
            a, b = json.loads(body_i), json.loads(body_g)
            same_body = (a.get("ok") == b.get("ok")) and (a.get("error") == b.get("error"))
        except Exception:
            same_body = True
        if not (same_status and same_body):
            mismatches.append({"route": path, "inner": st_i, "gateway": st_g,
                               "inner_body": body_i[:160], "gateway_body": body_g[:160]})
    assert not mismatches, "以下路由 /v1 与内环不一致：\n%r" % (mismatches,)


def test_legacy_health_200_but_marked_deprecated(serve):
    st, hdrs, body = http(serve.gateway + "/health")
    assert st == 200
    assert "deprecation" in hdrs, "旧 /health 缺 Deprecation 头"
    d = json.loads(body)
    assert d.get("deprecated") is True
    assert d.get("use") == "/v1/health"


def test_unknown_path_is_404_with_hint(serve):
    st, _, body = http(serve.gateway + "/definitely-not-a-route")
    assert st == 404
    d = json.loads(body)
    assert d.get("ok") is False
    assert "/v1" in (d.get("hint") or "")


def test_gateway_does_not_hold_fixed_port(serve):
    # 默认 port=0：网关端口必须是启动时现挑的，不是 8811（那台机器上可能有别人的反射服务）
    assert serve.startup["gateway"].rsplit(":", 1)[-1] != "8811"
    assert serve.startup["inner"].rsplit(":", 1)[-1] != "8811"
