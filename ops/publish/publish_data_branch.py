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
import math
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

_CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CHECKOUT))
sys.path.insert(0, str(_CHECKOUT / "src"))
from clawock.paths import portfolio_path, sidecar_dir  # noqa: E402
from clawock.workspace import data_plane_only, workspace_root  # noqa: E402

ROOT = workspace_root(_CHECKOUT)

from clawock.publish import GitBranchStore, GitHubDispatchDeployer, brief_archive  # noqa: E402
from clawock.publish.sidecars import HOST_PUBLIC, published_brief_version  # noqa: E402
from clawock.publish.outputs import (  # noqa: E402
    first_paint_value,
    load_contract,
    output_paths,
)

# The one place this name is decided. The reader imports it from here rather
# than restating it (`ops/pages/fetch_data_plane.py`), because a rename that
# updated only the writer would serve a stale generation with every gate green.
DATA_BRANCH = "data-plane"

# The required generation is the declared dashboard outputs plus these two,
# written by the same tick and published with them (#325). Neither is fetched
# by the browser. `workflow-outcomes.json` reaches the page because
# `build_dashboard` folds it into the payload; `cron-heartbeats.json` is not
# embedded anywhere — its one reader is `cron-health.yml`, which fetches the
# generation off the data branch and passes the file to the health check.
DATA_PLANE_EXTRA = (
    "assets/data/cron-heartbeats.json",
    "assets/data/workflow-outcomes.json",
)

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

DATA_PLANE_FILES = output_paths(ROOT) + DATA_PLANE_EXTRA

# These are the exact inputs to the public monetary reconciliation. The
# separately audited off-host inputs may belong to an earlier quote refresh.
DASHBOARD_INPUTS = {
    "dashboard-inputs/portfolio.json": "portfolio.json",
    "dashboard-inputs/fx-rates.jsonl": "memory/fx-rates.jsonl",
}

# Members that only ever report the automation's own state. Nothing on the
# first paint reads them and the artifact gate validates neither, so a
# generation that moved only these (and the outputs' `status_fields`) is
# published to the branch — where `cron-health.yml` and every page poll read
# it — without asking for a Pages deploy and a gate run.
STATUS_ONLY_FILES = (*DATA_PLANE_EXTRA, "logs/dashboard_build_status.json", *DASHBOARD_INPUTS)
STATUS_CLOCKS = {
    DATA_PLANE_EXTRA[0]: ("updated_at", "events"),
    DATA_PLANE_EXTRA[1]: ("updated_at", "records"),
    "logs/dashboard_build_status.json": ("checked_at", None),
}

# These are derived from the 36-hour summary or its capped display lists.
# The full records (and their stage evidence) are compared in the sidecar.
WORKFLOW_ROLLUP_FIELDS = (
    "counts", "fallback_only", "raw_error_but_product_usable",
    "wechat_dropped_telegram_covered", "wechat_dropped_slots", "degraded_slots",
    "product_evidence", "recent", "no_record_slots", "stages_source",
)

BUILD_DURATION_FIELDS = (
    "prepare_inputs", "fetch_data_plane", "workflow_outcomes", "dashboard_build",
    "decision_map", "publish_generation",
)

# Failure classes: `note_degradation` keeps one counted row per kind, and the
# row shows the latest reason. Reasons stay short fixed phrases — the incident's
# own text (a sha, a hostname, git's wording) is already on stderr, one line
# above, and this row is published.
PUBLISH_FAILED = "data_plane_publish_failed"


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
    projected = first_paint_value(path, value, contract=contract)
    # `age_hours` is already covered by the output contract. Accept the
    # shorter `age` spelling only on clock-derived freshness readings.
    if "workflow_outcomes" in contract["outputs"][path].get("status_fields", ()):
        fx = projected.get("fx", {})
        health = projected.get("build_status", {})
        rows = health.get("files", []) if isinstance(health, dict) else []
        if isinstance(fx, dict):
            fx.pop("age", None)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    row.pop("age", None)
    return projected


def publication_value(path, value, contract):
    """Compare content and keep the original write set available for publication."""
    if path in contract["outputs"]:
        projected = _dashboard_content(path, value, contract)
        status_fields = contract["outputs"][path].get("status_fields", ())
        if "workflow_outcomes" in status_fields and "workflow_outcomes" in value:
            workflow = value["workflow_outcomes"]
            if isinstance(workflow, dict):
                workflow = {key: item for key, item in workflow.items()
                            if key not in WORKFLOW_ROLLUP_FIELDS and key != "generated_at"}
                if type(workflow.get("due_no_record")) is int:
                    # Preserve the distinction between a measured and unavailable count.
                    workflow["due_no_record"] = "measured"
            projected["workflow_outcomes"] = workflow
        if "cron_schedule" in status_fields and "cron_schedule" in value:
            # Calendar cells are derived from the clock and the same outcome
            # ledger. Preserve whether the projection was available.
            projected["cron_schedule"] = value["cron_schedule"] is not None
        return projected
    clock, rows = STATUS_CLOCKS[path]
    value.pop(clock, None)
    if path == "logs/dashboard_build_status.json" and value.get("ok") is True:
        timings = value.get("timings_s")
        if isinstance(timings, dict):
            # Durations measure the run. Keep flags and diagnostic text.
            for key in BUILD_DURATION_FIELDS:
                seconds = timings.get(key)
                if type(seconds) is int or (type(seconds) is float and math.isfinite(seconds)):
                    timings.pop(key)
    if rows is not None:
        for row in value.get(rows, []):
            row.pop(clock, None)
            if rows == "records":
                for stage in row.get("stages", {}).values():
                    stage.pop(clock, None)
    return value


def _repairs_browser_size(path, before, after):
    if path not in {"assets/data/dashboard.json", "assets/data/overview.json"}:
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
        if path not in contract["outputs"] and path not in STATUS_CLOCKS:
            return False
        if _repairs_browser_size(path, before, after):
            return False
        try:
            old, new = json.loads(before), json.loads(after)
            if not isinstance(old, dict) or not isinstance(new, dict):
                return False
            return (json.dumps(publication_value(path, old, contract), sort_keys=True, allow_nan=False)
                    == json.dumps(publication_value(path, new, contract), sort_keys=True, allow_nan=False))
        except (AttributeError, TypeError, ValueError):
            return False

    return equivalent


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
        stored = {path: store.read(previous, path)
                  for path in set(files) | set(DATA_PLANE_OPTIONAL)}
        if any(stored[path] is None for path in files) or any(
                stored.get(path) is not None for path in DATA_PLANE_OPTIONAL
                if path not in files):
            return True
        for path, text in files.items():
            if path in STATUS_ONLY_FILES or text == stored[path]:
                continue
            if path not in contract["outputs"] or _repairs_browser_size(path, stored[path], text):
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
    args = parser.parse_args()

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
            briefs = brief_archive.read_brief(root, args.brief)
            if data_plane_only() and Path(args.brief).name.endswith("-pre-open.md"):
                day = Path(args.brief).name.removesuffix("-pre-open.md")
                for version in sorted((root / "memory/brief-versions" / day).glob("*")):
                    name = version.relative_to(root).as_posix()
                    if (published_brief_version(name) and version.is_file()
                            and version.resolve().is_relative_to(root.resolve())
                            and not version.is_symlink()):
                        files[name] = version.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            print(f"✗ data-plane: cannot read validated brief: {exc}", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "the validated brief could not be read")
            return 1

    if args.completion_json:
        from clawock.automation.publication_completion import include_completion
        try:
            files = include_completion(files, json.loads(args.completion_json))
        except (KeyError, TypeError, ValueError) as exc:
            print(f"✗ data-plane: invalid completion ({type(exc).__name__})", file=sys.stderr)
            note_failure(PUBLISH_FAILED, "invalid generation completion")
            return 1

    try:
        findings = credential_findings({**files, **briefs})
    except Exception as exc:  # no verdict is not a pass
        print(f"✗ data-plane: credential scan did not run: {exc}", file=sys.stderr)
        note_failure(PUBLISH_FAILED, "the credential scan did not run")
        return 5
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
        # A scheduled writer can build on an unfinished slot while postflight
        # is pushing that slot's completion. Reconcile against this attempt's
        # actual parent before comparing or publishing any of the outputs.
        additions = {}
        if previous is not None:
            from clawock.automation.publication_completion import HEARTBEATS, carry_published_completion
            reconciled = carry_published_completion(
                files, lambda: store.read(previous, HEARTBEATS))
            additions.update({path: body for path, body in reconciled.items() if files[path] != body})
        if briefs:
            additions.update(brief_archive.generation_index(store, previous, briefs))
        return additions

    from receipt_policy import archive_receipt_details, defer_receipt_details

    def defer(previous, writes):
        return defer_receipt_details(
            store, previous, writes,
            content_changed=lambda: deploy_relevant(store, previous, writes, root)) and archive_receipt_details(root, writes)

    try:
        result = store.publish(
            {**files, **briefs}, label=generation_label(root), overlay=True,
            remove=DATA_PLANE_OPTIONAL, expand=expand,
            equivalent=publication_equivalent(root) if not briefs else None,
            defer=defer if not briefs else None)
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
    if result.deferred:
        print(f"· data-plane: batched receipt details behind {result.receipt[:12]}; "
              "health and delivery evidence unchanged (flush due after 2h)")
    elif not result.changed and not briefs:
        print(f"· data-plane: {args.remote}/{args.branch} already holds this "
              f"generation ({result.receipt[:12]}, including bookkeeping-only differences)")
    else:
        print(f"✓ data-plane: published {len(files)} outputs as "
              f"{result.receipt[:12]} → {args.remote} {args.branch}")

    if not args.deploy:
        return 0
    needs_deploy = bool(briefs) or (result.changed and
                                    deploy_relevant(store, result.previous, files, root))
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
        receipt = GitHubDispatchDeployer(REPOSITORY).request(
            reason=f"data-plane {result.receipt[:12]}")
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
    raise SystemExit(main())
