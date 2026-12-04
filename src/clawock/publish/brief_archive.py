"""The public brief archive carried within a pinned data-plane generation."""
import hashlib
import json
from pathlib import Path
import re

from . import offhost_inputs

INDEX = "assets/data/brief-archive.json"
BRIEF_PATH = re.compile(r"memory/(?:\d{4}-\d{2}-\d{2}-pre-open\.md|weekly/\d{4}-W\d{2}\.md)")


_GOOGLE_REDIRECT = re.compile(
    r'https?://news\.google\.com/rss/articles/[^\s<>()"\x27，。！？；、）]+', re.I)


def is_google_news_redirect(url: str) -> bool:
    return _GOOGLE_REDIRECT.match(url) is not None


def strip_google_news_redirects(body: str) -> str:
    url = _GOOGLE_REDIRECT.pattern
    body = re.sub(r'\[([^\[\]\n]+)\]\(<?' + url + r'>?\)', r'\1', body, flags=re.I)
    body = re.sub(r'<a\b[^>]*href=["\x27]' + url + r'["\x27][^>]*>(.*?)</a>',
                  r'\1', body, flags=re.I | re.S)
    return _GOOGLE_REDIRECT.sub('', body)


def long_prose_lines(body: str, *, limit: int = 80) -> list[int]:
    """Locate long displayed tokens while ignoring Markdown and HTML link targets."""
    if body.startswith('---\n'):
        body = re.sub(r'\A---\n.*?\n---(?=\n)', lambda match: '\n' * match[0].count('\n'),
                      body, count=1, flags=re.S)
    body = re.sub(r'\]\((?:[^()\n]|\([^()\n]*\))*\)', ']', body)
    body = re.sub(r'</?[A-Za-z][^<>\n]*>', ' ', body)
    pattern = re.compile(r'[^\s\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]{'
                         + str(limit + 1) + r',}')
    return [number for number, line in enumerate(body.splitlines(), 1) if pattern.search(line)]


def fingerprint(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def index_entries(index_text: str) -> dict[str, str]:
    index = json.loads(index_text)
    if not isinstance(index, dict) or index.get("schema_version") != 1:
        raise ValueError("unsupported brief archive index")
    files = index.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("brief archive index is empty")
    for path, digest in files.items():
        if not BRIEF_PATH.fullmatch(path) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"invalid brief archive entry: {path!r}")
    return files


def update_index(previous: str | None, files: dict[str, str]) -> str:
    if not files or any(not BRIEF_PATH.fullmatch(path) for path in files):
        raise ValueError("brief archive update requires public daily or weekly Markdown")
    indexed = index_entries(previous) if previous is not None else {}
    indexed.update({path: fingerprint(body) for path, body in files.items()})
    return json.dumps({"schema_version": 1, "files": indexed}, sort_keys=True, indent=2) + "\n"


def verify(files: dict[str, str]) -> None:
    if INDEX not in files:
        return
    for path, digest in index_entries(files[INDEX]).items():
        if path not in files or fingerprint(files[path]) != digest:
            raise ValueError(f"brief archive entry missing or corrupt: {path}")


def read_brief(root: Path, path: str) -> dict[str, str]:
    if not BRIEF_PATH.fullmatch(path):
        raise ValueError("expected a public daily or weekly Markdown path")
    source = root / path
    if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
        raise ValueError("brief must resolve inside the workspace")
    return {path: source.read_bytes().decode("utf-8")}


def generation_index(store, previous: str | None, briefs: dict[str, str]) -> dict[str, str]:
    prior = None
    if previous and store._git("ls-tree", "--name-only", previous, INDEX):
        prior = store._git_blob(previous, INDEX)
    return {INDEX: update_index(prior, briefs)}


def daily_paths(day):
    return f'memory/{day}-pre-open.md', f'memory/{day}-plan.json'


def valid_daily_plan(text):
    try:
        plan = json.loads(text)
    except ValueError:
        return False
    if not isinstance(plan, dict):
        return False
    actions = plan.get('decisions')
    if actions is None:
        actions = plan.get('actions')
    return (isinstance(actions, list) and bool(actions)
            and all(isinstance(row, dict) and row.get('action') for row in actions))


def daily_artifact_issues(day, read):
    """Verify the daily Markdown and plan from one pinned data-plane commit."""
    name, plan_name = daily_paths(day)
    index = read(INDEX)
    if index is None:
        return None, 'published brief archive index unavailable'
    expected = index_entries(index).get(name)
    if expected is None:
        return ['brief_missing'], ''
    body = read(name)
    if body is None:
        return ['brief_missing'], ''
    if fingerprint(body) != expected:
        return ['brief_invalid'], ''
    manifest = read(offhost_inputs.MANIFEST)
    if manifest is None:
        return None, 'published off-host input manifest unavailable'
    plan_hash = offhost_inputs.entries(manifest).get(plan_name)
    if plan_hash is None:
        return ['plan_missing'], ''
    plan = read(offhost_inputs.PREFIX + plan_name)
    if plan is None:
        return ['plan_missing'], ''
    if offhost_inputs.digest(plan) != plan_hash or not valid_daily_plan(plan):
        return ['plan_invalid'], ''
    return [], ''
