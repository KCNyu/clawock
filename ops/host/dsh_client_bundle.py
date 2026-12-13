#!/usr/bin/env python3
"""Check whether the running dsh desk serves the checkout's client bundle.

`refresh_live.sh` used to answer this by reading the `/plugins/events` module
graph, then by comparing the one combo URL that graph published. Each probe
lived until dsh moved the thing it read:

* 0.1.2 retired the per-plugin URL (`/plugins/clawock-dsh/client.js` answered
  404), leaving only a combo URL carrying the graph revision;
* 0.3.0-rc.1 retired the unauthenticated SSE graph itself. The graph now
  travels on the `pluginEvents/follow` Remote, and the only place a revisioned
  bundle URL is still published is the shell's inlined `__DSH_BOOT__` — which
  needs a browser session cookie, because the listener answers 401 without one.

So this module owns the whole probe instead of leaving a curl pipeline to guess
at dsh's current shape: it exchanges the running process's pairing token for a
session cookie, reads the boot graph out of the shell, fetches the
`clawock-dsh` row's combo URL, and compares the bytes with the checkout's
`lib/client.js` (the response is that file plus a statement separator and a
sourceMappingURL comment). `refresh_live.sh` calls it and nothing else; the
login URL, the cookie handling and the comparison stay in one place.

Exit codes distinguish the two failures an operator acts on differently:
0 serves the checkout's bytes, 1 serves something else, 2 could not check
(dsh down, no pairing token, plugin absent from the graph).
"""
from __future__ import annotations

import argparse
import json
import os
from http.cookiejar import CookieJar
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

# The host tool that reads the running process's pairing URL out of the
# journal. dsh mints a fresh token per start and stores it nowhere else, so
# this is the only way a non-browser caller gets a session.
LOGIN_URL = os.environ.get("DSH_LOGIN_URL", "/root/tools/dsh/login-url")
BASE_URL = os.environ.get("DSH_WEB_URL", "http://127.0.0.1:3081")
ENTRY = "clawock-dsh"
# The shell assigns the graph as `globalThis["__DSH_BOOT__"] = {...}`; parse the
# JSON value itself rather than hunting for a closing brace.
BOOT = re.compile(r'globalThis\["__DSH_BOOT__"\]\s*=\s*')
# The listener answers this until the request carries a session cookie.
NEEDS_SESSION = (401, 403)
TIMEOUT = 30
SERVES = "dsh serves the checkout's client bundle"


class CannotVerify(Exception):
    """The desk's current bundle cannot be read, so nothing is claimed."""


class NotServing(Exception):
    """The desk answered, and not with the checkout's bytes."""


def fetch(opener, url):
    """Return (status, body) for any HTTP answer instead of raising on 4xx/5xx."""
    try:
        with opener.open(Request(url), timeout=TIMEOUT) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()
    except URLError as error:
        raise CannotVerify(f"{url} is unreachable ({error.reason})") from error


def session(opener, base, login_url):
    """Return the authenticated shell, minting a session if the listener wants one."""
    status, body = fetch(opener, base + "/")
    if status in NEEDS_SESSION:
        status, body = exchange(opener, login_url)
    if status != 200:
        raise CannotVerify(f"the shell answered HTTP {status}")
    return body


def exchange(opener, login_url):
    """Spend the running process's pairing token on a session cookie."""
    if not Path(login_url).is_file():
        raise CannotVerify(
            f"no pairing-URL helper at {login_url}; the listener needs a session cookie"
        )
    try:
        done = subprocess.run(
            [login_url, "--show", "--local"], capture_output=True, text=True, timeout=15
        )
    except OSError as error:
        raise CannotVerify(f"could not run {login_url}: {error}") from error
    if done.returncode != 0:
        reason = (done.stderr or done.stdout).strip() or f"exit {done.returncode}"
        raise CannotVerify(f"{login_url} printed no pairing URL: {reason}")
    url = done.stdout.strip()
    if not url:
        raise CannotVerify(f"{login_url} printed an empty pairing URL")
    status, body = fetch(opener, url)
    if status != 200:
        raise CannotVerify(f"the pairing URL answered HTTP {status}")
    return status, body


def graph(shell):
    """Decode the boot graph the shell inlines for the browser."""
    text = shell.decode()
    match = BOOT.search(text)
    if match is None:
        raise CannotVerify("the shell did not inline its client graph (__DSH_BOOT__)")
    try:
        return json.JSONDecoder().raw_decode(text, match.end())[0]
    except ValueError as error:
        raise CannotVerify(f"the inlined client graph is not JSON: {error}") from error


def entry(graph_dict):
    """Return the clawock-dsh boot row, or say why the plugin is not loadable."""
    for row in graph_dict.get("entries") or ():
        if row.get("id") == ENTRY:
            return row
    raise CannotVerify(f"the boot graph has no {ENTRY} row (is the plugin enabled?)")


def measured(base, bundle, login_url):
    """Fetch the served bundle and compare it with the checkout's bytes."""
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
    shell = session(opener, base, login_url)
    row = entry(graph(shell))
    url = row.get("url")
    if not url:
        raise CannotVerify(f"the {ENTRY} row carries no bundle URL")
    status, body = fetch(opener, urljoin(base + "/", url))
    if status != 200:
        raise NotServing(f"the {ENTRY} row's URL (rev {row.get('rev')}) answered HTTP {status}")
    trailer = body[len(bundle):]
    if body[:len(bundle)] != bundle:
        raise NotServing(
            f"the {ENTRY} row's URL (rev {row.get('rev')}) served {len(body)} bytes that differ"
        )
    if trailer and not trailer.startswith(b";"):
        raise NotServing(
            f"the {ENTRY} row's URL (rev {row.get('rev')}) served the checkout's bytes "
            "followed by a trailer this check does not recognise"
        )
    return len(body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", type=Path, required=True,
                        help="the checkout's examples/dsh/packages/clawock-dsh/lib/client.js")
    parser.add_argument("--base-url", default=BASE_URL,
                        help=f"the desk's loopback root (default {BASE_URL}; env DSH_WEB_URL)")
    parser.add_argument("--login-url", default=LOGIN_URL,
                        help=f"pairing-URL helper (default {LOGIN_URL}; env DSH_LOGIN_URL)")
    parser.add_argument("--attempts", type=int, default=3,
                        help="probe attempts while a restarted desk composes its graph (default 3)")
    parser.add_argument("--retry-delay", type=float, default=3.0,
                        help="seconds between attempts (default 3)")
    args = parser.parse_args()
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")

    bundle = args.bundle.read_bytes()
    base = args.base_url.rstrip("/")
    failure: Exception | None = None
    for attempt in range(1, args.attempts + 1):
        try:
            size = measured(base, bundle, args.login_url)
        except (CannotVerify, NotServing) as error:
            failure = error
            if attempt < args.attempts:
                time.sleep(args.retry_delay)
            continue
        print(f"{SERVES} ({size} B, rev read from the boot graph)")
        return 0

    if isinstance(failure, NotServing):
        print(f"dsh is NOT serving {args.bundle} — {failure}; "
              "investigate before trusting the desk", file=sys.stderr)
        return 1
    print(f"cannot verify what dsh serves: {failure}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
