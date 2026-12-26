"""The public brief archive carried within a pinned data-plane generation."""
import hashlib
import json
from pathlib import Path
import re

from clawock.publish.sidecars import published_brief_version

INDEX = "assets/data/brief-archive.json"
PLAN_PATH = re.compile(r"memory/\d{4}-\d{2}-\d{2}-plan\.json")
BRIEF_PATH = re.compile(r"memory/(?:\d{4}-\d{2}-\d{2}-pre-open\.md|weekly/\d{4}-W\d{2}(?:-en)?\.md)")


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


def _index(index_text: str) -> dict:
    index = json.loads(index_text)
    if not isinstance(index, dict) or index.get("schema_version") != 1:
        raise ValueError("unsupported brief archive index")
    return index


def _entries(files, pattern):
    if not isinstance(files, dict):
        raise ValueError("invalid brief archive member list")
    for path, checksum in files.items():
        if (not pattern.fullmatch(path) or not isinstance(checksum, str)
                or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise ValueError(f"invalid brief archive entry: {path!r}")
    return files


def index_entries(index_text: str) -> dict[str, str]:
    files = _entries(_index(index_text).get("files"), BRIEF_PATH)
    if not files:
        raise ValueError("brief archive index is empty")
    return files


def plan_entries(index_text: str) -> dict[str, str]:
    return _entries(_index(index_text).get("plans", {}), PLAN_PATH)


def update_index(previous: str | None, files: dict[str, str]) -> str:
    if not files or any(not (BRIEF_PATH.fullmatch(path) or PLAN_PATH.fullmatch(path)) for path in files):
        raise ValueError("brief archive update requires daily or weekly Markdown or a daily plan")
    previous_entries = index_entries(previous) if previous is not None else {}
    indexed = previous_entries.copy()
    plans = plan_entries(previous) if previous is not None else {}
    for path, body in files.items():
        if PLAN_PATH.fullmatch(path):
            brief = path.removesuffix("-plan.json") + "-pre-open.md"
            if brief not in files:
                raise ValueError("a plan must be archived with its rendered brief")
            plans[path] = fingerprint(body)
        else:
            indexed[path] = fingerprint(body)
    for path in files:
        if path.endswith("-pre-open.md"):
            plan = path.removesuffix("-pre-open.md") + "-plan.json"
            if plan not in files and indexed[path] != previous_entries.get(path):
                plans.pop(plan, None)
    result = {"schema_version": 1, "files": indexed}
    if plans:
        result["plans"] = plans
    return json.dumps(result, sort_keys=True, indent=2) + "\n"


def valid_plan(text):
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


def inspect_slot(read, day):
    """Verify a report and plan from one caller-pinned generation."""
    report = f'memory/{day}-pre-open.md'
    plan = f'memory/{day}-plan.json'
    index = read(INDEX)
    if index is None:
        return None, 'published brief archive index unavailable'
    expected = index_entries(index).get(report)
    body = read(report) if expected else None
    if body is None:
        return ['brief_missing'], ''
    if not body.strip() or fingerprint(body) != expected:
        return ['brief_invalid'], ''

    expected_plan = plan_entries(index).get(plan)
    if expected_plan is None:
        from clawock.publish import offhost_inputs

        # Older generations published plans only through the periodic host audit.
        manifest = read(offhost_inputs.MANIFEST)
        if manifest is None:
            return None, 'published off-host input manifest unavailable'
        expected_plan = offhost_inputs.entries(manifest).get(plan)
        plan = offhost_inputs.PREFIX + plan
    body = read(plan) if expected_plan else None
    if body is None:
        return ['plan_missing'], ''
    if fingerprint(body) != expected_plan or not valid_plan(body):
        return ['plan_invalid'], ''
    return [], ''


def verify(files: dict[str, str]) -> None:
    if INDEX not in files:
        return
    for path, digest in index_entries(files[INDEX]).items():
        if path not in files or fingerprint(files[path]) != digest:
            raise ValueError(f"brief archive entry missing or corrupt: {path}")


def _read_member(root: Path, path: str) -> str:
    source = root / path
    if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
        raise ValueError("brief artifact must resolve inside the workspace")
    return source.read_bytes().decode("utf-8")


def read_brief(root: Path, path: str, *, include_plan=False) -> dict[str, str]:
    if not BRIEF_PATH.fullmatch(path):
        raise ValueError("expected a public daily or weekly Markdown path")
    files = {path: _read_member(root, path)}
    if include_plan and path.endswith("-pre-open.md"):
        plan = path.removesuffix("-pre-open.md") + "-plan.json"
        body = _read_member(root, plan)
        if not valid_plan(body):
            raise ValueError("published brief requires a non-empty validated plan")
        files[plan] = body
    return files


def read_versions(root: Path, brief: str) -> dict[str, str]:
    if not brief.endswith("-pre-open.md"):
        return {}
    day = Path(brief).name.removesuffix("-pre-open.md")
    directory = root / "memory/brief-versions" / day
    versions = {}
    for version in sorted(directory.glob("*")):
        name = version.relative_to(root).as_posix()
        if published_brief_version(name) and version.is_file():
            versions[name] = _read_member(root, name)
    return versions


def generation_index(store, previous: str | None, briefs: dict[str, str]) -> dict[str, str]:
    prior = None
    if previous and store._git("ls-tree", "--name-only", previous, INDEX):
        prior = store._git_blob(previous, INDEX)
    return {INDEX: update_index(prior, briefs)}
