"""Finding the thing you promised to send, through the Box connector (read-only policy)."""
import base64
import re
from urllib.parse import quote

MAX_BYTES = 4_000_000  # AgentMail limits a draft request to 6 MB, and base64 adds a third
STOP = {"the", "a", "an", "my", "our", "your", "of", "for", "to", "and", "file", "copy", "pdf", "docx",
        "xlsx", "pptx", "txt", "md", "final", "updated", "latest", "version"}


def words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1}


def best_match(query, entries):
    """The one file that clearly fits, or None. A wrong attachment is worse than no attachment."""
    wanted = words(query)
    if not wanted:
        return None
    scored = sorted(((len(wanted & words(e["name"])) / len(wanted), e) for e in entries),
                    key=lambda pair: -pair[0])
    if not scored or scored[0][0] < 0.6:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


class Box:
    def __init__(self, gateway):
        self.gateway = gateway

    def find(self, query):
        found = self.gateway.call(
            "box", "GET", f"/2.0/search?type=file&limit=20&fields=id,name,size&query={quote(query)}")
        return best_match(query, [e for e in found.get("entries", []) if e.get("size", 0) <= MAX_BYTES])

    def attachment(self, entry):
        content = self.gateway.call("box", "GET", f"/2.0/files/{entry['id']}/content", raw=True)
        return {"filename": entry["name"], "content": base64.b64encode(content).decode()}
