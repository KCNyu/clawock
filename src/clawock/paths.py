"""Paths for the book and its derived data, separate from product source."""
from __future__ import annotations

import os
from pathlib import Path

from clawock.workspace import workspace_root

DEFAULT_WORKSPACE = workspace_root()
_override = os.environ.get("CLAWOCK_DATA_DIR")
DATA_ROOT = Path(_override).expanduser().resolve() if _override else DEFAULT_WORKSPACE


def data_root(workspace: Path | str | None = None) -> Path:
    """Use the configured data root for this process and honor explicit workspaces."""
    if workspace is None:
        return DATA_ROOT
    root = Path(workspace)
    return DATA_ROOT if root == DEFAULT_WORKSPACE else root


def portfolio_path(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "portfolio.json"


def sidecar_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "assets/data"


def snapshots_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "memory/snapshots"


def bars_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "memory/bars"
