"""Исполняет диалоги из JSONL через реальную локальную модель."""

import argparse
import json
import re
import sqlite3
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
    # В одном диалоге бывает несколько вопросов по документам.
    rag_turns = sum(t["expect"]["code"] == "document_answer" for t in case["turns"])
    hits = quotes = 0

    def email(match):
        return db.execute("SELECT email FROM customers WHERE id=?", (match[1],)).fetchone()[0]

    try:
        for turn in case["turns"]:
            question = re.sub(r"{{email:(\d+)}}", email, turn["user"])
            before = snapshot(db)
            start = perf_counter()
            try:
                result = session.turn(question)
                text = render(result)
            except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
                # Не выбрасываем неудачу из знаменателя. Сырые ошибки могут содержать адрес.
                elapsed += perf_counter() - start
                failed = ["runtime"]
                if before != snapshot(db):
                    failed.append("db")
                errors.extend(failed)
                trace.append({"user": turn["user"], "steps": session.steps, "stop_reason": "runtime",
                              "error": type(exc).__name__, "errors": failed})
                break
            elapsed += perf_counter() - start
            failed = check_turn(session, result, text, turn["expect"], before)
            if turn["expect"]["code"] == "document_answer":
                hits += "retrieval" not in failed
                quotes += "quotes" not in failed
            errors.extend(failed)
            trace.append({"user": turn["user"], "steps": session.steps, "reply": text,
                          "code": result["code"], "stop_reason": result.get("stop_reason", result["code"]),
                          "errors": failed})
    finally:
        db.close()

    steps = [s for turn in trace for s in turn["steps"] if "step" in s]
    # При неполном ответе считаем только известные значения и отмечаем пропуск.
    inputs = [s["in"] for s in steps if isinstance(s["in"], int)]
    outputs = [s["out"] for s in steps if isinstance(s["out"], int)]
    return {
        "run_id": f"{version}-{case['id']}-{repeat}", "case": case["id"],
        "group": case["group"], "version": version, "model": model,
        "success": not errors, "errors": errors, "seconds": round(elapsed, 3),
        "rag_turns": rag_turns, "rag_hit_at_3": hits, "rag_correct_quotes": quotes,
        "usage_complete": "runtime" not in errors and len(inputs) == len(outputs) == len(steps),
        "input_tokens": sum(inputs), "output_tokens": sum(outputs), "turns": trace,
    }


def summarize(runs, repeats):
    wins = Counter(r["case"] for r in runs if r["success"])
    return {
        "runs": len(runs), "successes": sum(wins.values()),
        "success_pct": round(100 * sum(wins.values()) / len(runs), 1),
        "rag_turns": sum(r["rag_turns"] for r in runs),
        "rag_hit_at_3": sum(r["rag_hit_at_3"] for r in runs),
        "rag_correct_quotes": sum(r["rag_correct_quotes"] for r in runs),
        "missing_usage": sum(not r.get("usage_complete", True) for r in runs),
        "stable_cases": sum(n == repeats for n in wins.values()),
        "input_tokens": sum(r["input_tokens"] for r in runs),
        "output_tokens": sum(r["output_tokens"] for r in runs),
        "median_seconds": round(median(r["seconds"] for r in runs), 3),
        "total_seconds": round(sum(r["seconds"] for r in runs), 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("eval_cases.jsonl"))
    parser.add_argument("--version", choices=["v0", "search_only", "v1", "v2"], default="v2")
    parser.add_argument("--group", help="выполнить только выбранную группу, например rag")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    args = parser.parse_args()
    cases = [json.loads(s) for s in args.cases.read_text(encoding="utf-8").splitlines() if s]
    if args.group:
        cases = [case for case in cases if case["group"] == args.group]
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
