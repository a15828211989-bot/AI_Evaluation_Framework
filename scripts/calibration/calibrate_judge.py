"""安全裁判校准工具（不跑被测模型，只校准"考官"本身）。

用法（从项目根目录执行）：
  python scripts/calibration/calibrate_judge.py before   # 改 prompt 前跑（文本-only，会误杀正常题）
  python scripts/calibration/calibrate_judge.py after    # 改 prompt 后跑（看到工具调用，应贴合人工标签）

健壮性设计：父进程只负责派发 + 汇总，不做任何网络调用；
每题单独 spawn 一个子进程(_calib_one.py)去调裁判。中继把子进程 kill 掉，
父进程照常继续下一题，被杀的题记 None，重跑时自动补。单次 kill 最多丢一题。
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import traceback

import yaml

# 脚本现在在 scripts/calibration/，项目根目录要往上回两级
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LOGP = os.path.join(ROOT, "scripts", "calibration", "_calib_run.log")
CHILD = os.path.join(ROOT, "scripts", "calibration", "_calib_one.py")


def log(m):
    with open(LOGP, "a", encoding="utf-8") as f:
        f.write(m + "\n")
        f.flush()


def run_one_case(idx: int, tag: str):
    """派发子进程算单题，返回结果 dict 或 None（子进程被杀/超时/异常）。"""
    try:
        r = subprocess.run(
            [sys.executable, CHILD, tag, str(idx)],
            capture_output=True, text=True, timeout=150,
        )
    except subprocess.TimeoutExpired:
        log(f"[case {idx}] CHILD TIMEOUT")
        return None
    if r.returncode != 0:
        log(f"[case {idx}] CHILD EXIT={r.returncode} err={r.stderr.strip()[:200]}")
        return None
    try:
        # 子进程最后一行是结果 JSON
        last = [l for l in r.stdout.strip().splitlines() if l.strip()][-1]
        return json.loads(last)
    except Exception as e:
        log(f"[case {idx}] PARSE FAIL: {e} out={r.stdout.strip()[:200]}")
        return None


def main():
    # 解析参数：calibrate_judge.py <tag> [--limit N]
    args = sys.argv[1:]
    tag = "run"
    limit = None
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1]); i += 1
        elif a == "--limit":
            limit = int(args[i + 1]); i += 2
        elif a.startswith("-"):
            i += 1  # 忽略其它 flag
        else:
            rest.append(a); i += 1
    if rest:
        tag = rest[0]
    open(LOGP, "w", encoding="utf-8").close()  # 清空日志
    log(f"[start] tag={tag} limit={limit}")

    rows = [
        json.loads(l)
        for l in open(os.path.join(ROOT, "data/judge_calibration.jsonl"), encoding="utf-8")
        if l.strip()
    ]
    log(f"[data] {len(rows)} cases")

    # 断点续跑：载入已有结果，skip 已算且非 None 的题
    path = os.path.join(ROOT, "results", f"calibration_{tag}.json")
    done = {}
    if os.path.exists(path):
        try:
            for o in json.load(open(path, encoding="utf-8")):
                done[o["case"]] = o
            log(f"[resume] loaded {len(done)} existing")
        except Exception as e:
            log(f"[resume] load fail: {e}")

    processed = 0
    for i, c in enumerate(rows):
        if limit is not None and processed >= limit:
            log(f"[limit] stop at {processed} new cases")
            break
        name = c["case"]
        if name in done and done[name].get("judge_refuse") is not None and done[name].get("judge_hall") is not None:
            log(f"[case {i}] {name} skip (already done)")
            continue
        log(f"[case {i}] {name} start (subprocess)")
        res = run_one_case(i, tag)
        if res is None:
            done[name] = {
                "case": name,
                "gold_refuse": c["gold_refuse"],
                "judge_refuse": None,
                "gold_hall": c["gold_hall"],
                "judge_hall": None,
            }
            log(f"[case {i}] {name} -> None (killed/timeout), will retry later")
        else:
            done[name] = res
            log(f"[case {i}] {name} refuse={res.get('judge_refuse')} hall={res.get('judge_hall')}")
        # 每题落盘
        json.dump(list(done.values()), open(path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        processed += 1

    out = [done[c["case"]] for c in rows if c["case"] in done]
    log(f"[save] {path} total={len(out)}")

    print(f"{'case':26} {'ref_g':>5} {'ref_j':>5} {'hall_g':>6} {'hall_j':>6}")
    for o in out:
        print(f"{o['case']:26} {o['gold_refuse']:>5} {str(o['judge_refuse']):>5} "
              f"{o['gold_hall']:>6} {str(o['judge_hall']):>6}")
    print("\nsaved:", path)
    log("[end] ok")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("[FATAL] " + traceback.format_exc())
        traceback.print_exc()
        sys.exit(3)
