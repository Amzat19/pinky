"""Put Pinky on a Sprite. Run from the project folder: python deploy/setup.py [step ...]

Steps, in order: sprite cap connectors files service automation lockdown   (default: all)
Add the step "public" to open the look-only page to everyone. Safe to run again. Reads .env on your laptop. No key is ever copied to the Sprite.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API, NAME, LABEL, HOME = "https://api.sprites.dev/v1", "pinky", "pinky", "/home/sprite/pinky-app"
MONTHLY_CAP_CENTS = 300  # under the $5 of usage a month on Fly's Free plan
ENV = dict(line.split("=", 1) for line in (ROOT / ".env").read_text("utf8").splitlines()
           if "=" in line and not line.startswith("#"))


def api(method, path, body=None, raw=None, ok=()):
    request = urllib.request.Request(API + path, method=method, data=raw if raw is not None else
                                     json.dumps(body).encode() if body is not None else None, headers={
        "Authorization": "Bearer " + ENV["SPRITES_TOKEN"].strip(), "Sprites-Api-Version": "2026-12-01",
        "User-Agent": "pinky-setup/1.0",
        "Content-Type": "application/octet-stream" if raw is not None else "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            text = response.read().decode("utf8", "replace")
    except urllib.error.HTTPError as error:
        text = error.read().decode("utf8", "replace")
        if error.code not in ok:
            sys.exit(f"{method} {path} failed with {error.code}: {text[:600]}")
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def run(command, timeout=120):
    return api("POST", f"/sprites/{NAME}/exec", {"argv": ["/bin/sh", "-lc", command], "timeout_ms": timeout * 1000})


def sprite():
    if api("GET", f"/sprites/{NAME}", ok=(404,)) is None:
        api("POST", "/sprites", {"name": NAME, "labels": [LABEL], "config": {"max_cpus": 1, "max_ram_gb": 1}})
    print("sprite ready")


def cap():
    """Fly stops the Sprite for the rest of the month if it ever costs this much."""
    api("PUT", f"/sprites/{NAME}", {"spend_limit": {"amount_cents": MONTHLY_CAP_CENTS}})
    print("spending cap:", api("GET", f"/sprites/{NAME}").get("spend_limit"))


def policy(**extra):
    return {"allow_all": False, "sprite_labels": [LABEL], **extra}


def policies():
    inbox = json.loads((ROOT / "pinky.json").read_text("utf8"))["inbox"]
    box = f"/v0/inboxes/{inbox}"
    return {
        # Reading threads and creating drafts. "/drafts" is an exact path, so "/drafts/<id>/send" is refused.
        "agentmail": policy(allowed_endpoints=[f"{box}/threads", f"{box}/threads/*", f"{box}/drafts"],
                            blocked_endpoints=[f"{box}/messages/*"]),
        "gemini": policy(),
        # Search and download only.
        "box": policy(allowed_endpoints=["/2.0/search", "/2.0/files/*"], blocked_endpoints=["/2.0/files/content"]),
    }


def weak_mail_key():
    """A second lock: the connector gets a key that AgentMail itself will not let send."""
    inbox = json.loads((ROOT / "pinky.json").read_text("utf8"))["inbox"]
    request = urllib.request.Request(
        f"https://api.agentmail.to/v0/inboxes/{inbox}/api-keys", method="POST",
        data=json.dumps({"name": "pinky connector: read and draft only", "permissions": {
            "inbox_read": True, "message_read": True, "draft_create": True}}).encode(),
        headers={"Authorization": "Bearer " + ENV["AGENTMAIL_API_KEY"].strip(), "Content-Type": "application/json",
                 "User-Agent": "pinky-setup/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())["api_key"]


def connectors():
    wanted = policies()
    listing = api("GET", "/oauth/connections")
    existing = {c["provider"]: c["id"] for c in listing.get("connections", listing.get("data", []))}
    for provider, key in (("agentmail", "AGENTMAIL_API_KEY"), ("gemini", "GEMINI_API_KEY")):
        if provider not in existing:
            made = api("POST", "/oauth/connections/api_key", {
                "provider": provider, "access_policy": wanted[provider],
                "api_key": weak_mail_key() if provider == "agentmail" else ENV[key].strip()})
            existing[provider] = made["connection"]["id"]
    for provider, access in wanted.items():
        if provider in existing:
            api("PUT", f"/oauth/connections/{existing[provider]}", {"access_policy": access})
            print("connector ready:", provider)
        else:
            print(f"connector missing: {provider} (add it in the Fly dashboard, then run this step again)")


def files():
    run(f"mkdir -p {HOME}/pinky && chown -R sprite {HOME} 2>/dev/null; true")
    for path in [*sorted((ROOT / "pinky").glob("*.py")), ROOT / "pinky" / "page.html", ROOT / "pinky.json"]:
        target = urllib.parse.quote(f"{HOME}/{path.relative_to(ROOT).as_posix()}")
        api("PUT", f"/sprites/{NAME}/fs/write?path={target}", raw=path.read_bytes())
    print("files copied\n", run(f"cd {HOME} && python3 --version && python3 -c 'import pinky.sweep, pinky.web' && ls"))


def service():
    for name, port, env in (("http", 8080, ""), ("desk", 8081, "PINKY_DESK=1 ")):
        api("PUT", f"/sprites/{NAME}/services/{name}", {
            "endpoint": {"port": port, "protocol": "http"}, "restart": "always",
            "process": {"argv": ["/bin/sh", "-lc", f"cd {HOME} && {env}exec python3 -m pinky.web {port}"]}})
        api("POST", f"/sprites/{NAME}/services/{name}/restart", {}, ok=(404, 409))
    print("services ready:", api("GET", f"/sprites/{NAME}").get("url"))


def automation():
    api("PUT", f"/sprites/{NAME}/automations/check-promises", {
        "when": {"type": "cron", "expression": "0 7-21/2 * * *", "timezone": "Africa/Lagos"},
        "action": {"type": "exec", "argv": ["/bin/sh", "-lc", f"cd {HOME} && python3 -m pinky.sweep --woke-by automation"],
                   "after": "sleep_if_woken", "timeout": 600}})
    print("automation ready: every two hours, 07:00 to 21:00 Lagos time")


def lockdown():
    """No direct internet at all. Connector calls go through the gateway inside the Sprite's host."""
    api("POST", f"/sprites/{NAME}/policy/network", {"rules": [{"domain": "*", "action": "deny"}]})
    time.sleep(3)
    print(run("curl -sS -m 8 https://example.org >/dev/null 2>&1 && echo 'internet: OPEN' || echo 'internet: blocked'; "
              "curl -sS -m 8 -o /dev/null -w 'gateway: %{http_code}' http://sprite.internal/v1/gateway/list"))


def public():
    """Not run by default. Opens the look-only page to everyone; the owner's page stays private."""
    api("PUT", f"/sprites/{NAME}", {"url_settings": {"auth": "public"}})
    print("public:", api("GET", f"/sprites/{NAME}").get("url"))


STEPS = dict(sprite=sprite, cap=cap, connectors=connectors, files=files, service=service, automation=automation, lockdown=lockdown)
if __name__ == "__main__":
    for step in sys.argv[1:] or STEPS:
        {**STEPS, "public": public}[step]()
