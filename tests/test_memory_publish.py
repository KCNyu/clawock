"""The local MEMORY.md projection preserves store selection, order and bytes."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
PUBLISH = ROOT / "ops/host/shared-memory/scripts/publish.py"


def load_publish():
    loader = importlib.machinery.SourceFileLoader("publish_projection", str(PUBLISH))
    spec = importlib.util.spec_from_loader("publish_projection", loader)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode, before = True, sys.dont_write_bytecode
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def topic(slug, body, *, publish="public", order="1", separator="false"):
    return f"""---
name: {slug}
description: "{slug} hook"
metadata:
  type: feedback
  scope: engineering
  updated: 2026-11-08
  salience: normal
  status: verified
  publish: {publish}
  agent: test
  order: {order}
  separator: {separator}
---

{body.rstrip()}
"""


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    (root / "feedback-one.md").write_text(topic("feedback-one", "## One\n\npublic rule"))
    (root / "feedback-two.md").write_text(topic("feedback-two", "## Two\n\nthe second public rule", order="2"))
    (root / "project-private.md").write_text(
        topic("project-private", "## Private\n\nnever leaves the machine", publish="private", order="3"))
    return root


def test_only_public_topics_reach_the_projection(store):
    publish = load_publish()
    topics = publish.load_public_topics(store)
    text = publish.render(topics)
    assert "public rule" in text and "the second public rule" in text
    assert "never leaves the machine" not in text
    assert [topic["slug"] for topic in topics] == ["feedback-one", "feedback-two"]
    assert "## Private" not in text


def test_projection_is_idempotent_and_byte_stable(store, tmp_path):
    publish = load_publish()
    text = publish.render(publish.load_public_topics(store))
    manifest = publish.build_manifest(text, publish.load_public_topics(store))
    assert publish.render(publish.load_public_topics(store)) == text
    assert publish.build_manifest(text, publish.load_public_topics(store)) == manifest
    assert publish.validate(text, manifest) == []
    assert publish.sha256(text) == publish.sha256(text)


def test_a_private_topic_cannot_be_published_by_omitting_its_order(store):
    publish = load_publish()
    (store / "feedback-private-no-order.md").write_text(
        topic("feedback-private-no-order", "## X\n\nbody", publish="private", order=""))
    # Private topics are simply not selected; a public one without an order is an error.
    assert "feedback-private-no-order" not in [t["slug"] for t in publish.load_public_topics(store)]
    (store / "feedback-public-no-order.md").write_text(
        topic("feedback-public-no-order", "## Y\n\nbody", order=""))
    with pytest.raises(publish.ProjectionError, match="metadata.order"):
        publish.load_public_topics(store)


def test_public_orders_must_be_contiguous(store):
    publish = load_publish()
    (store / "feedback-one.md").write_text(topic("feedback-one", "## One\n\npublic rule", order="1"))
    (store / "feedback-two.md").write_text(topic("feedback-two", "## Two\n\nsecond", order="3"))
    with pytest.raises(publish.ProjectionError, match="contiguous"):
        publish.load_public_topics(store)


def test_manifest_rejects_an_edited_private_or_extra_line(store):
    publish = load_publish()
    topics = publish.load_public_topics(store)
    text = publish.render(topics)
    manifest = publish.build_manifest(text, topics)
    assert publish.validate(text, manifest) == []
    assert publish.validate(text.replace("public rule", "changed rule"), manifest)
    assert publish.validate(text + "a private line\n", manifest)
    bad = json.loads(json.dumps(manifest))
    bad["sections"][0]["publish"] = "private"
    assert any("not publish: public" in error for error in publish.validate(text, bad))


def test_generated_files_match_the_store_and_are_local(store, tmp_path):
    publish = load_publish()
    manifest_path = tmp_path / publish.MANIFEST_REL
    assert publish.write(tmp_path, store, manifest_path) == 0
    assert publish.check(tmp_path, store, manifest_path) == 0
    expected = publish.render(publish.load_public_topics(store)).encode()
    assert (tmp_path / "MEMORY.md").read_bytes() == expected
    assert manifest_path.stat().st_mode & 0o077 == 0


def test_a_public_section_that_transcribes_a_private_body_is_rejected(store, tmp_path):
    publish = load_publish()
    private_line = "The private entry rule says never publish this sentence verbatim."
    (store / "project-private.md").write_text(
        topic("project-private", f"## Private\n\n{private_line}", publish="private"))
    (store / "feedback-one.md").write_text(
        topic("feedback-one", f"## One\n\n{private_line}"))
    with pytest.raises(publish.provenance.ProvenanceError, match="copies a private topic body"):
        publish.write(tmp_path, store, tmp_path / "manifest.json")
    assert not (tmp_path / "MEMORY.md").exists()


def test_the_source_guard_accepts_paraphrase_and_runtime_data_but_not_a_copy(store):
    publish = load_publish()
    private_line = "The private entry rule says never publish this sentence verbatim."
    (store / "project-private.md").write_text(
        topic("project-private", f"## Private\n\n{private_line}", publish="private"))
    publish.provenance.assert_public_sources(
        "brief", "The private entry rule says this sentence is not for publication.", store)
    publish.provenance.assert_public_sources(
        "brief", private_line, store, allowed_texts=["portfolio: " + private_line])
    with pytest.raises(publish.provenance.ProvenanceError, match="project-private"):
        publish.provenance.assert_public_sources("brief", f"prefix\n{private_line}\n", store)


@pytest.mark.parametrize('damage', ['missing-scope', 'invalid-status', 'stale'])
def test_public_projection_refuses_invalid_source_schema(store, tmp_path, damage):
    path = store / 'feedback-one.md'
    text = path.read_text()
    if damage == 'missing-scope':
        text = text.replace('  scope: engineering\n', '')
    else:
        text = text.replace('status: verified', 'status: ' + ('stale' if damage == 'stale' else 'typo'))
    path.write_text(text)
    publish = load_publish()
    target = tmp_path / 'projection'
    target.mkdir()
    (target / 'MEMORY.md').write_text('previous projection')
    with pytest.raises(publish.ProjectionError):
        publish.write(target, store, target / 'manifest.json')
    assert (target / 'MEMORY.md').read_text() == 'previous projection'
    assert not (target / 'manifest.json').exists()


@pytest.mark.parametrize('failure', ['manifest-replace', 'post-check', 'locked'])
def test_projection_failure_preserves_the_previous_pair(store, tmp_path, monkeypatch, failure):
    import fcntl

    publish = load_publish()
    repo = tmp_path / 'repo'
    repo.mkdir()
    manifest = repo / 'manifest.json'
    memory = repo / 'MEMORY.md'
    memory.write_bytes(b'previous memory\n')
    manifest.write_bytes(b'previous manifest\n')
    before = (memory.read_bytes(), manifest.read_bytes())
    real_replace = publish.os.replace
    if failure == 'manifest-replace':
        failed = False

        def fail_once(src, dst):
            nonlocal failed
            if Path(dst) == manifest and not failed:
                failed = True
                raise OSError('simulated manifest replacement failure')
            return real_replace(src, dst)

        monkeypatch.setattr(publish.os, 'replace', fail_once)
    elif failure == 'post-check':
        monkeypatch.setattr(publish, 'check', lambda *args: 1)
    lock_dir = repo / 'memory/.dreams'
    lock_dir.mkdir(parents=True)
    with (lock_dir / 'projection.lock').open('a') as lock:
        if failure == 'locked':
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = publish.write(repo, store, manifest)
        except (publish.ProjectionError, OSError):
            result = 1
        assert result != 0, 'generation failure or concurrent publisher must fail closed'
        assert (memory.read_bytes(), manifest.read_bytes()) == before


@pytest.mark.parametrize("separator", [
    "|---|---|---|---|---|---|",  # 25 chars: the original false positive
    "| :--- | ---: | :---: | " + "-" * 60 + " |",
    ":--- | ---: | :---: | " + "-" * 60,
    "|" + "-" * 60 + "|",
])
def test_table_delimiters_are_not_private_body_units(store, separator):
    guard = load_publish().provenance
    (store / "project-private.md").write_text(
        topic("project-private", separator + "\n" + separator, publish="private"))
    assert guard.find_copies(separator + "\n" + separator, store) == []


@pytest.mark.parametrize("private", [
    "| Internal heading with private meaning | Other column |",
    "| Private account instructions must stay on this machine | withheld |",
    "|---|---|---|secret|---|---|",
    "|---|---|---|---|---|---| trailing private explanation",
    "Sensitive internal instructions kept in a private engineering note.",
    "------------------------------",  # not a table delimiter
    "a" * 24,  # retain the exact line-length boundary
    "| short private header |\n|---|---|---|---|---|---|\n| short private cell |",
    "short private words\nmore private words\nadditional private words",
])
def test_table_delimiter_filter_keeps_real_private_units_blocked(store, private):
    guard = load_publish().provenance
    separator = "|---|---|---|---|---|---|"
    (store / "project-private.md").write_text(topic(
        "project-private", separator + "\n" + private, publish="private"))
    # Copy the content without its delimiter as well as with it: neither may pass.
    for artifact in (private, separator + "\n" + private):
        with pytest.raises(guard.ProvenanceError, match="project-private"):
            guard.assert_public_sources("brief", artifact, store)


def test_superseded_public_topic_retains_storage_order_but_leaves_view(store):
    publish = load_publish()
    old = store / "feedback-one.md"
    replacement_sha = publish.sha256((store / "feedback-two.md").read_text())
    old.write_text(old.read_text().replace(
        "  status: verified", f"  status: superseded\n  superseded_by: feedback-two\n"
        f"  replacement_sha256: {replacement_sha}"))
    projected = publish.load_public_topics(store)
    assert [item["slug"] for item in projected] == ["feedback-two"]
    assert projected[0]["order"] == 1
    assert publish.load_public_topics(store, include_superseded=True)[1]["order"] == 2


def test_topic_layout_merges_promotion_sources_and_excludes_history(tmp_path):
    store = tmp_path / "store"
    folder = store / "topics" / "feedback"
    folder.mkdir(parents=True)
    receipt = "memory:memory/2026-01-01.md:1:1"
    (folder / "feedback-one.md").write_text(topic(
        "feedback-one",
        f"## Early\n\n<!-- openclaw-memory-promotion:{receipt} -->\n- Same rule.\n"
        "- Source: memory/2026-01-01.md:1-1 (reviewed 2026-01-01; SHA256 " + "a" * 64 + ")"
    ))
    (folder / "feedback-two.md").write_text(topic(
        "feedback-two", "## Latest\n\nSame rule\n\n<!-- memory-intake:abc -->", order="2"))
    (folder / "feedback-historical.md").write_text(topic(
        "feedback-historical", "## Past\n\nA historical rule", order="3"
    ).replace("  separator: false\n", "  separator: false\nstatus: historical\n"))
    publish = load_publish()
    topics = publish.load_public_topics(store)
    text = publish.render(topics)
    manifest = publish.build_manifest(text, topics)
    assert [row["slug"] for row in topics] == ["feedback-two"]
    assert [line for line in text.splitlines() if line.startswith("## ")] == ["## 运维"]
    assert "\n### 其他运维\n" in text
    assert "Latest" not in text and "Early" not in text
    assert "\n- Source:" not in text and "A historical rule" not in text
    assert sum(line.startswith("# ") for line in text.splitlines()) == 1
    assert "<!-- memory-source " not in text
    section = manifest["sections"][0]
    assert section["sources"] == ["feedback-one", "feedback-two"]
    assert [row["ref"] for row in section["receipts"]] == [receipt, "abc"]
    assert section["receipts"][0]["sha256"] == "a" * 64
    assert publish.validate(text, manifest) == []


def test_projection_groups_new_records_and_keeps_fenced_examples(tmp_path):
    publish = load_publish()
    folder = tmp_path / "topics" / "feedback"
    folder.mkdir(parents=True)
    category = "  projection_category: rules\n  projection_subject: 数据校验\n"
    first = topic("feedback-one", "# A long conclusion\n\nCheck input.\n\n"
                  "```markdown\n# Example\n<!-- memory-source example -->\n```")
    second = topic("feedback-two", "# Another conclusion\n\nCheck output.\n\n"
                   "<!-- memory-intake:abc -->", order="2")
    for slug, content in (("feedback-one", first), ("feedback-two", second)):
        (folder / f"{slug}.md").write_text(content.replace("  separator: false\n", f"  separator: false\n{category}"))
    (folder / "feedback-three.md").write_text(topic(
        "feedback-three", "# A new intake conclusion\n\nRun the audit.", order="3"))

    topics = publish.load_public_topics(tmp_path)
    text = publish.render(topics)
    manifest = publish.build_manifest(text, topics)
    assert [line for line in text.splitlines() if line.startswith("## ")] == ["## 规则", "## 运维"]
    assert text.count("### 数据校验\n") == 1
    assert "Check input." in text and "Check output." in text
    assert "```markdown\n# Example\n<!-- memory-source example -->\n```" in text
    assert "<!-- memory-source {" not in text
    assert "### 其他运维\n\n- Run the audit." in text
    assert "A new intake conclusion" not in text
    data_section = manifest["sections"][0]
    assert data_section["sources"] == ["feedback-one", "feedback-two"]
    assert [row["ref"] for row in data_section["receipts"]] == ["abc"]
    assert publish.validate(text, manifest) == []

    path = folder / "feedback-two.md"
    path.write_text(path.read_text().replace("projection_category: rules", "projection_category: preferences"))
    with pytest.raises(publish.ProjectionError, match="more than one projection category"):
        publish.render(publish.load_public_topics(tmp_path))


def test_manifest_byte_count_is_verified_independently(store):
    publish = load_publish()
    topics = publish.load_public_topics(store)
    text = publish.render(topics)
    manifest = publish.build_manifest(text, topics)
    manifest['bytes'] += 1
    assert 'MEMORY.md byte count does not match the manifest' in publish.validate(text, manifest)


def test_desk_summary_binds_source_preserves_receipts_and_rejects_drift(tmp_path):
    publish = load_publish()
    store = tmp_path / "store"
    folder = store / "topics" / "feedback"
    folder.mkdir(parents=True)
    path = folder / "feedback-one.md"
    source = topic("feedback-one", "# Rule\n\nFull evidence.\n\n<!-- memory-intake:abc -->")
    path.write_text(source)
    digest = publish.sha256(publish.load_public_topics(store)[0]["body"])
    edited = source.replace("  order:", f"  projection_summary: 查输入。核结果。\n"
                            f"  projection_sha256: {digest}\n  order:")
    path.write_text(edited)
    repo = tmp_path / "repo"
    manifest = repo / publish.MANIFEST_REL
    assert publish.write(repo, store, manifest) == 0
    text = (repo / "MEMORY.md").read_text()
    assert "- 查输入。\n- 核结果。" in text and "Full evidence" not in text
    assert json.loads(manifest.read_text())["sections"][0]["receipts"][0]["ref"] == "abc"
    for broken in (edited.replace("Full", "Changed"), edited.replace("查输入", "<!-- note -->")):
        path.write_text(broken)
        with pytest.raises(publish.ProjectionError):
            publish.write(repo, store, manifest)
        assert (repo / "MEMORY.md").read_text() == text
    path.write_text(edited.replace("publish: public", "publish: private"))
    assert publish.check(repo, store, manifest) != 0


def test_large_evidence_needs_bound_projection_summary():
    mod = load_publish()
    body = "证据" * 420
    row = {"slug": "feedback-large", "body": body}
    with pytest.raises(mod.ProjectionError, match="1024"):
        mod._desk_rules(row, body)
    row.update(projection_summary="仅投影复核过的结论。", projection_sha256=mod.sha256(body))
    assert mod._desk_rules(row, body) == "- 仅投影复核过的结论。"


def test_candidate_redirect_and_retirement(tmp_path):
    load_publish()
    import candidate_pool as pool
    root = tmp_path / "topics/feedback"
    root.mkdir(parents=True)
    target = root / "feedback-next.md"
    target.write_text(topic("feedback-next", "# Next").replace(
        "name: feedback-next", 'name: feedback-next\naliases: ["feedback-old"]'))
    with pool.open_candidate(tmp_path, "rule") as row:
        row["result"] = {"outlet": "private", "topic": "feedback-old"}
    assert pool.reconcile_topics(tmp_path) == 1
    with pool.open_candidate(tmp_path, "rule") as row:
        assert row["result"]["topic"] == "feedback-next"
    target.unlink()
    assert pool.reconcile_topics(tmp_path) == 1
    assert pool.reconcile_topics(tmp_path) == 0
    with pool.open_candidate(tmp_path, "rule") as row:
        assert row["result"]["outlet"] == "archive"


def test_generated_long_conclusion_stays_private(tmp_path):
    load_publish()
    import candidate_pool as pool
    options = dict(source="ranking", grade="A", wanted="public", bindings=[], workspace=tmp_path)
    assert pool.outlet("复核结论", **options) == "public"
    assert pool.outlet("复核结论" * 80, **options) == "private"
