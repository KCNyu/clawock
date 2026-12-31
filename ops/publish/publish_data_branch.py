#!/usr/bin/env python3
"""Publish the current dashboard generation to the orphan data branch (#314).

The dashboard outputs are build products: nothing in the live loop reads them
back. They belong on a branch that holds the latest publication state rather
than in source history.

This is the instance wiring, not the mechanism — `clawock.publish.GitBranchStore`
is the mechanism, and its default sibling `FilesystemStore` is what a third party
gets without configuring a remote. What lives here is the choice of *the manifest-listed
files, this branch, this repository*.

Compare against the fetched data-plane parent. A substantive change publishes
the complete captured write set, including its current bookkeeping.

Usage:
  python3 ops/publish/publish_data_branch.py                # publish HEAD-of-worktree
  python3 ops/publish/publish_data_branch.py --branch other --remote origin
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))
from clawock.paths import data_root, portfolio_path, sidecar_dir  # noqa: E402
from clawock.workspace import data_plane_only, workspace_root  # noqa: E402

ROOT = workspace_root(_CHECKOUT)

from clawock.publish import GitBranchStore, GitHubDispatchDeployer, brief_archive  # noqa: E402
from clawock.publish.sidecars import HOST_PUBLIC  # noqa: E402
from clawock.publish.outputs import (  # noqa: E402
    first_paint_value,
    load_contract,
    output_paths,
    serialize_dashboard_payload,
)

# The one place this name is decided. The reader imports it from here rather
# than restating it (`ops/pages/fetch_data_plane.py`), because a rename that
# updated only the writer would serve a stale generation with every gate green.
DATA_BRANCH = "data-plane"

from cron_receipts import HEARTBEATS, LEGACY_RECEIPTS, OUTCOMES  # noqa: E402

BROWSER_PAYLOADS = ("assets/data/dashboard.json", "assets/data/overview.json")
DECISION_MAP = "assets/data/decision_map.json"
BRIEF_PROJECTION = "assets/data/brief_projection.json"

# Files the browser DOES fetch, and the only members of this generation written
# on a different cadence from the rest: the validation ledger (rebuilt daily by
# brief preflight) and nothing else.
#
# It is kept out of `DATA_PLANE_FILES` deliberately. The publisher refuses
# when a required member cannot be read — correct for
# the files that share a tick, fatal for this one. A file that appears weekly, and
# that does not exist after a fresh checkout of the branch, would make every
# 20-minute tick refuse to publish the *entire* dashboard until the next Monday.
# Browser data that arrives on its own schedule is optional by construction: a
# missing one means the panel is absent, not that the generation is malformed.
DATA_PLANE_OPTIONAL = (
    "assets/data/evidence.json",
)

DATA_PLANE_FILES = output_paths(ROOT)

# These are the exact inputs to the public monetary reconciliation. The
# separately audited off-host inputs may belong to an earlier quote refresh.
DASHBOARD_INPUTS = {
    "dashboard-inputs/portfolio.json": "portfolio.json",
    "dashboard-inputs/fx-rates.jsonl": "memory/fx-rates.jsonl",
}

# Failure classes: `note_degradation` keeps one counted row per kind, and the
# row shows the latest reason. Reasons stay short fixed phrases — the incident's
# own text (a sha, a hostname, git's wording) is already on stderr, one line
# above, and this row is published.
PUBLISH_FAILED = "data_plane_publish_failed"


_TIMINGS: dict[str, float] = {}


def _timed(label: str, started: float) -> None:
    _TIMINGS[label] = round(time.monotonic() - started, 3)


def note_failure(kind: str, reason: str) -> None:
    """Record a publisher failure where it can be counted, and never raise.

    The publisher runs every 20 minutes from host cron. Until now a failed tick
    left exactly one undated line in `logs/publish_dashboard.log`
    (`logs/dashboard_build_status.json` is a snapshot: the next tick overwrites
    it, so a failure that repaired itself is gone from every structured
    surface). That is the same state #1146 described for refused bars — "a
    source that fails once a quarter and one that fails every week look
    identical" — and the same answer applies: append it where it accrues a
    count and a first/last timestamp.

    Best-effort by construction. A publisher that crashed while recording that
    it had failed would be strictly worse than one that failed quietly.
    """
    try:
        from clawock.automation import workflow_outcomes

        workflow_outcomes.note_degradation(None, kind, reason)
    except Exception:
        pass


def credential_findings(files: dict[str, str]) -> list[str]:
    """`path: kind` for every credential-shaped value in the generation.

    The generation is pushed to a public branch and never passes
    `safe_push.sh` or CI, the two places the scan otherwise runs (#2335). The
    pre-push hook scans it too; this one also covers a checkout without hooks.
    The value itself is not returned: this goes to a log.
    """
    spec = importlib.util.spec_from_file_location(
        "commit_secret_scan",
        Path(__file__).resolve().parents[1] / "ci" / "commit_secret_scan.py")
    scanner = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = scanner  # its dataclass looks itself up there
    spec.loader.exec_module(scanner)
    return sorted({
        f"{path}: {kind} ({name})"
        for path, text in files.items()
        for line in text.splitlines()
        for kind, name, _value in scanner.scan_line(line)
    })


# Same bot identity the scheduled publisher commits under. Injected per
# invocation by the store (`git -c`), never written to git config — a persistent
# identity would clobber kcn's interactive one.
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

# This instance's site. A third party publishing to a filesystem asks nobody for
# a deploy, which is why `--deploy` is opt-in rather than the default.
REPOSITORY = "KCNyu/clawock"


def generation_label(root: Path) -> str:
    """Describe the generation being published, for the commit subject.

    Falls back to a bare label rather than failing: the branch is state, and the
    payloads carry their own generation IDs, so an unreadable subject line is not
    a reason to withhold a publish.
    """
    try:
        payload = json.loads(
            (sidecar_dir(root) / "dashboard.json").read_text(encoding="utf-8"))
        stamp = payload.get("generated_at")
    except (OSError, ValueError):
        stamp = None
    return f"data: dashboard generation {stamp}" if stamp else "data: dashboard generation"


def _dashboard_content(path, value, contract):
    if path == DECISION_MAP:
        return {key: item for key, item in value.items() if key != "generated_at"}
    projected = first_paint_value(path, value, contract=contract)
    # `age_hours` is already covered by the output contract. Accept the
    # shorter `age` spelling only on clock-derived freshness readings.
    if "workflow_outcomes" in contract["outputs"][path].get("status_fields", ()):
        fx = projected.get("fx", {})
        projected.pop("build_status", None)
        # The scan writers publish their own files, but only a dashboard
        # generation can update the source warnings shown on first paint.
        # Compare the findings without any clocks or unrelated diagnostics.
        files = (value.get("build_status") or {}).get("files") or []
        issues = {
            row["name"]: sorted(row["subsource_issues"])
            for row in files
            if row.get("name") in {"sentiment.json", "influencer_feed.json"}
            and row.get("subsource_issues")
        }
        if issues:
            projected["build_status"] = {"scan_issues": issues}
        if isinstance(fx, dict):
            fx.pop("age", None)
    return projected


def _repairs_browser_size(path, before, after):
    if path not in BROWSER_PAYLOADS:
        return False
    from clawock.publish.artifacts import DASHBOARD_MAX_BYTES, OVERVIEW_MAX_BYTES

    limit = DASHBOARD_MAX_BYTES if path == "assets/data/dashboard.json" else OVERVIEW_MAX_BYTES
    return len(after.encode("utf-8")) < limit <= len(before.encode("utf-8"))


def publication_equivalent(root):
    try:
        contract = load_contract(root)
    except (OSError, ValueError):
        return None

    def equivalent(path, before, after):
        if path not in contract["outputs"] and path != DECISION_MAP:
            return False
        if _repairs_browser_size(path, before, after):
            return False
        try:
            old, new = json.loads(before), json.loads(after)
            if not isinstance(old, dict) or not isinstance(new, dict):
                return False
            return (json.dumps(_dashboard_content(path, old, contract), sort_keys=True, allow_nan=False)
                    == json.dumps(_dashboard_content(path, new, contract), sort_keys=True, allow_nan=False))
        except (AttributeError, KeyError, TypeError, ValueError):
            return False

    return equivalent


def carry_newer_status(store, previous, files):
    """Keep the paired summaries when the fetched parent saw a newer ledger.

    A scheduled build can capture a slot before postflight publishes its
    completion. The captured monetary content still belongs to the candidate.
    A later ledger snapshot (including a newer attempt) wins normally.
    """
    from clawock.publish.artifacts import DASHBOARD_MAX_BYTES, OVERVIEW_MAX_BYTES

    if previous is None:
        return {}
    try:
        old = {name: json.loads(store.read(previous, name)) for name in BROWSER_PAYLOADS}
        new = {name: json.loads(files[name]) for name in BROWSER_PAYLOADS}
        dashboard = BROWSER_PAYLOADS[0]
        def stamp(doc):
            return datetime.fromisoformat(doc["workflow_outcomes"]["source_updated_at"])

        if stamp(old[dashboard]) <= stamp(new[dashboard]):
            return {}
        for name, limit in zip(BROWSER_PAYLOADS, (DASHBOARD_MAX_BYTES, OVERVIEW_MAX_BYTES)):
            for key in ("workflow_outcomes", "cron_schedule"):
                new[name][key] = old[name][key]
            new[name] = serialize_dashboard_payload(new[name])
            if len(new[name].encode("utf-8")) >= limit:
                return {}
        if credential_findings(new):
            return {}
        return new
    except (KeyError, TypeError, ValueError):
        return {}


def _projection_stamp(text):
    try:
        projection = json.loads(text)
        generated = datetime.fromisoformat(projection["generated_at"])
        if generated.utcoffset() is not None:
            return date.fromisoformat(projection["as_of"]), generated
    except (KeyError, TypeError, ValueError):
        pass
    return None


def carry_newer_projection(store, previous, files):
    """Protect the brief producer's sidecar from a delayed dashboard tick."""
    if previous is None or BRIEF_PROJECTION not in files:
        return {}
    published = store.read(previous, BRIEF_PROJECTION)
    parent_stamp = _projection_stamp(published)
    candidate_stamp = _projection_stamp(files[BRIEF_PROJECTION])
    if parent_stamp and (candidate_stamp is None or candidate_stamp < parent_stamp):
        return {BRIEF_PROJECTION: published}
    return {}


def deploy_relevant(store, previous: str | None, files: dict[str, str],
                    root: Path) -> bool:
    """Whether this generation differs from `previous` beyond automation status.

    Every intraday slot published twice: its postflight while the job was
    still running, then the next tick with the job marked finished — a second
    Pages deploy and gate run, minutes later, for a status line (2026-10-28,
    14:37/14:40 and 14:07/14:20). Anything this cannot prove to be status-only
    — no previous generation, an unreadable file, a member added or dropped,
    any other byte — answers True: a missed deploy freezes first paint, an
    extra one only costs a run.
    """
    if previous is None:
        return True
    try:
        contract = load_contract(root)
        # A missing required blob must trigger deployment. Only optional
        # members absent from this generation may legitimately be missing.
        stored = store._git_blobs(previous, list(files))
        for path in DATA_PLANE_OPTIONAL:
            if path not in files:
                stored[path] = store.read(previous, path)
        if any(stored[path] is None for path in files) or any(
                stored.get(path) is not None for path in DATA_PLANE_OPTIONAL
                if path not in files):
            return True
        for path, text in files.items():
            if path in DASHBOARD_INPUTS or text == stored[path]:
                continue
            if (path not in contract["outputs"] and path != DECISION_MAP
                    or _repairs_browser_size(path, stored[path], text)):
                return True
            if _dashboard_content(path, json.loads(text), contract) != \
                    _dashboard_content(path, json.loads(stored[path]), contract):
                return True
        return False
    except Exception:  # no verdict is a deploy
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="workspace holding the outputs to publish")
    parser.add_argument("--repo", type=Path, default=None,
                        help="repository to publish from (default: --root)")
    parser.add_argument("--branch", default=DATA_BRANCH)
    parser.add_argument("--remote", default="origin",
                        help="an ssh URL when a deploy key was selected; "
                             "publish_identity.sh exports the matching GIT_SSH_COMMAND")
    parser.add_argument("--deploy", action="store_true",
                        help="ask GitHub to rebuild the site when this publish "
                             "changed the branch")
    parser.add_argument("--completion-json", help="intraday completion carried by this atomic generation")
    parser.add_argument("--brief", metavar="PATH",
                        help="include the validated public brief in the dashboard generation")
    parser.add_argument("--join-audit", action="store_true",
                        help="carry verified inputs already ready from the concurrent host audit")
    args = parser.parse_args()
    _TIMINGS.clear()
    _started_read = time.monotonic()

    root = Path(args.root)
    files = {}
    for path in DATA_PLANE_FILES:
        try:
            files[path] = (root / path).read_text(encoding="utf-8")
        except OSError as exc:
            # Fail the generation rather than pair new outputs with stale required files.
            print(f"✗ data-plane: cannot read {path}: {exc}", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "an output file could not be read")
            return 1

    try:
        for path in BROWSER_PAYLOADS:
            files[path] = serialize_dashboard_payload(json.loads(files[path]))
    except (TypeError, ValueError) as exc:
        print(f"✗ data-plane: invalid browser payload ({type(exc).__name__})", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "invalid browser payload")
        return 1

    # Same whole-branch rule, opposite consequence, and the difference is the
    # cadence rather than the importance. See DATA_PLANE_OPTIONAL: refusing here
    # would let a file nobody wrote this week block the generation everybody
    # reads. An unreadable-but-present file is still refused, because that is a
    # real defect rather than a schedule.
    for path in DATA_PLANE_OPTIONAL:
        target = (sidecar_dir(root) / path.removeprefix("assets/data/")
                  if path.startswith("assets/data/") else root / path)
        if not target.is_file():
            print(f"· data-plane: {path} not written yet — publishing without it")
            continue
        try:
            files[path] = target.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"✗ data-plane: cannot read {path}: {exc}", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "an output file could not be read")
            return 1

    _timed("read_inputs", _started_read)
    _started_validate = time.monotonic()
    if data_plane_only():
        from clawock.publish.artifacts import validate_dashboard

        try:
            inputs = {
                name: (portfolio_path(root) if source == "portfolio.json" else root / source)
                .read_bytes().decode("utf-8")
                for name, source in DASHBOARD_INPUTS.items()
            }
            # Validate the captured payload and inputs that will be pushed,
            # even if another quote refresh has already replaced the book.
            with TemporaryDirectory(prefix="dashboard-reconciliation-") as directory:
                stage = Path(directory)
                staged = {**inputs, "assets/data/dashboard.json": files["assets/data/dashboard.json"],
                          "assets/data/overview.json": files["assets/data/overview.json"]}
                for name, body in staged.items():
                    (stage / Path(name).name).write_bytes(body.encode("utf-8"))
                validate_dashboard(
                    stage / "dashboard.json",
                    portfolio_path=stage / "portfolio.json",
                    fx_ledger_path=stage / "fx-rates.jsonl",
                    overview_path=stage / "overview.json",
                )
            files.update(inputs)
        except (AssertionError, OSError, ValueError) as exc:
            # Report stable failure types and leave the previous generation live.
            print(f"✗ data-plane: dashboard reconciliation failed ({type(exc).__name__})", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "dashboard reconciliation failed")
            return 1
        try:
            for path in sorted(HOST_PUBLIC):
                target = (sidecar_dir(root) / path.removeprefix("assets/data/")
                  if path.startswith("assets/data/") else root / path)
                if not target.is_file():
                    continue
                if target.is_symlink() or not target.resolve().is_relative_to(
                        sidecar_dir(root).resolve() if path.startswith("assets/data/") else root.resolve()):
                    raise ValueError("host sidecar must resolve inside the workspace")
                files[path] = target.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            print(f"✗ data-plane: cannot read public host sidecars ({type(exc).__name__})",
                  file=sys.stderr)
            note_failure(PUBLISH_FAILED, "the public host sidecars could not be read")
            return 1

    briefs = {}
    if args.brief:
        try:
            briefs = brief_archive.read_brief(root, args.brief, include_plan=data_plane_only())
            if data_plane_only():
                files.update(brief_archive.read_versions(root, args.brief))
        except (OSError, ValueError) as exc:
            print(f"✗ data-plane: cannot read validated brief: {exc}", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "the validated brief could not be read")
            return 1

    if args.completion_json:
        from clawock.automation.publication_completion import include_completion
        try:
            receipts = {
                name: (sidecar_dir(root) / Path(name).name).read_text(encoding="utf-8")
                for name in (HEARTBEATS, OUTCOMES)
            }
            projected = include_completion({**files, **receipts}, json.loads(args.completion_json))
            files.update({name: projected[name] for name in BROWSER_PAYLOADS})
        except (KeyError, OSError, TypeError, ValueError) as exc:
            print(f"✗ data-plane: invalid completion ({type(exc).__name__})", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "invalid generation completion")
            return 1

    _timed("validate", _started_validate)
    _started_scan = time.monotonic()
    try:
        findings = credential_findings({**files, **briefs})
    except Exception as exc:  # no verdict is not a pass
        print(f"✗ data-plane: credential scan did not run: {exc}", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "the credential scan did not run")
        return 5
    _timed("credential_scan", _started_scan)
    if findings:
        print("✗ data-plane: credential-shaped value in the generation, not "
              "published:\n  " + "\n  ".join(findings), file=sys.stderr)
        note_failure(PUBLISH_FAILED, "the credential scan refused the generation")
        return 5

    store = GitBranchStore(
        args.repo or root, args.branch, remote=args.remote,
        author_name=BOT_NAME, author_email=BOT_EMAIL,
    )
    def expand(previous):
        additions = carry_newer_status(store, previous, files)
        projection = carry_newer_projection(store, previous, files)
        if projection:
            print(f"· data-plane: keeping the newer published {BRIEF_PROJECTION}")
            additions.update(projection)
        if briefs:
            additions.update(brief_archive.generation_index(store, previous, briefs))
        return additions

    def join_audit(previous):
        from clawock.publish.audit_batch import pending_audit

        extra = pending_audit(store, data_root(root), previous)
        if extra:
            try:
                if not credential_findings(extra):
                    return extra
            except Exception as exc:
                print(f"data-plane: audit handoff scan failed ({type(exc).__name__})", file=sys.stderr)
        return {}

    _started_store = time.monotonic()
    try:
        result = store.publish(
            {**files, **briefs}, label=generation_label(root), overlay=True,
            remove=(*DATA_PLANE_OPTIONAL, *LEGACY_RECEIPTS),
            expand=expand,
            equivalent=publication_equivalent(root) if not briefs else None,
            join=join_audit if args.join_audit and data_plane_only() else None)
    except subprocess.TimeoutExpired as exc:
        # A timeout is a diagnosis, not a crash. It is a SIBLING of
        # CalledProcessError, so before 2026-09-07 it fell through every handler
        # here and reached the caller as a raw traceback — the shape all 12 of
        # that day's publish failures took in logs/publish_dashboard.log.
        print(f"✗ data-plane: {' '.join(map(str, exc.cmd))!r} exceeded "
              f"{exc.timeout:g}s — the remote hung, the generation was not "
              f"published", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "the remote hung past the git call timeout")
        return 1
    except subprocess.CalledProcessError as exc:
        # Hooks commonly explain a refusal on stdout while git writes only its
        # generic final line to stderr. Keeping just stderr hid the actual
        # COST_BASIS gate behind "failed to push some refs" for an entire US
        # session (#370). Preserve both streams; callers can still bound how
        # much they persist, but the useful end must reach them first.
        detail = "\n".join(
            part.strip() for part in (exc.stdout, exc.stderr) if part and part.strip()
        ) or str(exc)
        print(f"✗ data-plane: git failed:\n{detail}", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "git refused the publish")
        return 1
    except ValueError as exc:
        print(f"✗ data-plane: {exc}", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "the generation was rejected before publishing")
        return 1
    _timed("store_publish", _started_store)
    reason = ("early_equivalent" if getattr(result, "early_equivalent", False)
              else "changed" if result.changed else "equivalent_after_fetch")
    print(f"data-plane: publication={reason}", file=sys.stderr)
    if not result.changed and not briefs:
        print(f"· data-plane: {args.remote}/{args.branch} already holds this "
              f"generation ({result.receipt[:12]}, including bookkeeping-only differences)")
    else:
        print(f"✓ data-plane: published {len(files)} outputs as "
              f"{result.receipt[:12]} → {args.remote} {args.branch}")

    if not args.deploy:
        return 0
    _started_deploy = time.monotonic()
    needs_deploy = bool(briefs) or (result.changed and
                                    deploy_relevant(store, result.previous, {
                                        **files, **carry_newer_projection(store, result.previous, files),
                                    }, root))
    _timed("deploy_prepare", _started_deploy)
    if result.changed and not needs_deploy:
        print(f"· data-plane: {result.receipt[:12]} differs from "
              f"{(result.previous or '')[:12]} only in automation status — "
              f"pages polls read it from the branch; no site deploy requested")
    try:
        # Persist the intent before contacting GitHub. One marker per receipt
        # lets a concurrent publish keep an intent registered after this attempt
        # snapshots the pending set. Pages always reads the latest branch tip.
        target = hashlib.sha256(json.dumps([args.branch, args.remote]).encode()).hexdigest()
        pending = root / "logs" / "data-plane-deploy-pending" / target
        if needs_deploy:
            pending.mkdir(parents=True, exist_ok=True)
            (pending / result.receipt).touch()
        requests = list(pending.iterdir()) if pending.is_dir() else []
        if not requests:
            return 0
        _started_request = time.monotonic()
        receipt = GitHubDispatchDeployer(REPOSITORY).request(
            reason=f"data-plane {result.receipt[:12]}")
        _timed("deploy_request", _started_request)
        for request in requests:
            request.unlink(missing_ok=True)
    except (subprocess.SubprocessError, OSError) as exc:
        # SubprocessError, not CalledProcessError: the request's own 120s
        # timeout raises TimeoutExpired, a sibling, and escaping here skipped
        # the record below (#1929).
        # Loud, and non-zero. A generation that reached the branch but never
        # reached the site is the failure this whole seam exists to make
        # visible: nothing else in the system notices a site frozen on an old
        # generation.
        detail = getattr(exc, "stderr", "") or exc
        print(f"✗ data-plane: published, but the site deploy was not requested: "
              f"{detail}", file=sys.stderr)
        # The next tick retries the pending request even if the branch already
        # holds the generation.
        note_failure("data_plane_deploy_not_requested",
                     "published to the branch, the site deploy was refused")
        return 1
    print(f"✓ data-plane: requested {receipt}")
    return 0


if __name__ == "__main__":
    _start = time.monotonic()
    _code = main()
    _timed("total", _start)
    print(f"data-plane: timestamp={int(time.time())} exit={_code}", file=sys.stderr)
    print("publish_data_branch timings_s: "
          + json.dumps(_TIMINGS, sort_keys=True), file=sys.stderr)
    raise SystemExit(_code)
