"""Saved files for the boxing app, kept in boxing/state on GitHub."""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.abspath(os.environ.get("BOXING_STATE") or os.path.join(HERE, "state"))
REPO, KEY, ONLINE, PREFIX = "", "", False, "boxing/state/"
_shas, _lock, _checked = {}, threading.RLock(), 0.0


class Trouble(Exception):
    """A problem worth showing in plain words."""


def connect(repo, key, folder):
    """Use GitHub for saved files. Called on every page load, so changed Secrets work without a restart."""
    global REPO, KEY, ONLINE, STATE, _checked
    if (repo, key) != (REPO, KEY):
        _shas.clear()
        _checked = 0.0
    REPO, KEY, ONLINE, STATE = repo, key, True, folder


def call(method, where, body=None, raw=False):
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{where}", method=method,
                                     data=json.dumps(body).encode() if body else None, headers={
        "Authorization": f"Bearer {KEY}", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "boxing-personal",
        "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            data = reply.read()
    except urllib.error.HTTPError as e:
        if e.code in (409, 422) and method == "PUT":
            raise Trouble("The daily update saved something at the same moment, so your change wasn't kept. Please try again.") from None
        raise Trouble({401: "GitHub didn't accept the token. It may have expired.", 403: "The GitHub token isn't allowed to do that.",
                       404: "GitHub couldn't find the repository. Check its name and the token's access."}.get(
                           e.code, f"GitHub returned error {e.code}.")) from None
    except OSError:
        raise Trouble("Couldn't reach GitHub.") from None
    return data if raw else json.loads(data)


def pull(force=False):
    """Copy the latest saved files from GitHub, at most once a minute."""
    global _checked
    if not ONLINE:
        return
    with _lock:
        if not force and time.time() - _checked < 60:
            return
        for x in call("GET", "git/trees/HEAD?recursive=1")["tree"]:
            if x["type"] != "blob" or not x["path"].startswith(PREFIX) or _shas.get(x["path"]) == x["sha"]:
                continue
            os.makedirs(STATE, exist_ok=True)
            with open(os.path.join(STATE, x["path"][len(PREFIX):]), "wb") as f:
                f.write(call("GET", f"git/blobs/{x['sha']}", raw=True))
            _shas[x["path"]] = x["sha"]
        if not any(p.endswith("fights.csv") for p in _shas):
            raise Trouble(f"Connected to {REPO}, but there are no saved fights in it. GITHUB_REPO in Secrets should be the private repository that holds your picks.")
        _checked = time.time()


def write_text(name, text):
    """Save a file, then send it to GitHub. Refuses if someone else changed it first."""
    os.makedirs(STATE, exist_ok=True)
    target = os.path.join(STATE, name)
    with open(target + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(target + ".tmp", target)
    if not ONLINE:
        return
    with _lock:
        body = {"message": f"Boxing app: update {name}", "content": base64.b64encode(text.encode()).decode()}
        if PREFIX + name in _shas:
            body["sha"] = _shas[PREFIX + name]
        try:
            _shas[PREFIX + name] = call("PUT", "contents/" + PREFIX + name, body)["content"]["sha"]
        except Trouble:
            _shas.pop(PREFIX + name, None)
            try:
                pull(force=True)
            except Trouble:
                pass
            raise


def read(name, cols, numbers):
    target = os.path.join(STATE, name)
    if not os.path.exists(target):
        d = pd.DataFrame(columns=cols)
    else:
        d = pd.read_csv(target, dtype={c: object for c in cols if c not in numbers})
    return d.reindex(columns=cols).astype({c: float if c in numbers else object for c in cols})


def write(name, d):
    write_text(name, d.to_csv(index=False))


def add(d, row, numbers):
    new = pd.DataFrame([row], columns=d.columns).astype({c: float if c in numbers else object for c in d.columns})
    return new if d.empty else pd.concat([d, new], ignore_index=True)
