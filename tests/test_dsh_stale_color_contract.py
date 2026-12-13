"""One "stale" state, one warning colour in the provider row."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / 'examples/dsh/packages/clawock-dsh/src/workbench/workbench.module.css').read_text()


def test_stale_uses_the_warning_colour_on_fill_and_value():
    assert '.providerFill[data-role=stale] { background: var(--dsw-alias-state-warn-primary); }' in CSS
    assert '.providerPrimary[data-wb-tone=stale]' in CSS and 'color: var(--dsw-alias-state-warn-label' in CSS
    assert '.providerStale { margin-right: 6px; color: var(--dsw-alias-state-warn-label' in CSS
