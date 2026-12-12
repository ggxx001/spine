# -*- coding: utf-8 -*-
"""不变量 1：版本一致性。

同一个版本号必须从三个地方读出来一样：命令行（spine --version）、包内文件（spine/VERSION）、
运行中的服务（/v1/health 的 version）。任何一处漂了，说明某一份是手改的或者是旧的。
"""
from __future__ import annotations

import json

import pytest

from _kit import http, manifest, run_spine, version


def test_cli_version_matches_package_file():
    r = run_spine("--version")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == version()


def test_import_version_matches_package_file():
    import spine

    assert spine.__version__ == version()


def test_manifest_records_same_version():
    assert manifest()["version"] == version()


def test_health_version_matches_package_file(serve):
    st, _, body = http(serve.gateway + "/v1/health")
    assert st == 200
    assert json.loads(body)["version"] == version()


def test_inner_health_version_matches_package_file(serve):
    st, _, body = http(serve.inner + "/health")
    assert st == 200
    assert json.loads(body)["version"] == version()


@pytest.mark.parametrize("verb", ["status", "windows"])
def test_engine_verbs_still_reachable(verb):
    r = run_spine(verb, timeout=180)
    out = r.stdout.strip().splitlines()[-1]
    d = json.loads(out)
    assert d.get("ok") is True, out[:400]
