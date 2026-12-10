"""Measure the understanding module on a labelled set of utterances.

    python evidence/nlu_eval.py            print results
    python evidence/nlu_eval.py --save     also write evidence/nlu_eval_results.{json,md}

Metrics
    intent accuracy   share of utterances whose intent is exactly right
    slot precision    of the slot values the parser produced, how many are right
    slot recall       of the slot values that were expected, how many were found
    slot F1           harmonic mean of the two
    latency           median time per message for the full pipeline
                      (parse + dialogue + database + reply), repeated RUNS times

Why these metrics: a wrong intent sends the user down the wrong task, and a
wrong slot would reserve the wrong item or quantity, so both are measured
separately. Precision matters most for slots, because a wrong value is worse
than a missing one (a missing value just triggers a question).
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import Settings  # noqa: E402
from src.db import repository as repo  # noqa: E402
from src.db.seed import SEED_VERSION, reset_database  # noqa: E402
from src.nlu.rule_parser import RuleParser  # noqa: E402
from src.orchestrator import Orchestrator  # noqa: E402

RUNS = 3
SLOT_NAMES = {"item": "item_name", "location": "location_name",
              "quantity": "quantity", "request_id": "request_id"}


def evaluate(parser: RuleParser, examples: list) -> dict:
    correct_intents = 0
    true_pos = false_pos = false_neg = 0
    errors = []
    for example in examples:
        result = parser.parse(example["text"])
        intent_ok = result.intent == example["intent"]
        correct_intents += intent_ok
        slot_errors = []
        for label, key in SLOT_NAMES.items():
            expected, got = example.get(label), result.slots.get(key)
            if expected is not None and got == expected:
                true_pos += 1
            else:
                if got is not None:
                    false_pos += 1
                if expected is not None:
                    false_neg += 1
                if got != expected:
                    slot_errors.append("{}: expected {!r}, got {!r}".format(label, expected, got))
        if not intent_ok or slot_errors:
            errors.append({
                "text": example["text"],
                "expected_intent": example["intent"],
                "got_intent": result.intent,
                "slot_errors": slot_errors,
            })
    precision = true_pos / (true_pos + false_pos) if true_pos + false_pos else 0.0
    recall = true_pos / (true_pos + false_neg) if true_pos + false_neg else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "utterances": len(examples),
        "intent_accuracy": round(correct_intents / len(examples), 4),
        "intent_correct": correct_intents,
        "slot_precision": round(precision, 4),
        "slot_recall": round(recall, 4),
        "slot_f1": round(f1, 4),
        "slot_counts": {"true_positive": true_pos, "false_positive": false_pos,
                        "false_negative": false_neg},
        "errors": errors,
    }


def measure_latency(examples: list) -> dict:
    """Median per-message time of the whole pipeline, RUNS times, fresh data each run."""
    medians = []
    for _ in range(RUNS):
        with tempfile.TemporaryDirectory() as folder:
            db_path = str(Path(folder) / "latency.db")
            reset_database(db_path)
            bot = Orchestrator(Settings(
                db_path=db_path, nlu_backend="rule", ollama_url="", ollama_model="",
                ollama_timeout=1.0, model_threshold=0.6, log_dir=""))
            timings = []
            for example in examples:
                state = bot.new_state()
                started = time.perf_counter()
                bot.handle_message(example["text"], state)
                timings.append((time.perf_counter() - started) * 1000)
            medians.append(round(statistics.median(timings), 3))
    return {"runs": RUNS, "median_ms_per_run": medians,
            "median_ms": round(statistics.median(medians), 3)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()

    examples = json.loads((ROOT / "evidence" / "nlu_eval_set.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as folder:
        db_path = str(Path(folder) / "eval.db")
        reset_database(db_path)
        conn = repo.connect(db_path)
        catalog = repo.load_catalog(conn)
        conn.close()
    results = evaluate(RuleParser(catalog), examples)
    results["latency"] = measure_latency(examples)
    results["environment"] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
        "nlu_backend": "rule",
        "seed_version": SEED_VERSION,
    }

    print("Utterances      : {}".format(results["utterances"]))
    print("Intent accuracy : {:.1%} ({}/{})".format(
        results["intent_accuracy"], results["intent_correct"], results["utterances"]))
    print("Slot precision  : {:.3f}".format(results["slot_precision"]))
    print("Slot recall     : {:.3f}".format(results["slot_recall"]))
    print("Slot F1         : {:.3f}".format(results["slot_f1"]))
    print("Median latency  : {} ms per message (runs: {})".format(
        results["latency"]["median_ms"], results["latency"]["median_ms_per_run"]))
    for error in results["errors"]:
        print("  MISS {!r}: intent {} -> {}; {}".format(
            error["text"], error["expected_intent"], error["got_intent"],
            "; ".join(error["slot_errors"]) or "slots ok"))

    if args.save:
        out = ROOT / "evidence"
        (out / "nlu_eval_results.json").write_text(
            json.dumps(results, indent=2) + "\n", encoding="utf-8")
        lines = [
            "# Understanding module: evaluation results", "",
            "Generated by `python evidence/nlu_eval.py --save`. Do not edit by hand.", "",
            "| Metric | Value |", "| --- | --- |",
            "| Utterances | {} |".format(results["utterances"]),
            "| Intent accuracy | {:.1%} ({}/{}) |".format(
                results["intent_accuracy"], results["intent_correct"], results["utterances"]),
            "| Slot precision | {:.3f} |".format(results["slot_precision"]),
            "| Slot recall | {:.3f} |".format(results["slot_recall"]),
            "| Slot F1 | {:.3f} |".format(results["slot_f1"]),
            "| Median latency per message | {} ms (three runs: {}) |".format(
                results["latency"]["median_ms"],
                ", ".join(str(v) for v in results["latency"]["median_ms_per_run"])),
            "", "Environment: Python {python}, {platform}, SQLite {sqlite}, backend `{nlu_backend}`, "
            "seed `{seed_version}`.".format(**results["environment"]), "",
        ]
        if results["errors"]:
            lines += ["## Misses", "", "| Utterance | Expected intent | Got | Slot errors |",
                      "| --- | --- | --- | --- |"]
            for error in results["errors"]:
                lines.append("| {} | {} | {} | {} |".format(
                    error["text"], error["expected_intent"], error["got_intent"],
                    "; ".join(error["slot_errors"]) or "none"))
            lines.append("")
        (out / "nlu_eval_results.md").write_text("\n".join(lines), encoding="utf-8")
        print("Saved evidence/nlu_eval_results.json and .md")


if __name__ == "__main__":
    main()
