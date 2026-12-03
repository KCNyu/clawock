"""Recompute every derived money field, then run the integrity gate.

This is the single command to run after editing trades, cash adjustments, or
broker-truth leaves in ``portfolio.json``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from clawock.paths import portfolio_path as book_path
from clawock.portfolio import aggregates, cash, integrity, realized
from clawock.workspace import workspace_root


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='clawock reconcile', description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--path", type=Path)
    args = parser.parse_args(argv)

    workspace = workspace_root()
    portfolio = args.path or book_path(workspace)
    derivation_policy = workspace / "config" / "portfolio-derivations.json"

    # Validate calculation inputs before any of the three writers touches the book.
    # Quoted fill numbers also crash the realized arithmetic (#2186).
    snapshot = portfolio.read_bytes() if args.dry_run else None
    initial = integrity.check(portfolio, document=json.loads(snapshot) if snapshot is not None else None)
    malformed = [f for f in initial['findings']
                 if f['code'] in {'NUMERIC_INVALID', 'TRADE_NUMERIC_INVALID', 'CASH_INPUT_INVALID'}]
    if malformed:
        for f in malformed:
            print(f"🔴 {f['code']} [{f.get('region') or '-'}] {f['msg']}")
        print("\n账本计算输入无效，先修正再重算 → ❌ 未重算")
        return 2

    if snapshot is not None:
        with TemporaryDirectory(prefix="clawock-reconcile-") as directory:
            projected = Path(directory) / portfolio.name
            projected.write_bytes(snapshot)
            status = _recompute(projected, derivation_policy)
            if status:
                return status
            document = json.loads(projected.read_text())
            print("▸ verify money conservation on the projected book (dry run)")
            return integrity.print_report(integrity.check(portfolio, document=document))

    status = _recompute(portfolio, derivation_policy)
    if status:
        return status
    print("▸ verify money conservation")
    return integrity.main([str(portfolio)])


def _recompute(portfolio, derivation_policy):
    print("▸ recompute aggregates")
    status = aggregates.main(["--path", str(portfolio), "--config", str(derivation_policy)])
    if status:
        return status
    print("▸ recompute cash")
    status = cash.main(["--path", str(portfolio), "--config", str(derivation_policy)])
    if status:
        return status
    print("▸ recompute realized P&L")
    return realized.main(["--path", str(portfolio)])


if __name__ == "__main__":
    raise SystemExit(main())
