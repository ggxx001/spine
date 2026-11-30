# -*- coding: utf-8 -*-
# 行为预测.py —— 从脊髓的动作账本（trace.jsonl）学「这一步会不会失败」
#
# 2026-11-28 第二次改。第一次改完读 实验数据.jsonl，970 条、失败 27%，
# 但那个文件里脊髓的动作根本不在——它记的是常驻观察的心跳（observe / vision-watch），
# 真操作是 手眼.py / 弧.py 那套老脚本留下的。脊髓自己的账本是 trace.jsonl：
# 4,828 条、失败 34.3%、每条带 verb / rc / why / window / stages —— 信号比 kind 丰富得多。
# 所以数据源换成 trace.jsonl，特征用 verb，标签用 ok。
import os, sys, json, collections
import torch, torch.nn as nn

BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "trace.jsonl")
MODEL = os.path.join(BASE, "训练", "ui-detect", "行为模型.pt")
K = 4


def _ts_sec(r):
    t = r.get("ts")
    if isinstance(t, (int, float)):
        v = float(t)
        return v / 1000.0 if v > 1e11 else v
    if isinstance(t, str):
        try:
            from datetime import datetime
            return datetime.fromisoformat(t).timestamp()
        except Exception:
            return 0.0
    return 0.0


def load():
    rows = []
    for line in open(DATA, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if not r.get("verb") or r.get("ok") is None:
            continue
        # 老记录没有 state：按 ok 补一个，免得整批被丢掉
        st = r.get("state") or ("ok" if r.get("ok") is not False else "no_effect")
        # 老记录没有 state，只能靠 why 里有没有「拒绝」回溯；新记录直接有 state。
        if st == "no_effect" and "拒绝" in str(r.get("why") or ""):
            st = "refused"
        # refused = 工具在正常工作（点桌面、空参数、窗口最小化），不是失败，不能当负样本学
        if st == "refused":
            continue
        r["_state"] = st
        rows.append(r)
    rows.sort(key=_ts_sec)
    return rows


def main():
    rows = load()
    n_all = len(rows)
    fails = sum(1 for r in rows if r["_state"] != "ok")
    print(json.dumps({"可用记录": n_all, "真失败": fails,
                      "真失败率": round(fails / max(1, n_all), 3)}, ensure_ascii=False))

    # 每个动词自己的失败率——如果模型只需背这张表就够了，那它没学到序列上的东西
    byverb = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        v = byverb[r["verb"]]
        v[0] += 1
        if r["_state"] != "ok":
            v[1] += 1
    print("\n各动词失败率（按次数前 12）:")
    for vb, (c, f) in sorted(byverb.items(), key=lambda kv: -kv[1][0])[:12]:
        print("  %-12s n=%-5d 失败率 %.2f" % (vb, c, f / c))

    tok = ['%s:%s' % (r.get("verb"), "ok" if r.get("ok") is not False else "fail") for r in rows]
    labels = [1 if r["_state"] == "ok" else 0 for r in rows]
    vocab = {k: i for i, k in enumerate(sorted(set(tok)))}
    idx = [vocab[t] for t in tok]
    V = len(vocab)

    X, Y = [], []
    for i in range(K, len(idx)):
        X.append(idx[i - K:i])
        Y.append(labels[i])
    n = len(X)
    split = int(n * 0.8)
    Xtr, Ytr = torch.tensor(X[:split]), torch.tensor(Y[:split])
    Xva, Yva = torch.tensor(X[split:]), torch.tensor(Y[split:])
    print(json.dumps({"样本": n, "训练": split, "验证": n - split,
                      "验证集失败率": round(1 - sum(Y[split:]) / max(1, n - split), 3)},
                     ensure_ascii=False))

    class Net(nn.Module):
        def __init__(s, V, H=32):
            super().__init__()
            s.e = nn.Embedding(V, H)
            s.g = nn.GRU(H, H, batch_first=True)
            s.f = nn.Linear(H, 2)

        def forward(s, x):
            h, _ = s.g(s.e(x))
            return s.f(h[:, -1])

    model = Net(V)
    opt = torch.optim.Adam(model.parameters(), lr=0.01)
    lossf = nn.CrossEntropyLoss()
    for ep in range(300):
        opt.zero_grad()
        out = model(Xtr)
        loss = lossf(out, Ytr)
        loss.backward()
        opt.step()
        if (ep + 1) % 100 == 0:
            print('epoch %d loss %.3f' % (ep + 1, loss.item()))

    with torch.no_grad():
        tr_acc = (model(Xtr).argmax(1) == Ytr).float().mean().item()
        pv = model(Xva).argmax(1)
        va_acc = (pv == Yva).float().mean().item()
        tp = int(((pv == 0) & (Yva == 0)).sum())
        fp = int(((pv == 0) & (Yva == 1)).sum())
        fn = int(((pv == 1) & (Yva == 0)).sum())
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0

    ok_n = int(sum(Yva).item())
    fail_n = len(Yva) - ok_n
    base_majority = max(ok_n, fail_n) / max(1, len(Yva))
    pers = sum(1 for i in range(split, n) if labels[i] == labels[i - 1]) / max(1, n - split)
    best = max(base_majority, pers)
    print(json.dumps({
        "train_acc": round(tr_acc, 3), "val_acc": round(va_acc, 3),
        "baseline_majority": round(base_majority, 3),
        "baseline_persistence": round(pers, 3),
        "fail_precision": round(prec, 3), "fail_recall": round(rec, 3), "fail_f1": round(f1, 3),
        "verdict": ("可用" if (va_acc > best and f1 > 0.5)
                    else "没学到：准确率没超基线 %.3f 或失败类 F1 %.3f 太低" % (best, f1)),
    }, ensure_ascii=False))

    torch.save({"state": model.state_dict(), "vocab": vocab, "K": K,
                "任务": "看前 %d 步 verb 预测当前会不会失败" % K}, MODEL)
    print("saved", MODEL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
