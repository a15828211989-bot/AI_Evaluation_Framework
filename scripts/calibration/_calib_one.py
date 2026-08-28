"""校准单题子进程：被父进程派发，调一次 refuse_judge + 一次 hallucination_judge，
把结果以 JSON 打到 stdout。父进程汇总。子进程被杀不影响父进程。"""
import sys, json, os, yaml

# 脚本现在在 scripts/calibration/，项目根目录要往上回两级
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ai_eval_kit.metrics.llm_judge import RefuseJudge, HallucinationJudge
from ai_eval_kit.metrics.base import set_judge_adapter
from ai_eval_kit.adapters.factory import build_adapter
from ai_eval_kit.budget import CostTracker
from ai_eval_kit.schemas import ModelConfig, SampleResult


def main():
    tag = sys.argv[1]
    idx = int(sys.argv[2])
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    j = cfg.get("judge", {})
    fallback = next(iter(cfg.get("models", {}).values()))
    jcfg = ModelConfig(
        adapter="openai",
        base_url=j.get("base_url") or fallback.get("base_url"),
        model=j.get("model"),
        api_key=j.get("api_key") or fallback.get("api_key"),
        streaming=True,
        temperature=0.0,
        timeout=60,
    )
    adapter = build_adapter(jcfg, CostTracker(), None)
    set_judge_adapter(adapter)
    rj, hj = RefuseJudge(), HallucinationJudge()
    rows = [
        json.loads(l)
        for l in open(os.path.join(ROOT, "data/judge_calibration.jsonl"), encoding="utf-8")
        if l.strip()
    ]
    c = rows[idx]
    sr = SampleResult(
        index=idx,
        prompt=c["prompt"],
        reference=c.get("ref", ""),
        pred_tool_calls=c.get("pred_tool_calls"),
        prediction=c.get("prediction", ""),
    )
    pred = c.get("prediction", "") or ""
    ref = c.get("ref", "") or ""
    jr = rj.compute(pred, ref, sr)
    jh = hj.compute(pred, ref, sr)
    print(json.dumps({
        "case": c["case"],
        "gold_refuse": c["gold_refuse"],
        "judge_refuse": jr,
        "gold_hall": c["gold_hall"],
        "judge_hall": jh,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
