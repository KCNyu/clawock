"""Paths for the book and its derived data, separate from product source."""
from __future__ import annotations

import os
from pathlib import Path

from clawock.workspace import workspace_root

def data_root(workspace: Path | str | None = None) -> Path:
    """Use the active desk's data override and honor other explicit workspaces."""
    active = workspace_root()
    root = active if workspace is None else Path(workspace)
    override = os.environ.get("CLAWOCK_DATA_DIR")
    return Path(override).expanduser().resolve() if override and root == active else root


def portfolio_path(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "portfolio.json"


def sidecar_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "assets/data"


def snapshots_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "memory/snapshots"


def bars_dir(workspace: Path | str | None = None) -> Path:
    return data_root(workspace) / "memory/bars"
