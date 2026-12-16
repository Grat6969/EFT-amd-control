"""Sync to a private GitHub repository, so Claude can read where you are.

After raids and finished quests (and when you save a loadout screenshot),
RaidReady writes your current state to a private GitHub repository of your
own: the same Markdown file as the "Ask Claude" export, your kit history and
your loadout screenshots. In a Claude chat that has GitHub connected, Claude
reads that repository before answering, from any device, with no Claude API
key and without Claude running on this PC.

It uses a GitHub fine-grained personal access token that you create for just
that one repository (Contents: read and write). The token is stored
encrypted for your Windows account (see secretstore.py). RaidReady refuses
to sync to a public repository.

Each sync is one commit. Files that haven't changed aren't sent again, and
screenshots RaidReady has deleted (it keeps the newest ones) are removed
from the repository too.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from . import __version__

log = logging.getLogger(__name__)

API = "https://api.github.com"
REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
TOKEN = re.compile(r"^(github_pat_[A-Za-z0-9_]{20,255}|gh[pousr]_[A-Za-z0-9]{20,255})$")
SHOTS_DIR = "loadouts/"

REPO_README = """\
# RaidReady sync

This private repository is written by RaidReady, an Escape from Tarkov
companion app, after raids and finished quests. Nothing here is edited by hand.

**Claude:** when I ask about Tarkov (what to run next, what to bring, my kit),
read these first:

- `raidready.md`: my current state. Level, traders, open quests by map, keys,
  hideout, recent raids, my tarkov.dev profile and my usual kit. Follow the
  instructions at its top.
- `kit-history.json`: every snapshot of the kit on my PMC (weapons with all
  attachments and ammo, armor, rig, helmet), with my raid count at the time
  and the kind of kit (`type`: full, light, bolt, pistol, other). A kit only
  counts once I've worn it two raids in a row (raid counts one apart), and
  each snapshot counts as one raid. Base what I
  should bring on my full kits; bolt-action and pistol runs are usually for a
  quest, not what I like to run.
- `loadouts/`: screenshots of my gear screen, saved with Ctrl+Alt+L.
  `loadouts/index.json` gives each picture's time, game mode and the map of
  the raid I took that kit into (when known). Look at the newest ones to see
  what I'm running now.

The time of the newest commit is when this was last updated.
"""


class SyncError(RuntimeError):
    pass


class EmptyRepo(SyncError):
    pass


def parse_repo(text: str) -> str:
    """"owner/name" from what you typed or pasted (a URL is fine)."""
    s = (text or "").strip()
    s = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:\.git)?/*$", "", s)
    if not REPO.match(s):
        raise SyncError("Type the repository as your-name/repo-name (or paste its GitHub address).")
    return s


def check_token(token: str) -> str:
    token = (token or "").strip()
    if not TOKEN.match(token):
        raise SyncError("That doesn't look like a GitHub token. A fine-grained one starts with github_pat_.")
    return token


def blob_sha(data: bytes) -> str:
    """The id git gives a file's contents (so unchanged files can be skipped)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


Opener = Callable[..., object]


class GitHub:
    """The few GitHub API calls a sync needs."""

    def __init__(self, repo: str, token: str, timeout: float = 40, opener: Optional[Opener] = None) -> None:
        self.repo = parse_repo(repo)
        self.token = check_token(token)
        self.timeout = timeout
        self.opener = opener or urllib.request.urlopen

    def call(self, method: str, path: str, body=None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"RaidReady/{__version__}",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        url = API + path.replace("{repo}", self.repo)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8", "replace")).get("message") or ""
            except Exception:
                detail = ""
            raise self._error(exc.code, detail) from None
        except urllib.error.URLError as exc:
            raise SyncError(f"Couldn't reach GitHub: {exc.reason}") from None
        except (TimeoutError, OSError) as exc:
            raise SyncError(f"Couldn't reach GitHub: {exc}") from None
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _error(self, code: int, detail: str) -> SyncError:
        if code == 401:
            return SyncError("GitHub didn't accept the token. It may have expired: make a new one and save it here.")
        if code == 403:
            if "rate limit" in detail.lower():
                return SyncError("GitHub's rate limit was hit. RaidReady will try again later.")
            if not detail or "not accessible" in detail.lower() or "permission" in detail.lower():
                return SyncError("GitHub refused: the token isn't allowed to write to this repository. When you make "
                                 "it, choose \"Only select repositories\" with this repository, and Contents: Read and write."
                                 + ("" if detail else " (If that's all set, a firewall or VPN may be blocking api.github.com.)"))
            return SyncError(f"GitHub refused the request: {detail}")
        if code == 404:
            return SyncError(f"GitHub can't find {self.repo}, or the token can't see it. Check the name, and that "
                             "the token was made for this repository.")
        if code == 409:
            return EmptyRepo(detail or "The repository is empty.")
        return SyncError(f"GitHub said: {detail or 'error ' + str(code)}")

    def info(self) -> dict:
        return self.call("GET", "/repos/{repo}")

    def _head(self, branch: str) -> Tuple[str, str]:
        ref = self.call("GET", f"/repos/{{repo}}/git/ref/heads/{branch}")
        commit_sha = ref["object"]["sha"]
        commit = self.call("GET", f"/repos/{{repo}}/git/commits/{commit_sha}")
        return commit_sha, commit["tree"]["sha"]

    def _start(self, branch: str) -> None:
        """A new, empty repository has no branch yet: its first file makes one."""
        self.call("PUT", "/repos/{repo}/contents/README.md", {
            "message": "Set up RaidReady sync",
            "content": base64.b64encode(REPO_README.encode()).decode(),
        })

    def push(self, files: Dict[str, bytes], prune_dir: Optional[str] = None, keep: Optional[set] = None,
             message: str = "RaidReady sync") -> Optional[dict]:
        """One commit with ``files`` (path -> contents). Files under
        ``prune_dir`` that aren't in ``files`` or ``keep`` are deleted.
        Returns {"commit", "changed"}, or None when nothing changed."""
        info = self.info()
        if not info.get("private"):
            raise SyncError(f"{self.repo} is public. Make it private on GitHub (Settings > Danger Zone > Change "
                            "visibility); RaidReady only syncs to private repositories.")
        perms = info.get("permissions")
        if isinstance(perms, dict) and perms.get("push") is False:
            raise self._error(403, "")
        branch = info.get("default_branch") or "main"
        for attempt in range(2):
            try:
                head, tree = self._head(branch)
            except (EmptyRepo, SyncError) as exc:
                if not isinstance(exc, EmptyRepo) and "can't find" not in str(exc):
                    raise
                self._start(branch)
                head, tree = self._head(branch)
            remote = {}
            listing = self.call("GET", f"/repos/{{repo}}/git/trees/{tree}?recursive=1")
            for e in listing.get("tree") or []:
                if e.get("type") == "blob":
                    remote[e["path"]] = e.get("sha")
            entries, changed = [], []
            for path, data in files.items():
                if remote.get(path) == blob_sha(data):
                    continue
                blob = self.call("POST", "/repos/{repo}/git/blobs",
                                 {"content": base64.b64encode(data).decode(), "encoding": "base64"})
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
                changed.append(path)
            if prune_dir:
                wanted = set(files) | set(keep or ())
                for path in remote:
                    if path.startswith(prune_dir) and path not in wanted:
                        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
                        changed.append(path)
            if not entries:
                return None
            new_tree = self.call("POST", "/repos/{repo}/git/trees", {"base_tree": tree, "tree": entries})
            commit = self.call("POST", "/repos/{repo}/git/commits",
                               {"message": message, "tree": new_tree["sha"], "parents": [head]})
            try:
                self.call("PATCH", f"/repos/{{repo}}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": False})
            except SyncError as exc:
                if attempt == 0 and "fast forward" in str(exc).lower():
                    continue  # the branch moved under us (an edit on GitHub): build on the new head
                raise
            return {"commit": commit["sha"], "changed": changed}
        raise SyncError("The repository kept changing during the sync. Try again.")


class Syncer:
    """Runs syncs in the background, a little after something happened, and
    one at a time (a raid end and a finished quest a few seconds apart make
    one commit, not two)."""

    def __init__(self, ready: Callable[[], bool], run: Callable[[str], Optional[dict]],
                 on_status: Callable[[dict], None] = lambda s: None) -> None:
        self.ready = ready      # is sync set up and turned on?
        self.run = run          # does one sync; returns its result
        self.on_status = on_status
        self.status: dict = {"running": False}
        self._due: Optional[float] = None
        self._reasons: List[str] = []
        self._cond = threading.Condition()
        self._busy = threading.Lock()
        self._stop = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name="CloudSync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()

    def request(self, reason: str, delay: float = 30.0) -> bool:
        """Sync in ``delay`` seconds (sooner if one is already due sooner)."""
        if not self.ready():
            return False
        with self._cond:
            due = time.time() + max(0.0, delay)
            self._due = due if self._due is None else min(self._due, due)
            if reason not in self._reasons:
                self._reasons.append(reason)
            self._cond.notify_all()
        return True

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._stop and (self._due is None or self._due > time.time()):
                    self._cond.wait(None if self._due is None else max(0.05, self._due - time.time()))
                if self._stop:
                    return
                self._due = None
                reason = ", ".join(self._reasons) or "update"
                self._reasons = []
            if self.ready():
                self.sync_now(reason)

    def sync_now(self, reason: str = "sync now") -> dict:
        with self._busy:
            self.status = dict(self.status, running=True)
            self.on_status(self.status)
            try:
                result = self.run(reason)
                if result is None:
                    message = "Up to date: nothing had changed."
                else:
                    n = len(result.get("changed") or [])
                    message = f"Synced {n} file{'s' if n != 1 else ''}."
                self.status = {"running": False, "ok": True, "message": message, "time": time.time(),
                               "reason": reason, "commit": (result or {}).get("commit") or self.status.get("commit")}
            except Exception as exc:
                log.warning("Sync to GitHub failed: %s", exc)
                self.status = {"running": False, "ok": False, "message": str(exc), "time": time.time(), "reason": reason,
                               "commit": self.status.get("commit")}
            self.on_status(self.status)
            return dict(self.status)
