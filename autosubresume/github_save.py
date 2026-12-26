"""'Save to GitHub': puts one application into your private GitHub repo as a single commit.

No Git installation or commands needed: we talk to GitHub's web API with your token.
The first save creates the private repo for you (if your token is allowed to);
otherwise create an empty private repo with that name on github.com once.
"""

from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"


class GitHubError(Exception):
    """A GitHub problem, with a message written for the user."""


def _ctx():
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _req(token: str, method: str, path: str, body: dict | None = None):
    """Returns (status, json). Raises GitHubError for network problems and 401s."""
    req = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
                 "User-Agent": "auto-sub-resume"})
    try:
        with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            data = {}
        if e.code == 401:
            raise GitHubError("GitHub didn't accept your token. Check it in Settings (it may have expired).") from None
        return e.code, data
    except urllib.error.URLError as e:
        raise GitHubError(f"Couldn't reach GitHub. Check your internet connection. ({e.reason})") from None
    except (TimeoutError, OSError):  # includes socket.timeout on Python 3.9
        raise GitHubError("GitHub took too long to answer. Please try again.") from None


def _check(status: int, data: dict, what: str):
    if status == 403 or status == 404:
        raise GitHubError(
            f"GitHub refused to {what}. Make sure your token has access to the repo, with "
            f"“Contents: Read and write” permission (see the README).")
    if status >= 300:
        raise GitHubError(f"GitHub couldn't {what} ({status}). {data.get('message', '')}".strip())


def _ensure_repo(token: str, owner: str, repo: str) -> dict:
    status, data = _req(token, "GET", f"/repos/{owner}/{urllib.parse.quote(repo)}")
    if status == 200:
        if not data.get("private"):
            raise GitHubError(f"The repo “{repo}” is public. For your privacy, make it private on GitHub "
                              f"(Settings → Danger Zone → Change visibility) or choose another name.")
        return data
    if status != 404:
        _check(status, data, "open your repo")
    status, data = _req(token, "POST", "/user/repos", {
        "name": repo, "private": True, "auto_init": True,
        "description": "My job applications, saved by Auto Sub Resume"})
    if status in (403, 404):
        raise GitHubError(
            f"Your token isn't allowed to create repos. On github.com, create a new PRIVATE repo named "
            f"“{repo}” (tick “Add a README file”), give your token access to it, then click Save again.")
    _check(status, data, "create your private repo")
    return data


def save_application(token: str, repo: str, folder: str, files: dict, message: str) -> str:
    """Commit `files` ({name: bytes}) into `folder/` of the repo. Returns a link to the folder."""
    if not token:
        raise GitHubError("Add your GitHub token in Settings first.")
    repo = (repo or "auto-sub-resume-history").strip()
    status, me = _req(token, "GET", "/user")
    _check(status, me, "identify your account")
    owner = me["login"]
    info = _ensure_repo(token, owner, repo)
    branch = info.get("default_branch") or "main"
    base = f"/repos/{owner}/{urllib.parse.quote(repo)}"

    status, ref = _req(token, "GET", f"{base}/git/ref/heads/{urllib.parse.quote(branch)}")
    if status in (404, 409):  # brand-new empty repo: give it a first commit
        status, data = _req(token, "PUT", f"{base}/contents/README.md", {
            "message": "Set up job applications history",
            "content": base64.b64encode(b"# My job applications\n\nSaved by Auto Sub Resume.\n").decode()})
        _check(status, data, "set up your repo")
        status, ref = _req(token, "GET", f"{base}/git/ref/heads/{urllib.parse.quote(branch)}")
    _check(status, ref, "read your repo")
    parent_sha = ref["object"]["sha"]
    status, parent = _req(token, "GET", f"{base}/git/commits/{parent_sha}")
    _check(status, parent, "read your repo")

    tree = []
    for name, content in files.items():
        status, blob = _req(token, "POST", f"{base}/git/blobs",
                            {"content": base64.b64encode(content).decode(), "encoding": "base64"})
        _check(status, blob, "upload your files")
        tree.append({"path": f"{folder}/{name}", "mode": "100644", "type": "blob", "sha": blob["sha"]})
    status, new_tree = _req(token, "POST", f"{base}/git/trees", {"base_tree": parent["tree"]["sha"], "tree": tree})
    _check(status, new_tree, "upload your files")
    status, commit = _req(token, "POST", f"{base}/git/commits",
                          {"message": message, "tree": new_tree["sha"], "parents": [parent_sha]})
    _check(status, commit, "save the commit")
    status, data = _req(token, "PATCH", f"{base}/git/refs/heads/{urllib.parse.quote(branch)}", {"sha": commit["sha"]})
    _check(status, data, "save the commit")
    return f"https://github.com/{owner}/{urllib.parse.quote(repo)}/tree/{urllib.parse.quote(branch)}/{urllib.parse.quote(folder)}"


def commit_message(company: str, role: str, review: dict, changes: list, has_cover: bool, note: str) -> str:
    title = " – ".join(x for x in (company, role) if x) or "Application"
    lines = [f"Resume: {title}", "", f"Match score: {review.get('match_score', 0)}/100",
             f"Cover letter: {'yes' if has_cover else 'no'}"]
    if changes:
        lines += ["", "What the AI did:"] + [f"- {c}" for c in changes[:6]]
    if review.get("missing"):
        lines += ["", "Still missing (from the job):"] + [f"- {m['item']}" for m in review["missing"][:6]]
    if note.strip():
        lines += ["", f"My note: {note.strip()}"]
    return "\n".join(lines)
