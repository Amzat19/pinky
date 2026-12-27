"""Score Pinky against labelled threads. Usage: python -m evals.run dev|heldout|heldout2 [--model NAME]

Scores the whole reading step (model plus the checks in brain.verify), which is what decides
whether Pinky drafts something. Answers are cached by exact prompt and model.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from pinky import brain
from pinky.config import Config
from pinky.gateway import Gateway, GatewayError

HERE = Path(__file__).parent
CONFIG = Config(inbox="maya@pinky.example")


def message(sender, stamp, text, number):
    owner = sender == "owner"
    return {"id": f"id{number}", "owner": owner, "text": text.replace("\\n", "\n"),
            "from": "Maya Cole <maya@pinky.example>" if owner else sender,
            "to": [], "at": datetime.fromisoformat(stamp).replace(tzinfo=CONFIG.tz)}


def parse(path):
    for block in re.split(r"^## ", path.read_text("utf8"), flags=re.M)[1:]:
        head, *lines = block.strip().splitlines()
        case = {"id": head.split()[0], "category": head.split(" ", 1)[1], "messages": [], "related": [], "expect": []}
        for line in filter(None, lines):
            target = case["messages"]
            if line.startswith("~"):
                target, line = case["related"], line[1:].strip()
            if line[0] == "=":
                where, strength, status, due = [x.strip() for x in line[1:].split("|")]
                case["expect"].append(dict(where=where.split("/"), strength=strength, status=status, due=due))
            elif line[0] == ">":
                stamp, text = [x.strip() for x in line[1:].split("|", 1)]
                target.append(message("owner", stamp, text, len(target) + 1))
            else:
                sender, stamp, text = [x.strip() for x in line[1:].split("|", 2)]
                target.append(message(sender, stamp, text, len(target) + 1))
        case["thread"] = {"id": case["id"], "subject": "Winter fair", "messages": case["messages"]}
        yield case


def read(gateway, config, case):
    prompt = brain.extraction_prompt(config.owner_name, case["thread"], case["related"])
    cache = HERE / "cache" / (hashlib.sha256((config.model + prompt).encode()).hexdigest()[:24] + ".json")
    if cache.exists():
        raw, model = json.loads(cache.read_text("utf8"))
    else:
        raw, model = brain.ask(gateway, config, prompt, brain.EXTRACT_SCHEMA)
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps([raw, model]), "utf8")
    promises, _ = brain.verify(raw, case["thread"], case["related"], config.tz)
    return promises, model


def score(case, found):
    """Pair each expected promise with one found in the same message, best agreement first."""
    ids = {f"m{n}": m["id"] for n, m in enumerate(case["messages"], 1)}
    left, pairs = list(found), []
    for want in case["expect"]:
        places = [ids[w] for w in want["where"]]
        options = sorted((p for p in left if p["message_id"] in places), key=lambda p: -(
            (p["status"] == want["status"]) + (day(p) == want["due"])))
        if options:
            left.remove(options[0])
        pairs.append((want, options[0] if options else None))
    return pairs, left


def day(p):
    return p["due"].date().isoformat() if p["due"] else "-"


def actionable(strength, status):
    return strength == "firm" and status == "open"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["dev", "heldout", "heldout2"])
    parser.add_argument("--model", default=CONFIG.model)
    parser.add_argument("--at-once", type=int, default=2, help="the free tier allows 5 requests a minute")
    args = parser.parse_args()
    os.environ["PINKY_DIRECT"] = "1"
    env = HERE.parent / ".env"
    for line in env.read_text("utf8").splitlines() if env.exists() else []:
        if "=" in line and not line.startswith("#"):
            os.environ.setdefault(*[x.strip() for x in line.split("=", 1)])
    CONFIG.model = CONFIG.fallback_model = args.model   # never mix models in one score
    gateway, cases = Gateway(), list(parse(HERE / f"{args.split}.txt"))

    def attempt(case):
        try:
            return read(gateway, CONFIG, case)
        except (GatewayError, KeyError, ValueError) as error:
            return error

    with ThreadPoolExecutor(args.at_once) as pool:
        results = list(pool.map(attempt, cases))
    failed = [(c["id"], str(r)[:160]) for c, r in zip(cases, results) if isinstance(r, Exception)]
    if failed:
        print(*failed, sep="\n")
        sys.exit(f"{len(failed)} threads were not read. No score is reported. Run again: finished ones are cached.")

    n, misses = Counter(), []
    for case, (found, _model) in zip(cases, results):
        pairs, extra = score(case, found)
        ok = not extra
        for want, got in pairs:
            n["promises"] += 1
            n["found"] += bool(got)
            wants = actionable(want["strength"], want["status"])
            gets = bool(got) and actionable(got["strength"], got["status"])
            n["act_tp"] += wants and gets
            n["act_fn"] += wants and not gets
            n["act_fp"] += gets and not wants
            if got:
                n["strength"] += got["strength"] == want["strength"]
                n["status"] += got["status"] == want["status"]
                n["due"] += day(got) == want["due"]
            ok = ok and bool(got) and (got["strength"], got["status"], day(got)) == (
                want["strength"], want["status"], want["due"])
        n["invented"] += len(extra)
        n["act_fp"] += sum(actionable(p["strength"], p["status"]) for p in extra)
        n["perfect"] += ok
        if not ok:
            misses.append({"id": case["id"], "category": case["category"], "expected": case["expect"],
                           "got": [[p["quote"], p["strength"], p["status"], day(p)] for p in found]})

    def share(a, b):
        return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "n/a"
    report = {
        "split": args.split, "model": args.model, "threads": len(cases), "run_at": datetime.now().isoformat("T", "minutes"),
        "threads fully right": share(n["perfect"], len(cases)),
        "needs action, recall": share(n["act_tp"], n["act_tp"] + n["act_fn"]),
        "needs action, precision": share(n["act_tp"], n["act_tp"] + n["act_fp"]),
        "promises found": share(n["found"], n["promises"]), "promises invented": n["invented"],
        "firm or vague": share(n["strength"], n["found"]), "open, kept or cancelled": share(n["status"], n["found"]),
        "due date": share(n["due"], n["found"]), "misses": misses}
    (HERE / f"results-{args.split}-{args.model}.json").write_text(json.dumps(report, indent=2), "utf8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
