"""One waking moment: check the lock, read what changed, draft what is about to break, go back to sleep.

    python3 -m pinky.sweep [--woke-by automation]
"""
import argparse
import hashlib
import sys
from email.utils import parseaddr

from . import brain, config as settings
from .files import Box
from .gateway import Gateway, GatewayError, NotConnected
from .ledger import Ledger
from .mail import CanSend, Mail


def related_messages(thread, threads):
    """Later messages from other threads with the same people. Promises are often kept in a new email."""
    people = {a.lower() for m in thread["messages"] for a in [m["from"], *m["to"]]}
    owners = {m["from"].lower() for m in thread["messages"] if m["owner"]}
    start = thread["messages"][0]["at"]
    found = [m for other in threads if other["id"] != thread["id"] for m in other["messages"]
             if m["at"] > start and (people - owners) & {a.lower() for a in [m["from"], *m["to"]]}]
    return sorted(found, key=lambda m: m["at"])[-12:]


def answered(thread, promise):
    """The message a promise was replying to, for the page to show beside it."""
    earlier = [m for m in thread["messages"] if not m["owner"] and m["at"] <= promise["made"]]
    return {"from": earlier[-1]["from"], "text": " ".join(earlier[-1]["text"].split())[:260]} if earlier else None


def subject_for(thread):
    subject = thread["subject"]
    return subject if subject.lower().startswith("re:") else "Re: " + subject


def sweep(config, gateway, mail, box, ledger, now, woke_by="hand", log=print):
    counts = dict(threads=0, read=0, drafted=0, dropped=0)
    ledger.set_fact("proof", {"at": now.isoformat(), "routes": mail.prove_it_cannot_send()})
    threads = {t["id"]: t for t in mail.threads()}
    counts["threads"] = len(threads)
    notes = []
    senders = {m["from"] for t in threads.values() for m in t["messages"]}
    ledger.set_fact("people", dict(reversed(parseaddr(s)) for s in senders if parseaddr(s)[0]))

    for thread in threads.values():
        if not any(m["owner"] for m in thread["messages"]):
            continue  # you never wrote in it, so you promised nothing in it
        related = related_messages(thread, threads.values())
        prompt = brain.extraction_prompt(config.owner_name, thread, related)
        fingerprint = hashlib.sha256(prompt.encode()).hexdigest()
        if ledger.unchanged(thread["id"], fingerprint):
            continue
        try:
            raw, _model = brain.ask(gateway, config, prompt, brain.EXTRACT_SCHEMA)
        except (GatewayError, KeyError, ValueError) as error:
            notes.append(f"could not read '{thread['subject']}'")
            log(f"  ! {thread['subject']}: {error}")
            continue
        promises, dropped = brain.verify(raw, thread, related, config.tz)
        ledger.remember(thread, fingerprint, promises, now)
        counts["read"] += 1
        counts["dropped"] += len(dropped)
        log(f"  read '{thread['subject']}': {len(promises)} of yours, {len(dropped)} set aside")

    for p in ledger.promises():
        if p["draft_id"] or p["thread_id"] not in threads or brain.urgency(p, now, config) not in ("slipping", "late"):
            continue
        thread = threads[p["thread_id"]]
        others = [a for a in p["to"] if not config.is_owner(a)]
        if not others:
            continue
        attachment = None
        if p["file"]:
            try:
                entry = box.find(p["file"])
                attachment = box.attachment(entry) if entry else None
            except (GatewayError, NotConnected) as error:
                log(f"  ! Box: {error}")
        try:
            name = attachment and attachment["filename"]
            body = brain.write_draft(gateway, config, p, thread, now, name)
            if body:
                draft_id = mail.save_draft(thread["messages"][-1]["id"], others, subject_for(thread), body,
                                           [attachment] if attachment else ())
                ledger.drafted(p["id"], draft_id, body, name, now)
                counts["drafted"] += 1
                log(f"  drafted: {p['what']}" + (f" (with {name})" if name else ""))
        except (GatewayError, KeyError, ValueError) as error:
            notes.append(f"could not draft '{p['what']}'")
            log(f"  ! draft: {error}")

    ledger.set_fact("answering", {p["id"]: answered(threads[p["thread_id"]], p)
                                  for p in ledger.promises() if p["thread_id"] in threads})
    ledger.log_run(now, woke_by, counts, "; ".join(notes))
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--woke-by", default="hand")
    args = parser.parse_args()
    config = settings.load()
    gateway = Gateway()
    try:
        print(sweep(config, gateway, Mail(gateway, config), Box(gateway), Ledger(config.db), config.now(), args.woke_by))
    except CanSend as error:
        sys.exit(f"Refusing to run: {error}\nFix the connector policy with deploy/setup.py, then try again.")


if __name__ == "__main__":
    main()
