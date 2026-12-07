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
from clawock.safe_io import file_lock, safe_write_bytes, safe_write_json
from clawock.workspace import workspace_root


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='clawock reconcile', description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--path", type=Path)
    args = parser.parse_args(argv)

    workspace = workspace_root()
    portfolio = (args.path or book_path(workspace)).resolve()
    derivation_policy = workspace / "config" / "portfolio-derivations.json"

    # Validate calculation inputs before any of the three writers touches the book.
    # Quoted fill numbers also crash the realized arithmetic (#2186).
    snapshot = portfolio.read_bytes()
    initial = integrity.check(portfolio, config_path=derivation_policy, document=json.loads(snapshot))
    malformed = [f for f in initial['findings']
                 if f['code'] in {'NUMERIC_INVALID', 'TRADE_NUMERIC_INVALID', 'CASH_INPUT_INVALID', 'CURRENT_INVALID'}]
    if malformed:
        for f in malformed:
            print(f"🔴 {f['code']} [{f.get('region') or '-'}] {f['msg']}")
        print("\n账本计算输入无效，先修正再重算 → ❌ 未重算")
        return 2

    with TemporaryDirectory(prefix="clawock-reconcile-") as directory:
        projected = Path(directory) / portfolio.name
        projected.write_bytes(snapshot)
        status = _recompute(projected, derivation_policy)
        if status:
            return status
        document = json.loads(projected.read_bytes())

    report = integrity.check(portfolio, config_path=derivation_policy, document=document)
    if args.dry_run:
        print("▸ verify money conservation on the projected book (dry run)")
        return integrity.print_report(report)

    report_path = integrity.out_path()
    with file_lock(str(portfolio)):
        if portfolio.read_bytes() != snapshot:
            print("🔴 账本在对账期间已更新，请重新运行 clawock reconcile")
            return 2
        report_snapshot = report_path.read_bytes() if report_path.exists() else None
        ledger_written = False
        try:
            if report['ok']:
                safe_write_json(str(portfolio), document, strict=True)
                ledger_written = True
            safe_write_json(str(report_path), report)
        except BaseException:
            if ledger_written:
                safe_write_bytes(str(portfolio), snapshot)
            if report_snapshot is None:
                report_path.unlink(missing_ok=True)
            else:
                safe_write_bytes(str(report_path), report_snapshot)
            raise
    print("▸ verify money conservation")
    return integrity.print_report(report)


def _recompute(portfolio, derivation_policy):
    print("▸ recompute aggregates")
    status = aggregates.main(["--path", str(portfolio), "--config", str(derivation_policy)])
    if status:
        return status
    print("▸ recompute cash")
    try:
        status = cash.main(["--path", str(portfolio), "--config", str(derivation_policy)])
    except SystemExit as exc:
        return exc.code or 2
    if status:
        return status
    print("▸ recompute realized P&L")
    return realized.main(["--path", str(portfolio)])


if __name__ == "__main__":
    raise SystemExit(main())
