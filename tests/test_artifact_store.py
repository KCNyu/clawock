"""Where a generation goes, and what it must not disturb on the way (#314)."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clawock.publish import FilesystemStore, GitBranchStore  # noqa: E402


GENERATION = {
    "assets/data/dashboard.json": '{"totals": 1}',
    "assets/data/overview.json": '{"generation_id": "one"}',
}


def _git(root, *args, **kwargs):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, **kwargs,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A working checkout with a real remote, so pushes are exercised for real."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "master", str(origin))
    work = tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-b", "master")
    _git(work, "config", "user.name", "test")
    _git(work, "config", "user.email", "test@example.invalid")
    _git(work, "remote", "add", "origin", str(origin))
    (work / "README.md").write_text("source\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "source")
    _git(work, "push", "-u", "origin", "master")
    return work


def _branch_tree(repo, branch):
    """path -> contents, as the data branch actually holds them."""
    names = _git(repo, "ls-tree", "-r", "--name-only", f"origin/{branch}").split()
    return {n: _git(repo, "show", f"origin/{branch}:{n}") for n in names}


def test_the_current_branch_tree_contains_the_current_generation(repo):
    """The payload paths and latest tree stay stable as the branch fast-forwards."""
    store = GitBranchStore(repo, "data-plane")

    store.publish(GENERATION, label="first")
    store.publish({**GENERATION, "assets/data/dashboard.json": '{"totals": 2}'},
                  label="second")
    _git(repo, "fetch", "origin", "data-plane")

    assert _git(repo, "rev-list", "--count", "origin/data-plane") == "2"
    assert _branch_tree(repo, "data-plane") == {
        "assets/data/dashboard.json": '{"totals": 2}',
        "assets/data/overview.json": '{"generation_id": "one"}',
    }, "the branch holds exactly the latest generation, at its published paths"


@pytest.mark.parametrize("dashboard_changed", [True, False])
def test_a_ready_host_audit_shares_only_a_substantive_publication(
        repo, monkeypatch, dashboard_changed):
    import json

    from clawock.publish.offhost_inputs import REQUIRED, collect, verify
    from clawock.publish import audit_batch

    store = GitBranchStore(repo, "data-plane")
    start = store.publish(GENERATION)
    for name in REQUIRED:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{"audit":true}\r\n')
    audit = collect(repo)
    validation = '{"ok":true,"checked_at":"2026-12-04T01:20:02+00:00"}\n'
    joined = []

    def dashboard_during_handoff(seconds):
        assert seconds == audit_batch.JOIN_WINDOW_SECONDS
        candidate = {**GENERATION, "assets/data/dashboard.json": '{"totals": 2}'}
        joined.append(store.publish(
            candidate, overlay=True,
            equivalent=lambda *_: not dashboard_changed,
            join=lambda parent: audit_batch.pending_audit(store, repo, parent)))

    monkeypatch.setattr(audit_batch, "sleep", dashboard_during_handoff)
    result = audit_batch.publish_audit(
        store, repo, {**audit, audit_batch.AUDIT_PATH: validation}, join_dashboard=True)

    assert joined[0].changed is dashboard_changed
    assert result.changed is not dashboard_changed
    assert _git(repo, "rev-list", "--count", result.receipt) == "2"
    assert _git(repo, "rev-parse", f"{result.receipt}^") == start.receipt
    assert store.read(result.receipt, audit_batch.AUDIT_PATH) == validation
    fetched = {name: store.read(result.receipt, name) for name in audit}
    assert fetched == audit
    verify(fetched)
    dashboard = store.read(result.receipt, "assets/data/dashboard.json")
    assert json.loads(dashboard)["totals"] == (2 if dashboard_changed else 1)
    assert not audit_batch.pending_path(store, repo).exists()


def test_publishing_leaves_the_caller_checkout_alone(repo):
    """The live publisher runs inside the workspace checkout while it is on
    `master` with other files in flight. A store that reached the branch by
    checking out, adding and committing would publish by disturbing the very tree
    it publishes from — so this asserts HEAD, the index and the worktree are
    exactly as they were."""
    (repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
    (repo / "staged.txt").write_text("mid-edit\n", encoding="utf-8")
    _git(repo, "add", "staged.txt")
    before_head = _git(repo, "rev-parse", "HEAD")
    before_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    before_status = _git(repo, "status", "--porcelain")

    GitBranchStore(repo, "data-plane").publish(GENERATION, label="x")

    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD") == before_branch
    assert _git(repo, "status", "--porcelain") == before_status
    assert not (repo / "assets").exists(), (
        "the published paths must not appear in the caller's worktree")


def test_publishing_does_not_leave_the_caller_repository_shallow(repo):
    """Reading the branch fetches it, and `--depth=1` there writes a shallow
    boundary into the CALLER's repository — repository-wide state, not
    per-ref. A shallow repository has its pushes rejected ("shallow update not
    allowed"), so the next thing to break is not the data plane but the `master`
    publish this same script performs three lines later.

    Not hypothetical: it took a full publish, an unchanged republish and a lost
    branch to surface, which is why the unit tests missed it and an end-to-end
    run did not.
    """
    store = GitBranchStore(repo, "data-plane")
    store.publish(GENERATION, label="first")
    store.publish(GENERATION, label="unchanged")           # the read that fetches

    assert _git(repo, "rev-parse", "--is-shallow-repository") == "false"
    _git(repo, "push", "origin", "master")                  # the master publish


def test_a_published_generation_reads_back_byte_for_byte(repo, tmp_path):
    """Byte-equality between what was published and what is served is the
    acceptance criterion for the whole migration, and the easiest way to lose it
    is a trailing newline: `git` output is routinely stripped, and a JSON payload
    ends in one. Round-tripped through a real push and a real fetch."""
    generation = {
        "assets/data/dashboard.json": '{"totals": 1}\n',
        "assets/data/overview.json": '{"generation_id": "one"}\n',
        "memory/brief notes.md": "盤前\n0123456789 blob 99\r\n尾行",
    }
    store = GitBranchStore(repo, "data-plane")
    store.publish(generation, label="round trip")

    into = tmp_path / "checkout"
    written = store.fetch(into, names=list(generation))

    assert written == list(generation)
    for name, text in generation.items():
        assert (into / name).read_bytes() == text.encode("utf-8")


def test_fetch_pins_one_generation_across_an_unrelated_fetch(repo, tmp_path, monkeypatch):
    store = GitBranchStore(repo, "data-plane")
    store.publish(GENERATION)
    other = {name: "unrelated generation" for name in GENERATION}
    GitBranchStore(repo, "other-data").publish(other)
    real_blobs = store._git_blobs

    def interleaved(ref, names, **kwargs):
        _git(repo, "fetch", "origin", "other-data")
        return real_blobs(ref, names, **kwargs)

    monkeypatch.setattr(store, "_git_blobs", interleaved)
    into = tmp_path / "materialised"
    store.fetch(into, names=list(GENERATION))
    assert {name: (into / name).read_text() for name in GENERATION} == GENERATION


def test_store_reads_leave_the_callers_fetch_head_untouched(repo, tmp_path):
    store = GitBranchStore(repo, "data-plane")
    first = store.publish(GENERATION)
    _git(repo, "fetch", "origin", "master")
    before = _git(repo, "rev-parse", "FETCH_HEAD")
    store.fetch(tmp_path / "materialised")
    again = store.publish(GENERATION)
    assert not again.changed and again.receipt == first.receipt
    assert _git(repo, "rev-parse", "FETCH_HEAD") == before
    assert not _git(repo, "for-each-ref", "refs/clawock/fetch/")


def test_missing_member_is_checked_against_the_same_pinned_generation(repo, tmp_path):
    store = GitBranchStore(repo, "data-plane")
    store.publish(GENERATION)
    missing = "assets/data/decision_trail.json"
    observed = []

    def allow(commit, absent):
        observed.append((absent, store._git_blob(commit, "assets/data/dashboard.json")))
        return absent if observed[-1][1] == GENERATION["assets/data/dashboard.json"] else []

    written = store.fetch(tmp_path / "materialised", names=[*GENERATION, missing],
                          allow_missing=allow)
    assert written == list(GENERATION)
    assert observed == [([missing], GENERATION["assets/data/dashboard.json"])]
    assert not _git(repo, "for-each-ref", "refs/clawock/fetch/")


@pytest.mark.parametrize("operation", ["fetch", "publish"])
def test_other_fetch_cannot_replace_the_snapshot_before_it_is_pinned(
        repo, tmp_path, monkeypatch, operation):
    store = GitBranchStore(repo, "data-plane")
    first = store.publish(GENERATION)
    GitBranchStore(repo, "other-data").publish({name: "other" for name in GENERATION})
    real_git = store._git

    def interleaved(*args, **kwargs):
        result = real_git(*args, **kwargs)
        if args[0] == "fetch":
            _git(repo, "fetch", "origin", "other-data")
        return result

    monkeypatch.setattr(store, "_git", interleaved)
    if operation == "fetch":
        into = tmp_path / "materialised"
        store.fetch(into)
        assert {name: (into / name).read_text() for name in GENERATION} == GENERATION
    else:
        again = store.publish(GENERATION)
        assert not again.changed and again.receipt == first.receipt
    assert not _git(repo, "for-each-ref", "refs/clawock/fetch/")


def test_a_materialised_generation_is_readable_by_whoever_serves_it(repo, tmp_path):
    """`mkstemp` creates 0600 and `os.replace` swaps the inode, so a published
    file inherits the staging permissions rather than its own.

    Invisible for as long as these went out through git — the index normalises
    the mode to 100644 — and load-bearing the moment a consumer reads them off
    disk instead. The Pages build was the first: `jekyll-build-pages` runs in a
    container as another user and could not read its own inputs
    (`PermissionError: … _site/assets/data/overview.json`).
    """
    store = GitBranchStore(repo, "data-plane")
    store.publish(GENERATION, label="x")

    into = tmp_path / "checkout"
    store.fetch(into, names=list(GENERATION))

    for name in GENERATION:
        mode = (into / name).stat().st_mode & 0o777
        assert mode == 0o644, f"{name} published as {oct(mode)}"


def test_a_generation_the_branch_does_not_carry_is_refused(repo, tmp_path):
    """Materialising three of manifest-listed outputs would leave the fourth as whatever the
    checkout already had — one page serving two generations, with nothing in the
    logs. The reader asserts the whole set."""
    GitBranchStore(repo, "data-plane").publish(GENERATION, label="x")

    with pytest.raises(FileNotFoundError, match="decision_audit"):
        GitBranchStore(repo, "data-plane").fetch(
            tmp_path / "checkout",
            names=[*GENERATION, "assets/data/decision_audit.json"])
    assert not (tmp_path / "checkout").exists(), (
        "nothing is materialised when the generation is incomplete")
    assert not _git(repo, "for-each-ref", "refs/clawock/fetch/"), (
        "a failed materialisation must release the temporary generation ref")


@pytest.mark.parametrize("branch", ["master", "main", "HEAD"])
def test_a_branch_that_is_built_on_is_refused(repo, branch):
    """Every publish discards the target's history. Pointed at `master` that is
    not a bad publish, it is the repository."""
    with pytest.raises(ValueError, match="protected branch"):
        GitBranchStore(repo, branch).publish(GENERATION, label="x")


def test_the_default_branch_is_refused_under_any_name(repo, tmp_path):
    """`master`/`main` are a static guess; the remote's own default branch is the
    real answer, and it is asked OF THE REMOTE.

    `refs/remotes/origin/HEAD` is a local convenience that plenty of checkouts do
    not have — this one included until something creates it. Reading only that
    would leave a repository whose default is `trunk` protected by nothing but
    the static list, which is the case this exists for.
    """
    _git(repo, "push", "origin", "master:refs/heads/trunk")
    _git(tmp_path / "origin.git", "symbolic-ref", "HEAD", "refs/heads/trunk")
    assert "origin/HEAD" not in _git(repo, "branch", "-r"), (
        "the local remote-HEAD ref must be absent, or this proves nothing")

    with pytest.raises(ValueError, match="protected branch"):
        GitBranchStore(repo, "trunk").publish(GENERATION, label="x")


@pytest.mark.parametrize("branch", ["refs/heads/master", ""])
def test_something_that_is_not_a_branch_name_is_refused(repo, branch):
    """A fully-qualified ref would be pushed to `refs/heads/refs/heads/master`,
    so the guard above would be inspecting a name nothing is published to — the
    caller asked for one branch and got a different one, silently."""
    with pytest.raises(ValueError, match="expected a branch name"):
        GitBranchStore(repo, branch).publish(GENERATION, label="x")


def test_republishing_the_same_generation_does_not_write(repo):
    """The store compares against the branch, so an unchanged generation is a
    no-op it reports rather than a second commit of the same bytes. Callers use
    `changed` to decide whether anything needs deploying."""
    store = GitBranchStore(repo, "data-plane")
    first = store.publish(GENERATION, label="first")

    again = store.publish(GENERATION, label="second")

    assert first.changed and not again.changed
    assert again.receipt == first.receipt, "the branch tip must not move"


def test_a_publish_that_never_arrived_is_retried_by_the_next_one(repo):
    """The self-healing property, and the reason the caller must NOT gate this on
    its own "did anything change locally".

    Generation N reaches `master` but not the branch. Nothing changes locally
    afterwards, so a caller gated on its own diff would never try again and the
    branch would sit a generation behind until the next genuine change — on a
    quiet day, indefinitely. Comparing against the branch instead makes the next
    tick repair it with no new information.
    """
    store = GitBranchStore(repo, "data-plane")
    store.publish(GENERATION, label="generation N")
    _git(repo, "push", "origin", "--delete", "data-plane")   # the publish is lost

    repaired = store.publish(GENERATION, label="generation N")

    assert repaired.changed, "an absent branch must be republished, not skipped"
    _git(repo, "fetch", "origin", "data-plane")
    assert _branch_tree(repo, "data-plane") == GENERATION


def test_the_filesystem_default_is_idempotent_too(tmp_path):
    """Same contract on both sides of the seam, so a caller reading `changed`
    behaves the same whichever store it was configured with."""
    store = FilesystemStore(tmp_path / "out")
    assert store.publish(GENERATION).changed
    assert not store.publish(GENERATION).changed


def test_an_empty_generation_is_refused_rather_than_treated_as_a_no_op(repo):
    """`GitBranchStore` replaces its whole state, so publishing zero files is not
    "nothing changed" — it is deleting the data plane. Refused in the shared
    check, so the filesystem default cannot drift away from it either."""
    with pytest.raises(ValueError, match="empty generation"):
        GitBranchStore(repo, "data-plane").publish({}, label="x")
    with pytest.raises(ValueError, match="empty generation"):
        FilesystemStore(repo / "out").publish({}, label="x")


def test_a_generation_member_cannot_escape_the_store(tmp_path):
    """Members are addressed by relative path in both stores; an absolute path or
    a `..` would write outside the store in the filesystem case and commit a path
    git would refuse in the other."""
    store = FilesystemStore(tmp_path / "out")
    with pytest.raises(ValueError, match="relative path"):
        store.publish({"../escape.json": "{}"})
    with pytest.raises(ValueError, match="relative path"):
        store.publish({str(tmp_path / "escape.json"): "{}"})


def test_the_filesystem_default_keeps_the_published_layout(tmp_path):
    """The layout is the contract shared with `DirectoryBaseline` and with the
    data branch: outputs keep their workspace-relative path rather than being
    flattened, so "what did we publish last time" resolves the same way wherever
    the generation was stored."""
    out = tmp_path / "out"

    result = FilesystemStore(out).publish(GENERATION, label="ignored")

    assert result.receipt == str(out) and result.changed
    assert (out / "assets/data/dashboard.json").read_text(encoding="utf-8") == '{"totals": 1}'
    assert (out / "assets/data/overview.json").read_text(encoding="utf-8") == '{"generation_id": "one"}'


# ── the retry could not see the failure it was written for (2026-09-07) ──────


def test_a_timed_out_push_is_retried(repo, monkeypatch):
    """`TimeoutExpired` is a SIBLING of `CalledProcessError`, not a subclass.

    So `except subprocess.CalledProcessError` — the only handler this ladder had
    — never caught a hung push, and the retry that exists precisely to survive a
    transient remote raised straight through on the one failure mode that
    actually occurs. All 12 publish failures logged on 2026-09-07 were timeouts;
    not one of them was retried.
    """
    from clawock.publish import store as store_module

    store = GitBranchStore(repo, "data-plane")
    real_git = store._git
    calls = {"push": 0}

    def flaky(*args, **kwargs):
        if args and args[0] == "push":
            calls["push"] += 1
            if calls["push"] == 1:
                raise subprocess.TimeoutExpired(cmd=["git", "push"], timeout=120)
        return real_git(*args, **kwargs)

    monkeypatch.setattr(store, "_git", flaky)
    monkeypatch.setattr(store_module.time, "sleep", lambda _s: None)

    result = store.publish(GENERATION, label="x")

    assert result.changed
    assert calls["push"] == 2                      # hung once, landed on retry
    assert _git(repo, "ls-remote", "origin", "data-plane")


def test_a_push_that_never_stops_hanging_still_fails(repo, monkeypatch):
    """Retrying a timeout must not become swallowing it."""
    from clawock.publish import store as store_module

    store = GitBranchStore(repo, "data-plane")
    real_git = store._git

    def always_hangs(*args, **kwargs):
        if args and args[0] == "push":
            raise subprocess.TimeoutExpired(cmd=["git", "push"], timeout=120)
        return real_git(*args, **kwargs)

    monkeypatch.setattr(store, "_git", always_hangs)
    monkeypatch.setattr(store_module.time, "sleep", lambda _s: None)

    with pytest.raises(subprocess.TimeoutExpired):
        store.publish(GENERATION, label="x")


def test_the_outer_publish_budget_can_actually_hold_the_retry_ladder():
    """The caller's cap and the store's per-call cap have to agree.

    They only agreed by coincidence until 2026-09-07 — both were the literal
    120, so the budget for the WHOLE publish script equalled the budget for one
    of the network calls inside it. A first call that hung consumed the
    entire outer allowance and the ladder below it was unreachable by
    construction.
    """
    from clawock.harness import _harness_common
    from clawock.publish import store as store_module
    from clawock.publish.deploy import DEPLOY_REQUEST_TIMEOUT_SECONDS

    budget = store_module.PUBLISH_BUDGET_SECONDS
    assert budget > store_module.GIT_CALL_TIMEOUT_SECONDS * store_module.PUSH_ATTEMPTS
    assert budget >= (store_module.PUBLISH_NETWORK_CALLS * store_module.GIT_CALL_TIMEOUT_SECONDS
                      + DEPLOY_REQUEST_TIMEOUT_SECONDS)
    # …and the harness caller must use it rather than restate a number.
    source = Path(_harness_common.__file__).read_text()
    assert "timeout=publish_store.PUBLISH_BUDGET_SECONDS" in source
    assert "'publish_generation.sh')],\n            capture_output=True, text=True, timeout=120" not in source


def test_a_publish_names_the_generation_it_replaced_and_can_read_it(repo):
    """The deploy decision compares against exactly what this publish replaced,
    not a local cache that may be a tick behind."""
    store = GitBranchStore(repo, "data-plane")
    first = store.publish(GENERATION, label="first")
    assert first.previous is None

    second = store.publish({**GENERATION, "assets/data/dashboard.json": '{"totals": 2}\n'},
                           label="second")
    assert second.changed and second.previous == first.receipt
    assert store.read(second.previous, "assets/data/dashboard.json") == '{"totals": 1}'
    assert store.read(second.previous, "assets/data/missing.json") is None


def test_archive_and_dashboard_publications_share_a_fast_forward_branch(repo, tmp_path):
    from clawock.publish import brief_archive

    store = GitBranchStore(repo, "data-plane")
    brief = "memory/2026-11-27-pre-open.md"
    body = "# Existing report\n"
    files = {brief: body}
    seeded = store.publish({**files, brief_archive.INDEX: brief_archive.update_index(None, files)}, overlay=True)
    updated = store.publish(GENERATION, overlay=True)
    assert updated.previous == seeded.receipt
    assert _git(repo, "rev-parse", f"{updated.receipt}^") == seeded.receipt

    dest = tmp_path / "published"
    store.fetch(dest, validate=brief_archive.verify)
    assert (dest / brief).read_text() == body
    assert set(brief_archive.index_entries((dest / brief_archive.INDEX).read_text())) == {brief}

    store.publish({brief: "mismatched body\n"}, overlay=True)
    rejected = tmp_path / "rejected"
    with pytest.raises(ValueError, match="brief archive entry missing or corrupt"):
        store.fetch(rejected, validate=brief_archive.verify)
    assert not rejected.exists()


def test_overlay_retries_on_the_current_parent_without_losing_another_writer(repo, monkeypatch):
    from clawock.publish import store as store_module

    publisher = GitBranchStore(repo, 'data-plane')
    other = GitBranchStore(repo, 'data-plane')
    original = publisher.publish(GENERATION)
    actual_git = publisher._git
    competing = None

    def race(*args, **kwargs):
        nonlocal competing
        if args[0] == 'push' and competing is None:
            competing = other.publish({'memory/weekly/2026-W48.md': 'published\n'}, overlay=True)
        return actual_git(*args, **kwargs)

    monkeypatch.setattr(publisher, '_git', race)
    monkeypatch.setattr(store_module.time, 'sleep', lambda _: None)
    updated = publisher.publish({'assets/data/dashboard.json': '{"totals": 2}'}, overlay=True)
    assert competing.previous == original.receipt
    assert updated.previous == competing.receipt
    assert _branch_tree(repo, 'data-plane') == {
        'assets/data/dashboard.json': '{"totals": 2}',
        'assets/data/overview.json': GENERATION['assets/data/overview.json'],
        'memory/weekly/2026-W48.md': 'published',
    }


def test_daily_publish_updates_dashboard_and_archive_together(repo, tmp_path):
    from ops.publish import publish_data_branch
    from clawock.publish import brief_archive

    publisher = ROOT / "ops/publish/publish_data_branch.py"
    fetcher = ROOT / "ops/pages/fetch_data_plane.py"
    current = "memory/2026-11-28-pre-open.md"
    previous = {"memory/weekly/2026-W47.md": "# Last week's review\n"}
    (repo / current).parent.mkdir()
    (repo / current).write_text("# Validated brief\n")
    for name in publish_data_branch.DATA_PLANE_FILES:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}\n")

    store = GitBranchStore(repo, "data-plane")
    seeded = store.publish({**previous, brief_archive.INDEX: brief_archive.update_index(None, previous)})
    subprocess.run([sys.executable, str(publisher), "--root", str(repo),
                    "--brief", current], check=True, capture_output=True)
    _git(repo, "fetch", "origin", "data-plane")
    assert _git(repo, "rev-parse", "origin/data-plane^") == seeded.receipt

    dashboard_cache = tmp_path / "dashboard"
    subprocess.run([sys.executable, str(fetcher), "--repo", str(repo), "--into",
                    str(dashboard_cache)], check=True, capture_output=True)
    assert not (dashboard_cache / "memory").exists()

    pages_source = tmp_path / "pages"
    subprocess.run([sys.executable, str(fetcher), "--repo", str(repo), "--into",
                    str(pages_source), "--expect-brief-archive"], check=True, capture_output=True)
    assert (pages_source / current).read_bytes() == (repo / current).read_bytes()
    for name, body in previous.items():
        assert (pages_source / name).read_text() == body
    for name in publish_data_branch.DATA_PLANE_FILES:
        expected = b"{}" if name in publish_data_branch.BROWSER_PAYLOADS else (repo / name).read_bytes()
        assert (pages_source / name).read_bytes() == expected


def test_deferred_generation_does_not_claim_to_be_stored_and_flushes_intact(repo):
    store = GitBranchStore(repo, 'data-plane')
    first = store.publish(GENERATION)
    writes = {**GENERATION, 'receipt.json': '{"timings": 123}'}
    seen = []

    def defer(previous, captured):
        seen.append((previous, captured))
        return True

    held = store.publish(writes, overlay=True, defer=defer)
    assert held.deferred and not held.changed and held.receipt == first.receipt
    assert store.read(held.receipt, 'receipt.json') is None
    assert seen == [(first.receipt, writes)]
    flushed = store.publish(writes, overlay=True, defer=lambda *_: False)
    assert flushed.changed and not flushed.deferred
    assert store.read(flushed.receipt, 'receipt.json') == writes['receipt.json']


def test_daily_brief_archive_keeps_its_plan_beyond_a_dashboard_refresh(tmp_path):
    from clawock.publish import brief_archive

    day = '2026-12-04'
    report = f'memory/{day}-pre-open.md'
    plan = f'memory/{day}-plan.json'
    files = {report: '# Validated brief\n', plan: '{"decisions": [{"action": "hold"}]}'}
    for path, body in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
    artifacts = brief_archive.read_brief(tmp_path, report, include_plan=True)
    assert artifacts == files
    index = brief_archive.update_index(None, artifacts)
    # An ordinary overlay publisher updates only its dashboard paths.
    generation = {brief_archive.INDEX: index, **artifacts, 'assets/data/dashboard.json': '{}'}
    assert brief_archive.inspect_slot(generation.get, day) == ([], '')
    empty = {**artifacts, report: ' \n'}
    empty_generation = {brief_archive.INDEX: brief_archive.update_index(None, empty), **empty}
    assert brief_archive.inspect_slot(empty_generation.get, day) == (['brief_invalid'], '')
    generation[plan] = '{}'
    assert brief_archive.inspect_slot(generation.get, day) == (['plan_invalid'], '')
    revised = brief_archive.update_index(index, {report: '# Unpaired revision\n'})
    assert plan not in brief_archive.plan_entries(revised)


def test_live_daily_archive_publishes_the_plan_and_versions_without_a_panel(repo, monkeypatch):
    from clawock.publish import brief_archive

    day = "2026-12-04"
    brief = f"memory/{day}-pre-open.md"
    plan = f"memory/{day}-plan.json"
    version = f"memory/brief-versions/{day}/v1-12345678.md"
    files = {brief: "# Validated brief\n", plan: '{"actions":[{"action":"hold"}]}\n',
             version: "# Saved revision\n"}
    for name, body in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    panel = "assets/data/dashboard.json"
    store = GitBranchStore(repo, "data-plane")
    first = store.publish({panel: "{}\n"})
    monkeypatch.setenv("CLAWOCK_DATA_PLANE_ONLY", "1")
    subprocess.run([sys.executable, str(ROOT / "ops/publish/publish_brief_archive.py"),
                    "--root", str(repo), "--brief", brief], check=True, capture_output=True)
    _git(repo, "fetch", "origin", "data-plane")
    latest = _git(repo, "rev-parse", "origin/data-plane").strip()
    assert _git(repo, "rev-parse", f"{latest}^").strip() == first.receipt
    assert store.read(latest, panel) == store.read(first.receipt, panel)
    assert store.read(latest, version) == files[version]
    assert brief_archive.inspect_slot(lambda path: store.read(latest, path), day) == ([], "")


def test_overlay_batches_removals_in_the_private_index(repo, monkeypatch):
    store = GitBranchStore(repo, "data-plane")
    old = {"old/a": "one", "old/two words": "two", "-old": "three"}
    store.publish({**GENERATION, **old})
    calls = []
    git = store._git

    def track(*args, **kwargs):
        if "--force-remove" in args:
            calls.append(args)
        return git(*args, **kwargs)

    monkeypatch.setattr(store, "_git", track)
    store.publish(GENERATION, overlay=True, remove=(*old, "missing", *GENERATION))
    assert _branch_tree(repo, "data-plane") == GENERATION
    assert len(calls) == 1


def test_advertised_parent_fast_path_and_cold_fallback(repo, monkeypatch):
    store = GitBranchStore(repo, "data-plane")
    options = dict(overlay=True, equivalent=lambda name, before, after: False)
    first = store.publish(GENERATION, **options)
    calls = []
    git = store._git

    def track(*args, **kwargs):
        calls.append(args[0])
        return git(*args, **kwargs)

    monkeypatch.setattr(store, "_git", track)
    result = store.publish(GENERATION, **options)
    assert result.early_equivalent and result.receipt == first.receipt
    assert calls == ["ls-remote", "ls-tree"]
    changed = {**GENERATION, "another": "new"}
    other = GitBranchStore(repo, "data-plane").publish(changed, overlay=True)
    assert store.publish(GENERATION, **options).receipt == other.receipt
    assert store.publish(GENERATION, remove=("another",), **options).changed

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("cat-file", 1)

    monkeypatch.setattr(store, "_git_blobs", timeout)
    calls.clear()
    cold = store.publish(GENERATION, **options)
    assert not cold.changed and not cold.early_equivalent
    assert "fetch" in calls and "write-tree" in calls
