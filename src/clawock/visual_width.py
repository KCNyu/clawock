"""Display cells for fixed-width reports and raw messaging tables."""

import unicodedata


def vw(s: str, *, raw_mobile=False) -> int:
    """Count wide/fullwidth characters twice and emoji presentation once extra."""
    if raw_mobile:
        # Existing analyzer messages count every non-ASCII glyph (including —)
        # twice. Their padding is part of the byte-level card contract.
        return sum(2 if ord(c) > 127 else 1 for c in s)
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in s if not unicodedata.combining(c))


def truncate(s: str, width: int) -> str:
    for i, char in enumerate(s):
        width -= vw(char)
        if width < 0:
            return s[:i]
    return s


def pad_right(s: str, width: int, *, raw_mobile=False) -> str:
    """Right-align in visual width (left-pad with spaces)."""
    return ' ' * max(0, width - vw(s, raw_mobile=raw_mobile)) + s


def pad_left(s: str, width: int, *, raw_mobile=False) -> str:
    """Left-align in visual width (right-pad with spaces)."""
    return s + ' ' * max(0, width - vw(s, raw_mobile=raw_mobile))


def columns(rows, minimum, *, right=(), gap="  ", rule=None):
    """Fit headers and records together, widening columns for long values."""
    widths = [max([limit, *(vw(row[i]) for row in rows)])
              for i, limit in enumerate(minimum)]
    lines = [gap.join((pad_right if i in right else pad_left)(cell, widths[i])
                      for i, cell in enumerate(row)) for row in rows]
    if rule and lines:
        lines.insert(1, rule * vw(lines[0]))
    return lines
