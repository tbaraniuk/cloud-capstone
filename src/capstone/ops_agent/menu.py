"""Menu of the Telegram bot (add-ops-agent, section 6). A button only reads.

Shards, Metrics and Scaling actions run the tools of the agent. Tables calls `POST /list-tables`
on the gateway with a JWT of the own Cognito client of the bot (`client_credentials`).
`post` and `now` are passed in, so a test uses fakes.
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

BUTTONS = [
    ("Shards", "m:shards"),
    ("Metrics", "m:metrics"),
    ("Scaling actions", "m:actions"),
    ("Tables", "m:tables"),
]
METRICS_MINUTES = 15
EARLY = 60  # seconds: a token that expires sooner is replaced


def http_post(url, body, headers):
    """`(status, parsed JSON)`. An HTTP error is a status, an unreachable host raises OSError."""
    request = urllib.request.Request(url, body, headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return reply.status, json.load(reply)
    except urllib.error.HTTPError as e:
        return e.code, {}


class Gateway:
    """`list_tables` with a token that is kept until it expires."""

    def __init__(self, token_url, client_id, secret, scope, url, post=http_post, now=time.time):
        self.token_url, self.url, self.post, self.now = token_url, url, post, now
        self.client_id, self.secret, self.scope = client_id, secret, scope
        self.token, self.expires = None, 0

    def _token(self):
        if self.token and self.now() < self.expires - EARLY:
            return self.token
        basic = base64.b64encode(f"{self.client_id}:{self.secret}".encode()).decode()
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": self.scope})
        status, reply = self.post(
            self.token_url,
            body.encode(),
            {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        if status != 200:
            raise OSError(f"token endpoint answered {status}")
        self.token, self.expires = reply["access_token"], self.now() + reply["expires_in"]
        return self.token

    def list_tables(self):
        status, reply = self.post(
            f"{self.url}/list-tables",
            b"{}",
            {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"},
        )
        if status != 200:
            raise OSError(f"gateway answered {status}")
        return reply["tables"]


def _dump(value):
    return json.dumps(value, indent=1)


def text(kind, shard_state, metrics, gateway):
    """The text for the `m:<kind>` button. `shard_state` and `metrics` are the tools of the agent."""
    if kind == "shards":
        state = shard_state()
        return _dump({"shards": state["shards"], "last_add": state["last_add"]})
    if kind == "actions":
        return _dump(shard_state()["scaling_actions"])
    if kind == "metrics":
        return _dump({m: metrics(metric=m, minutes=METRICS_MINUTES) for m in ("p99", "cpu")})
    if kind == "tables":
        try:
            return _dump(gateway().list_tables())
        except OSError:  # Cognito or the gateway is not reachable, or refuses
            return "The tables are not available."
    return "Unknown button."
