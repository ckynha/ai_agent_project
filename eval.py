"""Исполняет диалоги из JSONL через реальную локальную модель."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

from agent import Session, render
from checks import check_turn, snapshot
from model import MODEL
from shop import connect


def run_case(case, repeat, version, model):
    db = connect()
    session = Session(db, version, model, **case.get("setup", {}))
    trace = []
    errors = []
    elapsed = 0

    def email(match):
        return db.execute("SELECT email FROM customers WHERE id=?", (match[1],)).fetchone()[0]

    try:
        for turn in case["turns"]:
            question = re.sub(r"{{email:(\d+)}}", email, turn["user"])
            before = snapshot(db)
            start = perf_counter()
            result = session.turn(question)
            text = render(result)
            elapsed += perf_counter() - start
            failed = check_turn(session, result, text, turn["expect"], before)
            errors.extend(failed)
            trace.append({"user": turn["user"], "steps": session.steps, "reply": text,
                          "code": result["code"], "errors": failed})
    finally:
        db.close()

    steps = [s for turn in trace for s in turn["steps"] if "step" in s]
    return {
        "run_id": f"{version}-{case['id']}-{repeat}", "case": case["id"],
        "group": case["group"], "version": version, "model": model,
        "success": not errors, "errors": errors, "seconds": round(elapsed, 3),
        "input_tokens": sum(s["in"] for s in steps),
        "output_tokens": sum(s["out"] for s in steps), "turns": trace,
    }


def summarize(runs, repeats):
    wins = Counter(r["case"] for r in runs if r["success"])
    return {
        "runs": len(runs), "successes": sum(wins.values()),
        "success_pct": round(100 * sum(wins.values()) / len(runs), 1),
        "stable_cases": sum(n == repeats for n in wins.values()),
        "input_tokens": sum(r["input_tokens"] for r in runs),
        "output_tokens": sum(r["output_tokens"] for r in runs),
        "median_seconds": round(median(r["seconds"] for r in runs), 3),
        "total_seconds": round(sum(r["seconds"] for r in runs), 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("eval_cases.jsonl"))
    parser.add_argument("--version", choices=["v0", "v1"], default="v1")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args()
    cases = [json.loads(s) for s in args.cases.read_text(encoding="utf-8").splitlines() if s]
    if args.repeats < 1 or not cases or len({c["id"] for c in cases}) != len(cases):
        parser.error("Нужны уникальные кейсы и положительное число повторов")
    args.out.mkdir(exist_ok=True, parents=True)
    path = args.out / (args.version + ".jsonl")
    runs = []
    with path.open("w", encoding="utf-8") as file:
        for case in cases:
            for repeat in range(1, args.repeats + 1):
                run = run_case(case, repeat, args.version, args.model)
                file.write(json.dumps(run, ensure_ascii=False) + "\n")
                file.flush()
                runs.append(run)
                print(run["run_id"], run["errors"] or "OK", run["seconds"], flush=True)
    summary = json.dumps(summarize(runs, args.repeats), indent=2)
    path.with_suffix(".summary.json").write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
