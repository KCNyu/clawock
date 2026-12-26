"""Sync the existing public ClawHub catalog from a release checkout."""
import json
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib

from .release_notes import changelog_section

# Only these reviewed example directories may be uploaded.
DECISION = "clawock-investment-decision"
SKILLS = (
    "clawock", DECISION, "clawock-us-stock-analysis", "clawock-hk-stock-analysis",
    "clawock-portfolio-risk-review", "clawock-portfolio-swarm-review",
    "clawock-earnings-review", "clawock-entry-gate", "clawock-daily-brief",
    "clawock-strategy-lab", "clawock-agent-workbench",
)


def folder(slug):
    examples = Path(__file__).resolve().parents[2] / "examples"
    return examples / "openclaw" if slug == DECISION else examples / "openclaw-skills" / slug


def cli(*args):
    # Keep CLI diagnostics (including possible authentication errors) out of logs.
    env = dict(os.environ, NODE_OPTIONS=f"--import={Path(__file__).with_name('clawhub_config.mjs').as_uri()}")
    result = subprocess.run(
        ["clawhub", "--registry", "https://clawhub.ai", *args],
        env=env, capture_output=True, text=True, timeout=90,
    )
    if result.returncode:
        raise RuntimeError(f"{args[0]} exited {result.returncode}")
    return result.stdout.strip()


def version_key(value):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("expected stable X.Y.Z")
    return tuple(map(int, value.split(".")))


def sync(slug, version, notes, preview):
    try:
        data = json.loads(cli("inspect", slug, "--json"))
    except (RuntimeError, subprocess.TimeoutExpired):
        time.sleep(10)
        data = json.loads(cli("inspect", slug, "--json"))
    skill = data["skill"]
    latest = data["latestVersion"]["version"]
    tags = skill["tags"]
    if (skill["slug"] != slug or data["owner"]["handle"].lower() != "kcnyu"
            or not skill["displayName"] or tags.get("latest") != latest):
        raise ValueError("unexpected catalog identity or latest tag")
    if not preview:
        if latest == version:
            return "already published"
        if version_key(latest) >= version_key(version):
            raise ValueError("refusing rollback")
    # Preserve the live display name and moving tags, leaving older aliases pinned.
    moving = ",".join(sorted(tag for tag, target in tags.items() if target == latest))
    result = json.loads(cli(
        "publish", str(folder(slug)), "--slug", slug, "--name", skill["displayName"],
        "--version", version, "--tags", moving, "--changelog", notes, "--json",
        *(["--dry-run"] if preview else []),
    ))
    accepted = {"would-publish"} if preview else {"submitted", "published", "pending-publication"}
    if (not result["ok"] or result["slug"] != slug or result["version"] != version
            or result["status"] not in accepted):
        raise ValueError("unexpected publish receipt")
    return result["status"]


def main():
    if not os.getenv("CLAWHUB_TOKEN"):
        raise SystemExit("Missing CLAWHUB_TOKEN repository secret")
    selected = os.getenv("CLAWHUB_SLUG")
    if selected and selected not in SKILLS:
        raise SystemExit("Unknown public skill")
    version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    version_key(version)
    preview = os.getenv("CLAWHUB_MODE") == "preview"
    if not preview and os.environ["GITHUB_REF"] != f"refs/tags/v{version}":
        raise SystemExit("Expected the matching release tag")
    notes = changelog_section(Path("CHANGELOG.md").read_text(), version)
    if cli("whoami").lower() != "kcnyu":
        raise SystemExit("Unexpected ClawHub publisher")
    failed = False
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        for slug in ([selected] if selected else SKILLS):
            try:
                status = sync(slug, version, notes, preview)
            except (RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
                status = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                status = f"failed ({status})"
                failed = True
            line = f"- {slug}@{version} — {status}"
            print(line, flush=True)
            print(line, file=summary, flush=True)
            time.sleep(2)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
