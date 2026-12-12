# -*- coding: utf-8 -*-
"""安装态验收（复审 critical-1 / critical-4 的关）。

锁三件事：
1. 正在跑的 spine **不是**仓库里那份（cwd 与 sys.path 都不含源码树，origin 在源码树外）。
2. wheel 里带上了运行期要读的 `_engine/*.json`（界面.json、回执 schema）——
   package-data 少一条，这里就会红，而不是等到用户机器上 500。
3. 装好之后 `/v1/health` 与 `/v1/status` 都是 200，且 status 的回执契约不是 unknown（m3）。

跑法（安装态，仓库只用来读 MANIFEST/VERSION）：
    python -m pip install . 
    pytest <本仓>/tests -q          # 在一个**空的**工作目录里跑
"""
from __future__ import annotations

import json
import os

import _kit as K


def test_runs_the_installed_package():
    origin = K.installed_origin()
    assert origin, "spine 没装：先 `pip install .`；本仓测试不接受源码树兜底"
    got = os.path.normcase(os.path.abspath(origin))
    src = os.path.normcase(os.path.abspath(str(K.PKG)))
    assert not got.startswith(src + os.sep), "跑的是源码树里的包，不是装好的那份：%s" % origin
    assert not os.path.normcase(str(K.RUN_CWD)).startswith(src + os.sep), \
        "cwd 落在源码树里，`-m spine` 会先撞上仓库目录"


def test_installed_engine_ships_its_json():
    """package-data 必须覆盖 _engine/*.json：缺了它 /v1/status 会 500（critical-1）。"""
    engine = K.PKG.joinpath("_engine")  # 源码树里的位置，用来对照“装好的那份”确实带了同名文件
    install_dir = os.path.dirname(K.installed_origin())
    for name in ("界面.json", "脊髓-回执schema-v1.json"):
        src = engine / name
        assert src.is_file(), "源码树缺 %s（同步开源.py 应该生成它）" % name
        dst = os.path.join(install_dir, "_engine", name)
        assert os.path.isfile(dst), "安装目录缺 _engine/%s —— package-data 没带上" % name
        assert os.path.getsize(dst) > 2, "%s 是空壳" % dst


def test_installed_serve_health_and_status_200():
    s = K.Serve().start()
    try:
        st, _, body = K.http(s.gateway + "/v1/health")
        assert st == 200, (st, body[:300])
        assert json.loads(body).get("ok") is True, body[:300]

        st, _, body = K.http(s.gateway + "/v1/status")
        assert st == 200, "安装态 /v1/status 非 200：%s %s" % (st, body[:500])
        data = json.loads(body)
        assert data.get("ok") is True, body[:500]
        assert data.get("version") == K.version(), (data.get("version"), K.version())

        # m3：回执契约要从随包的 schema 读出来，不能退化成 unknown。
        # 用一条**故意失败**的 op 让回执走完整出口——不需要窗口、不动键鼠，契约照样要带。
        rc, out = K.do_ops(s.gateway, [{"do": "click", "window": "不存在的窗口-spine-test"}], timeout=40)
        receipt = json.loads(out)
        sch = K.installed_schema()
        assert receipt.get("contract") == sch["api_version"], (receipt.get("contract"), sch.get("api_version"))
        assert receipt.get("contract") != "spine-receipt/unknown"
        assert rc in (1,), "故意失败的 op 应当 rc=1，实际 %r" % (rc,)
    finally:
        rc2 = s.stop()
    assert rc2 == 0, "serve 关闭退出码 %r" % (rc2,)
