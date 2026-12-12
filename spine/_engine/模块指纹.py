# 生成物，勿手改；源=工具/界面反射/模块指纹.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
# 用途：关键模块指纹 —— 反射服务进程启动时给「本仓库自有、已加载」的 .py 记一份 sha256（加载时刻的内容），
#       /version 把它和磁盘当前 sha256 一起吐出来，版本对账.py 据此判「跑着的服务是不是磁盘上这份代码」。
#       单独成文件是为了让反射服务.py 与 版本对账.py 共用同一套「哪些文件算关键模块 / 怎么算 sha256」，
#       避免两边口径分叉。
"""关键模块指纹（stdlib only，不 import 项目里任何重模块）。

口径（三条，改之前先想清楚）：
1. 只算**本仓库自有**的 .py：路径落在 ROOT 下，且没有落在 EXCLUDE_DIRS / 不是 _bak*、*.bak。
   标准库、site-packages、node_modules、插件\ 全排除——它们的哈希变动跟她改代码无关。
2. loaded_sha256 在**模块被 import 的那一刻**取一次就冻结：start() 装一个 sys.addaudithook 只旁听 "import"
   事件，事件里（loader 真正读源文件之前）把该 .py 的字节哈希下来记成 pending，登记时优先用这份 pending。
   抓不到 pending 的模块（启动时就已在 sys.modules 里、或 import 事件里没有文件名）退回「登记瞬间的磁盘
   字节」，并在条目上标 baseline="disk-fallback" —— 那一条有 Δ 窗口，别当严格同源看。
   之后磁盘再改，loaded 不变、disk 变 → match=false。这正是要抓的东西：进程里跑的旧字节 vs 磁盘上的新字节。
3. disk_sha256 每次 snapshot 现算。关键路径（_item() 与备份校验）一律 no_cache=True —— 缓存键
   (路径, mtime_ns, size, ctime_ns) 挡不住「同尺寸改字节再把 mtime 拍回去」，判据不能建在这种缓存上；
   缓存只留给 --list/modules 这类无关判定的重复读。
4. **只有磁盘上真实存在、能读到字节的文件才进「关键模块」集合**（review-7 判据 1/2）：
   登记时路径不存在 → 不登记，并落一行「X 不在磁盘，未纳管（来源：…）」；
   登记时存在、后来被删/搬走 → 不进 count/match/mismatch，单独进 /version 的 unbacked 列表。
   一个删掉的文件不许把 ok 打成 false —— 否则换版闸永远回滚。

懒加载模块（脊髓统/任务 等 import 得晚）由 start() 起的后台线程每隔几秒补登记一次；补登记的条目 late=true。
"""
import os
import sys
import threading
import time

# ROOT：本文件在 <仓库>\工具\界面反射\模块指纹.py，往上三层就是仓库根
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 这些目录名出现在路径里就整枝排除（第三方/缓存/暂存/不该算进指纹的东西）
EXCLUDE_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", "site-packages", "dist-packages",
    ".venv", "venv", "env", ".tox", ".mypy_cache", ".pytest_cache",
    ".rollback", "temp", ".tmp", ".superworker", ".cache",
    "插件",  # 硬边界：插件\ 不碰，也不进指纹
}

CACHE = {}          # 展示缓存：(normpath, mtime_ns, size, ctime_ns) -> sha256（**判据不许用**，见 sha256_of）
LOADED = {}         # module name -> {module, file(abs), loaded_sha256, first_seen, late}
# C4（review-3 2026-12-07）：sys.modules 扫不到的那类模块 —— 反射服务把 脊髓2.py / 脊髓统.py
# exec 进私有命名空间（一个进程内只加载一次、一个不进 sys.modules），原来两个都不在指纹里：
# 翻它们一个字节，/version 照样 count=9 全绿。这里给「加载方自己登记」留一个口：
# 加载方按**实际 exec 的那份字节**算 sha256 交进来（register_loaded_file），磁盘值仍每次现读。
_EXTRA = {}         # key -> {file(abs), loaded_sha256, first_seen, note, baseline="exec"}
_LOCK = threading.Lock()
_T0 = time.time()
_STARTED = {"on": False}
_LOG = {"fn": None}   # 服务把日志函数交进来（register_from_sys_modules 里「未纳管」要落一行日志）
_LOGGED = set()


def set_log(fn):
    """服务启动时把日志函数交进来；拿不到就静默（不影响任何判据）。"""
    _LOG["fn"] = fn


def _log_once(key, msg):
    """同一件事只落一次日志（后台每 3s 扫一遍 sys.modules，不然会刷屏）。"""
    if key in _LOGGED:
        return
    _LOGGED.add(key)
    fn = _LOG["fn"]
    if fn is None:
        return
    try:
        fn(msg)
    except Exception:
        pass


def _norm(p):
    return os.path.normcase(os.path.abspath(p))


def _segments(p):
    return {s.lower() for s in os.path.normpath(p).split(os.sep) if s}


def is_repo_py(path, root=None):
    """这个文件算不算「本仓库自有、需要进指纹」的 .py。"""
    if not path or not str(path).lower().endswith(".py"):
        return False
    try:
        p = _norm(path)
        r = _norm(root or ROOT)
        if not (p == r or p.startswith(r + os.sep)):
            return False
    except Exception:
        return False
    segs = _segments(p)
    if segs & {s.lower() for s in EXCLUDE_DIRS}:
        return False
    name = os.path.basename(p).lower()
    if name.endswith(".bak") or name.startswith("_bak") or ".bak_" in name:
        return False
    return True


def _hash_file(p):
    """真读一遍文件算 sha256（不走缓存）。读不到回 ""。"""
    try:
        import hashlib
        h = hashlib.sha256()
        with open(p, "rb") as f:
            while True:
                b = f.read(262144)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()
    except Exception:
        return ""


def sha256_of(path, no_cache=True):
    """磁盘当前 sha256。读不到回 ""。

    默认**不缓存**（no_cache=True，2026-12-07 review-2 M2）。原来默认走缓存，键是
    (mtime_ns, size, ctime_ns)——在 Windows 上挡不住「同尺寸改字节 + 把 mtime 拍回去」：
    Windows 的 st_ctime 是**创建时间**，改内容它不变；同长度改写时 size 也不变，于是缓存命中旧值，
    判同源会假绿（探针 probe_cache 实测 same_size=True / ctime_changed=False / cache_fooled=True）。
    Linux 上 st_ctime 是 inode 变更时间，能挡这一手，但这份代码只跑 Windows，别指望它。

    no_cache=False 才查/写 CACHE，且只许用在**不进判据**的地方（给人看的列表、进度、日志）：
      * 代价：每次真读一遍文件。本仓库 9 个关键模块合计 ~0.6MB，实测一次 snapshot() 8–14ms；
        换版校验是人工一秒一回的操作，这点 IO 不值得拿判据正确性去换。
      * 缓存省下的时间在这个量级下测不出来（同一批文件第二次也就快 3–5ms）。
    判据路径（模块指纹._item、版本对账 备份/写回校验）一律用默认值（不缓存）。
    """
    try:
        p = _norm(path)
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size, getattr(st, "st_ctime_ns", 0))
    except Exception:
        return ""
    if not no_cache:
        hit = CACHE.get(key)
        if hit is not None:
            return hit
    v = _hash_file(p)
    if not v:
        return ""
    if not no_cache:
        CACHE[key] = v
    return v


# ---- M2：import 时刻的哈希 ----
# loaded_sha256 必须是「进程里跑的字节」。靠扫描 sys.modules 再读盘，中间有最多一个扫描周期的窗口：
# 窗口内改盘，会把新字节记成 loaded，于是永远 match=true（review 实测 Δ≤3s 就能骗过）。
# 做法：把 sys.meta_path 里的 finder 各包一层，只对本仓库 .py 的 spec.loader 换成薄代理——
# 代理在 exec_module（loader 真正读源文件之前）把字节哈希挂到模块上，登记时优先取这份。
# 只观测、不改 import 语义：除了多一个 __spine_loaded_sha256__ 属性，行为与原来一致。
_HOOK = {"on": False}
_LOADED_ATTR = "__spine_loaded_sha256__"


class _HashLoader(object):
    """loader 薄代理：执行模块体之前，把源文件字节的 sha256 挂到模块上。其余属性全转发。"""

    def __init__(self, loader, origin):
        self.__dict__["_loader"] = loader
        self.__dict__["_origin"] = origin

    def __getattr__(self, name):
        return getattr(self.__dict__["_loader"], name)

    def exec_module(self, module):
        h = _hash_file(self.__dict__["_origin"])
        if h:
            try:
                module.__dict__[_LOADED_ATTR] = h
            except Exception:
                pass
        real = getattr(self.__dict__["_loader"], "exec_module", None)
        if real is None:
            return self.__dict__["_loader"].load_module(module.__name__)
        return real(module)

    def load_module(self, name):
        h = _hash_file(self.__dict__["_origin"])
        mod = self.__dict__["_loader"].load_module(name)
        if h and mod is not None:
            try:
                mod.__dict__[_LOADED_ATTR] = h
            except Exception:
                pass
        return mod


class _RepoFinder(object):
    """finder 薄代理：只改「本仓库 .py 的 loader」，别的原样返回。"""

    def __init__(self, inner):
        self.__dict__["_inner"] = inner

    def __getattr__(self, name):
        return getattr(self.__dict__["_inner"], name)

    def find_spec(self, fullname, path=None, target=None):
        spec = self.__dict__["_inner"].find_spec(fullname, path, target)
        try:
            if spec is not None and spec.loader is not None:
                origin = getattr(spec, "origin", None)
                if origin and is_repo_py(origin) and not isinstance(spec.loader, _HashLoader):
                    spec.loader = _HashLoader(spec.loader, origin)
        except Exception:
            pass
        return spec

    def invalidate_caches(self):
        try:
            return self.__dict__["_inner"].invalidate_caches()
        except Exception:
            return None


def enable_import_hook():
    """装（幂等）import 旁听：把 sys.meta_path 的 finder 各包一层。失败也不影响服务。"""
    if _HOOK["on"]:
        return True
    try:
        for i, f in enumerate(list(sys.meta_path)):
            if not isinstance(f, _RepoFinder):
                sys.meta_path[i] = _RepoFinder(f)
        _HOOK["on"] = True
    except Exception:
        _HOOK["on"] = False
    return _HOOK["on"]


def rel(path, root=None):
    try:
        return os.path.relpath(_norm(path), _norm(root or ROOT)).replace(os.sep, "/")
    except Exception:
        return str(path)


def register_from_sys_modules(late=None):
    """扫 sys.modules，把新出现的本仓库 .py 登记进 LOADED（已登记的不动，哈希不刷新）。返回新登记条数。"""
    if late is None:
        late = time.time() - _T0 > 8.0
    new = 0
    with _LOCK:
        items = list(sys.modules.items())
    for name, mod in items:
        try:
            f = getattr(mod, "__file__", None)
        except Exception:
            continue
        if not is_repo_py(f):
            continue
        try:
            p = os.path.abspath(f)
        except Exception:
            continue
        # C2（review-7 判据 1/2）：**磁盘上没有文件的一律不纳管**。
        # 原来这类条目（语义.py、恢复.py 被删后仍留在 sys.modules 里）会以 disk_sha256="" 进清单，
        # 于是 /version 恒 mismatch=2 / ok=false、版本对账恒 exit 1 —— 换版闸因此永远回滚。
        # 纳管口径定死：登记时路径必须存在且能读到字节；拿不到就读不到 sha，没有「校验」可言。
        if not os.path.isfile(p):
            _log_once("skip:" + _norm(p),
                      "%s 不在磁盘，未纳管（来源：sys.modules 里仍有该模块，__file__=%s）" % (rel(p), f))
            continue
        key = name
        if name == "__main__":
            # 服务本体是「以脚本跑起来的」，sys.modules 里叫 __main__；指纹里给它真名字
            key = os.path.splitext(os.path.basename(f))[0]
        if key in LOADED:
            continue
        # M2：优先用 import 代理在 exec_module 之前哈希下来、挂在模块上的那份字节；
        # 拿不到（启动时就已 import、loader 没被代理到）才退回「现在磁盘上的字节」并标记来源。
        try:
            h = str(getattr(mod, _LOADED_ATTR, "") or "")
        except Exception:
            h = ""
        baseline = "import" if h else "disk-fallback"
        if not h:
            h = sha256_of(p, no_cache=True)
        with _LOCK:
            if key in LOADED:
                continue
            LOADED[key] = {"module": key, "file": p,
                           "loaded_sha256": h, "first_seen": round(time.time() - _T0, 3),
                           "late": bool(late), "baseline": baseline}
            new += 1
    return new


def register_loaded_file(key, path, loaded_sha256, note=""):
    """C4：加载方登记「非 import 加载」的本仓库 .py（exec 进私有命名空间的那类）。

    调用点必须拿**真正被 exec 的字节**算 sha256 交进来（反射服务._sy2 / _spine_mod 就是先读字节、
    再 hash、再 exec 同一份字节），否则又回到「读盘和加载之间的 Δ 窗口」。
    同一 key 再次登记（热重载）会更新 loaded_sha256 —— 重载后跑的确实是新字节。
    """
    if not is_repo_py(path):
        return False
    try:
        p = os.path.abspath(path)
    except Exception:
        return False
    # C2 同口径：磁盘上读不到的文件不纳管（登记时就不存在 → 永远没有 disk 值可对）
    if not os.path.isfile(p):
        _log_once("skip:" + _norm(p),
                  "%s 不在磁盘，未纳管（来源：%s）" % (rel(p), note or "exec 加载方登记"))
        return False
    with _LOCK:
        old = _EXTRA.get(key)
        _EXTRA[key] = {"module": key, "file": p,
                       "loaded_sha256": str(loaded_sha256 or ""),
                       "first_seen": (old or {}).get("first_seen", round(time.time() - _T0, 3)),
                       "late": True, "baseline": "exec", "note": note,
                       "reloads": int((old or {}).get("reloads", 0)) + (1 if old else 0)}
    return True


def _item(name, e):
    # M1：判同源的关键路径不吃缓存（见 sha256_of 的 no_cache 说明）
    disk = sha256_of(e["file"], no_cache=True)
    return {
        "module": name,
        "file": rel(e["file"]),
        "loaded_sha256": e["loaded_sha256"],
        "disk_sha256": disk,
        # C2：disk 读不到 = 文件已不在磁盘（unbacked），不算「不一致」，单列出去
        "unbacked": not bool(disk),
        "match": bool(disk) and disk == e["loaded_sha256"],
        "late": e["late"],
        "baseline": e.get("baseline", "disk-fallback"),
        "first_seen_s": e["first_seen"],
    }


def snapshot():
    """给 /version 用：关键模块清单 + 汇总。

    C2（review-7 判据 1/2）口径：**只有磁盘上真实存在、能读到字节的文件才进「关键模块」集合**。
    读不到字节的（进程里还留着、文件已被删/搬走）不进 count/match/mismatch，也不算 mismatch，
    单独放 unbacked 列表 —— 否则一个删掉的文件能把 ok 打成 false，换版闸永远回滚。
    """
    register_from_sys_modules()
    with _LOCK:
        names = sorted(LOADED)
        extras = {k: dict(v) for k, v in _EXTRA.items()}
    all_items = [_item(n, LOADED[n]) for n in names]
    # C4：动态加载的那几个与 sys.modules 里的同一个文件去重（同一份文件只算一条）
    seen = {_norm(i["file"] if os.path.isabs(i["file"]) else os.path.join(ROOT, i["file"])) for i in all_items}
    for k in sorted(extras):
        e = extras[k]
        if _norm(e["file"]) in seen:
            continue
        it = _item(k, e)
        it["dynamic"] = True
        it["note"] = e.get("note", "")
        it["reloads"] = e.get("reloads", 0)
        all_items.append(it)
    items = [i for i in all_items if not i.get("unbacked")]
    unbacked = [i for i in all_items if i.get("unbacked")]
    matched = sum(1 for i in items if i["match"])
    return {
        "count": len(items),
        "match": matched,
        "mismatch": len(items) - matched,
        "ok": len(items) > 0 and matched == len(items),
        # C2：运行字节来自一个已不存在的文件 —— 单独报，不混进 mismatch，不参与 ok
        "checked": len(all_items),
        "unbacked_count": len(unbacked),
        "unbacked": [{"module": i["module"], "file": i["file"],
                      "loaded_sha256": i["loaded_sha256"], "note": i.get("note", "")}
                     for i in unbacked],
        # M3：/version 是免 token 的，别把绝对路径交出去（只给仓库目录名）
        "root_name": os.path.basename(ROOT),
        "items": items,
    }


def _loop(interval, log):
    while True:
        try:
            n = register_from_sys_modules()
            if n and log:
                log("模块指纹 补登记 %d 个懒加载模块（累计 %d）" % (n, len(LOADED)))
        except Exception as e:
            if log:
                log("模块指纹 补登记失败（不影响服务）：%r" % (e,))
        time.sleep(interval)


def start(interval=3.0, log=None):
    """启动期：先装 import 旁听钩子（M2），再立即登记一次（此时已 import 的都算「启动模块」），起后台线程补登记。"""
    enable_import_hook()
    set_log(log)
    register_from_sys_modules(late=False)
    if not _STARTED["on"]:
        _STARTED["on"] = True
        threading.Thread(target=_loop, args=(interval, log), name="spine-modfp", daemon=True).start()
    return len(LOADED)


if __name__ == "__main__":
    # 自检：把当前解释器的已加载模块按本口径打一遍（不启服务）
    s = snapshot()
    print("root=%s count=%d match=%d mismatch=%d ok=%s"
          % (s["root_name"], s["count"], s["match"], s["mismatch"], s["ok"]))
    for it in s["items"]:
        print("  %-8s %s %s" % ("ok" if it["match"] else "STALE", it["file"], it["disk_sha256"][:12]))
