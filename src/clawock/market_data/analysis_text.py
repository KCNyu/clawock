"""Text formatting shared by the HK and US analysis reports."""
import re

from clawock.safe_io import to_finite_number

_ASCII_WORD_CHAR = re.compile(r"[A-Za-z0-9']")


def price_text(value, spec='.2f'):
    number = to_finite_number(value)
    return format(number, spec) if number is not None else '—'


def clean_headline(text: str, max_len: int = 80) -> str:
    """Normalize whitespace and truncate at a word boundary with `…` (never mid-word)."""
    clean = ' '.join(str(text or '').split())
    if not clean or max_len <= 0 or len(clean) <= max_len:
        return clean
    cut = clean[:max_len]
    if _ASCII_WORD_CHAR.fullmatch(cut[-1]) and _ASCII_WORD_CHAR.fullmatch(clean[max_len]):
        sep = re.search(r'[\s,;:(\[/\-—–][^ \t\r\n,;:(\[/\-—–]*$', cut)
        if sep and sep.start() >= max_len // 2:
            cut = cut[:sep.start()]
    cut = cut.rstrip(" \t.,;:-—–(/‘“\"'")
    return (cut or clean[:max_len].rstrip()) + '…'
