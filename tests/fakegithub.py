"""A tiny in-memory stand-in for the parts of GitHub's API cloudsync uses."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import urllib.error


class FakeGitHub:
    def __init__(self, repo="garrett/raidready-sync", private=True, empty=True, push=True, token_ok=True):
        self.repo = repo
        self.private = private
        self.push = push
        self.token_ok = token_ok
        self.blobs = {}       # sha -> bytes
        self.trees = {}       # sha -> {path: blob sha}
        self.commits = {}     # sha -> {"tree", "parents", "message"}
        self.head = None      # commit sha of main, None when empty
        self.calls = []
        self.move_head_once = False  # simulate someone pushing between our read and our ref update
        if not empty:
            self._commit({"README.md": self._blob(b"hello")}, "initial")

    # -- helpers ---------------------------------------------------------------------
    def _sha(self, data: bytes) -> str:
        return hashlib.sha1(data).hexdigest()

    def _blob(self, data: bytes) -> str:
        sha = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        self.blobs[sha] = data
        return sha

    def _tree(self, files: dict) -> str:
        sha = self._sha(json.dumps(sorted(files.items())).encode())
        self.trees[sha] = dict(files)
        return sha

    def _commit(self, files: dict, message: str) -> str:
        tree = self._tree(files)
        sha = self._sha(f"{tree}{self.head}{message}{len(self.commits)}".encode())
        self.commits[sha] = {"tree": tree, "parents": [self.head] if self.head else [], "message": message}
        self.head = sha
        return sha

    def files(self) -> dict:
        if not self.head:
            return {}
        tree = self.trees[self.commits[self.head]["tree"]]
        return {p: self.blobs[s] for p, s in tree.items()}

    def commit_count(self) -> int:
        return len(self.commits)

    # -- urlopen ---------------------------------------------------------------------
    def __call__(self, req, timeout=None):
        method, url = req.get_method(), req.full_url
        body = json.loads(req.data.decode()) if req.data else None
        path = url.replace("https://api.github.com", "")
        self.calls.append((method, path))
        try:
            result = self.handle(method, path, body, req.headers)
        except _Status as st:
            raise urllib.error.HTTPError(url, st.code, "error", {}, io.BytesIO(json.dumps({"message": st.message}).encode()))
        return _Resp(json.dumps(result).encode())

    def handle(self, method, path, body, headers):
        if not self.token_ok:
            raise _Status(401, "Bad credentials")
        base = f"/repos/{self.repo}"
        if not path.startswith(base):
            raise _Status(404, "Not Found")
        rest = path[len(base):]
        if method == "GET" and rest == "":
            return {"full_name": self.repo, "private": self.private, "default_branch": "main",
                    "permissions": {"push": self.push, "pull": True}}
        if not self.push and method != "GET":
            raise _Status(403, "Resource not accessible by personal access token")
        if method == "GET" and rest == "/git/ref/heads/main":
            if not self.head:
                raise _Status(409, "Git Repository is empty.")
            return {"object": {"sha": self.head}}
        if method == "PUT" and rest.startswith("/contents/"):
            p = rest[len("/contents/"):]
            files = {k: self._blob(v) for k, v in self.files().items()}
            files[p] = self._blob(base64.b64decode(body["content"]))
            self._commit(files, body["message"])
            return {"commit": {"sha": self.head}}
        m = re.match(r"^/git/commits/([0-9a-f]+)$", rest)
        if method == "GET" and m:
            c = self.commits[m.group(1)]
            return {"sha": m.group(1), "tree": {"sha": c["tree"]}}
        m = re.match(r"^/git/trees/([0-9a-f]+)\?recursive=1$", rest)
        if method == "GET" and m:
            return {"tree": [{"path": p, "type": "blob", "sha": s} for p, s in self.trees[m.group(1)].items()]}
        if method == "POST" and rest == "/git/blobs":
            assert body["encoding"] == "base64"
            return {"sha": self._blob(base64.b64decode(body["content"]))}
        if method == "POST" and rest == "/git/trees":
            files = dict(self.trees[body["base_tree"]])
            for e in body["tree"]:
                if e["sha"] is None:
                    if e["path"] not in files:
                        raise _Status(422, "tree.sha is invalid")
                    del files[e["path"]]
                else:
                    assert e["sha"] in self.blobs
                    files[e["path"]] = e["sha"]
            return {"sha": self._tree(files)}
        if method == "POST" and rest == "/git/commits":
            sha = self._sha(f"{body['tree']}{body['parents']}{body['message']}{len(self.commits)}".encode())
            self.commits[sha] = {"tree": body["tree"], "parents": body["parents"], "message": body["message"]}
            return {"sha": sha}
        if method == "PATCH" and rest == "/git/refs/heads/main":
            if self.move_head_once:
                self.move_head_once = False
                files = {k: self._blob(v) for k, v in self.files().items()}
                files["notes.txt"] = self._blob(b"edited on github")
                self._commit(files, "edit on GitHub")
            if self.commits[body["sha"]]["parents"] != ([self.head] if self.head else []):
                raise _Status(422, "Update is not a fast forward")
            self.head = body["sha"]
            return {"object": {"sha": self.head}}
        raise _Status(404, "Not Found")


class _Status(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False
