"""Write drafts for tuning threads and print them for a person to read: python -m evals.drafts"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from evals.run import CONFIG, HERE, parse, read
from pinky import brain
from pinky.gateway import Gateway


def main():
    os.environ["PINKY_DIRECT"] = "1"
    for line in (HERE.parent / ".env").read_text("utf8").splitlines():
        if "=" in line and not line.startswith("#"):
            os.environ.setdefault(*[x.strip() for x in line.split("=", 1)])
    gateway, jobs = Gateway(), []
    for case in parse(HERE / "dev.txt"):
        for p in read(gateway, CONFIG, case)[0]:
            if p["status"] == "open" and p["strength"] == "firm":
                due = p["due"] or p["made"] + timedelta(days=3)
                jobs.append((case, p, due - timedelta(hours=3), None))
                jobs.append((case, p, due + timedelta(hours=20), "the file.pdf" if p["file"] else None))
    with ThreadPoolExecutor(3) as pool:
        bodies = list(pool.map(lambda j: brain.write_draft(gateway, CONFIG, j[1], j[0]["thread"], j[2], j[3]), jobs))
    for (case, p, now, attached), body in zip(jobs, bodies):
        print(f"--- {case['id']} | {p['quote']} | {'late' if p['due'] and now > p['due'] else 'on time'} | file: {attached}\n{body}\n")


if __name__ == "__main__":
    main()
