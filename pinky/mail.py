"""Reading threads and saving drafts through the AgentMail connector.

There is no send function here. `prove_it_cannot_send` checks that adding one would not help.
"""
import re
from datetime import datetime
from urllib.parse import quote

from .gateway import GatewayError


class CanSend(Exception):
    """The connector policy would let this Sprite send mail, so Pinky will not run."""


class Mail:
    def __init__(self, gateway, config):
        self.gateway, self.config = gateway, config
        self.root = f"/v0/inboxes/{quote(config.inbox, safe='@')}"

    def threads(self, limit=50):
        listing = self.gateway.call("agentmail", "GET", f"{self.root}/threads?limit={limit}")
        for item in listing.get("threads", []):
            full = self.gateway.call("agentmail", "GET", f"{self.root}/threads/{quote(item['thread_id'])}")
            messages = [self._message(m) for m in full.get("messages", []) if "draft" not in m.get("labels", [])]
            if messages:
                yield {"id": item["thread_id"], "subject": full.get("subject") or "(no subject)",
                       "messages": sorted(messages, key=lambda m: m["at"])}

    def _message(self, m):
        sender = m.get("from", "")
        at = datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).astimezone(self.config.tz)
        return {"id": m["message_id"], "from": sender, "to": m.get("to", []), "at": at,
                "owner": self.config.is_owner(sender),
                "text": re.split(r"\n-- ?\n", m.get("extracted_text") or m.get("text") or "")[0].strip()}

    def save_draft(self, reply_to_message, to, subject, text, attachments=()):
        body = {"to": list(to), "subject": subject, "text": text, "in_reply_to": reply_to_message,
                "labels": ["pinky"]}
        if attachments:
            body["attachments"] = list(attachments)
        return self.gateway.call("agentmail", "POST", f"{self.root}/drafts", body)["draft_id"]

    def prove_it_cannot_send(self):
        """Try every AgentMail route that sends. Each must be refused by the gateway itself.

        The requests are empty and name things that do not exist, so even with no policy nothing
        could go out. A refusal from AgentMail (a 400 or 404) means the request got through.
        """
        routes = ["/messages/send", "/messages/none/reply", "/messages/none/reply-all",
                  "/messages/none/forward", "/drafts/none/send"]
        proof = []
        for route in routes:
            try:
                self.gateway.call("agentmail", "POST", self.root + route, {}, attempts=1)
                raise CanSend(route)
            except GatewayError as error:
                blocked = error.status == 403 and "endpoint" in error.body.lower()
                proof.append({"route": "POST " + route, "status": error.status,
                              "answer": error.body[:160], "blocked": blocked})
                if not blocked:
                    raise CanSend(f"{route} was not stopped by the gateway: {error}") from None
        return proof
