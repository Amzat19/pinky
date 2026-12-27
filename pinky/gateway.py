"""All of Pinky's traffic leaves through Fly's connector gateway, so there are no keys in this file.

On a Sprite, `http://sprite.internal/v1/gateway/list` says which connectors this Sprite may use and
the gateway adds the credential on the way out. PINKY_DIRECT=1 talks to the providers directly with
keys from the environment; it exists only for running the evals on a laptop.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

LIST_URL = "http://sprite.internal/v1/gateway/list"
DIRECT = {
    "agentmail": ("https://api.agentmail.to", "AGENTMAIL_API_KEY", "Authorization", "Bearer "),
    "gemini": ("https://generativelanguage.googleapis.com", "GEMINI_API_KEY", "x-goog-api-key", ""),
}
RETRY = {429, 500, 502, 503, 504}


class GatewayError(Exception):
    def __init__(self, status, body, url=""):
        super().__init__(f"HTTP {status} from {url}: {body[:300]}")
        self.status, self.body = status, body


class NotConnected(Exception):
    pass


def http(method, url, body=None, headers=None, timeout=60, attempts=3, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "*/*", "User-Agent": "pinky/1.0", **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content = response.read()
                return content if raw else json.loads(content or b"{}")
        except urllib.error.HTTPError as error:
            text = error.read().decode("utf8", "replace")
            # A daily quota will not come back in a minute, so do not wait for it.
            if error.code not in RETRY or attempt == attempts - 1 or "PerDay" in text:
                raise GatewayError(error.code, text, url.split("?")[0]) from None
            asked = re.search(r'"retryDelay":\s*"(\d+)', text)
            if asked:
                time.sleep(min(int(asked.group(1)) + 1, 65))
                continue
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == attempts - 1:
                raise GatewayError(0, str(error), url.split("?")[0]) from None
        time.sleep(2 * 2 ** attempt)


class Gateway:
    def __init__(self):
        self.direct = os.environ.get("PINKY_DIRECT") == "1"
        self._bases = None

    def connections(self):
        if self._bases is None:
            self._bases = {}
            for connection in http("GET", LIST_URL).get("connections", []):
                base = connection.get("gateway_base_url")
                name = str(connection.get("provider") or connection.get("name") or "").lower()
                if base:
                    self._bases[name] = base.rstrip("/")
        return self._bases

    def base(self, provider):
        if self.direct:
            if provider not in DIRECT:
                raise NotConnected(provider)
            root, env, header, prefix = DIRECT[provider]
            return root, {header: prefix + os.environ[env]}
        for name, url in self.connections().items():
            if provider in name:
                return url, {}
        raise NotConnected(provider)

    def call(self, provider, method, path, body=None, **options):
        root, headers = self.base(provider)
        return http(method, root + path, body, headers, **options)
