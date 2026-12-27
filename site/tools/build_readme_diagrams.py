"""Build the README diagrams in site/assets/ as one visual system.

    python3 site/tools/build_readme_diagrams.py            # rewrite the SVGs
    python3 site/tools/build_readme_diagrams.py --check    # exit 1 if any differs

The system: a pearl canvas washed with four soft colour fields, translucent
glass cards with a thin role-coloured accent bar, system sans type on a fixed
scale, graphite ink with blue kept for data and dispatch flow, green for code
gates and warm red for isolation / arbitration.

Every diagram is one composition, served at every width: the README's `<img>`
scales the same file down for a phone, so the picture a desktop reader sees is the
picture a phone reader sees. Every diagram uses the 1016-unit canvas and the one
five-step type scale in `TYPE`; none redeclares a size, so a label class is the
same size in every figure. Detailed desk flows read down two 472-unit columns. The
overview is a tall poster of nine panels: tile grid, logo rail, versus split,
limit bars beside a breach track, verdict tiles, two return loops through one
record, and the maintenance loop around the dsh panel. Shared primitives draw the
material; each diagram owns the arrangement that best explains its content.

House style: the overview is the reference
------------------------------------------
`rsi-loop`, the first figure in the README, sets the style and every other
figure is drawn to it. `tests/test_readme_diagrams.py` counts the parts of it
that can be counted, for every figure, the overview included.

Before the style: say what the one thing is that a figure shows and the text
beside it argues, and draw that. `strategy-plugins` follows one real call
through five steps and rules a line above the two that are not rows;
`strategy-evolution` follows one real search of a setting to the edit it may
not make; `proposal-review` follows one real proposal the policy objected to
through three review channels to the record that kept it. A figure that only
arranges the nouns of its section has failed.

Then draw the thing, not a mark standing for it (2026-10-13: "not so many dots
and lines nobody can read; something specific, a logo, an actual chart"). A
row is a module in a socket; a file is its own lines in a window; a price is
the stock's daily bars with the plan's levels ruled across them; a measured
range is a bar with its two numbers at its ends; a count is a filled bar with
the count beside it; a ledger entry is the entry. Three earlier habits are
given up for it: a dot on an unlabelled axis and a grid of dots (they showed
that something was measured and not what), a span with no numbers, and
"Schematic" panes drawn from no record at all.

  S1  A figure is read as numbered steps. Each pane sits under a kicker,
      "01 · WHAT HAPPENS", in the order the text tells it.
  S2  A pane says who owns it: a glyph, a heading, and a tag in the owner's
      colour (PYTHON, LLM, HUMAN). The five role colours mean the same thing
      in every figure.
  S3  Inside a pane the content picks the form, and neighbours differ: a grid
      of tinted tiles for peers, chips for names, a versus split for two
      cases, a labelled bar for a limit and what was measured against it,
      verdict tiles for an outcome, a window for what a file holds. Not a
      paragraph in a box, and not the same box three times.
  S4  Panes fill the page. Rows split unevenly where the content is uneven,
      and no two figures share the same run of splits.
  S5  A connector says what it carries (`KIND`), and a figure uses at least
      three kinds. A figure with one kind of line is a pipeline.
  S6  Type is the shared scale and nothing else: `h` for a heading, `b` for a
      name, `m` for what explains it, `code` for what is typed at a prompt
      or stored in a file: a command, a row, a record's own line.
  S7  Motion is packets on connectors, and fewer per unit of page than the
      overview carries. The README is seen many times a day.
  S8  A number in a figure is a committed record's number. `CALL`,
      `CALL_BARS`, `RSI_RUN`, `PROPOSAL` and `TRIAL` are checked against the
      ledgers they quote, and the plugin figures use the words the text
      beside them uses.

`information-flow`, `feedback-learning`, `debate-flow` and
`product-architecture` are their 2026-10-07 drawings, restored after a flatter
redraw read worse beside the overview; the watchdog times in the first are
kept in step with config/cron-schedules.json.

`plugin-system` is the plugin host as a system picture: who calls, the one file,
the rack of twenty mounted rows, what pulling one does, and what has no socket.
It is drawn from things as they are at run time, not from boxes: a terminal with
the commands, the file's own lines, a row as a module with a grip, a plug and a
status light, one of them pulled out of its socket. What it claims about the
pull is what the kernel does to those rows, and the test performs it.

A connector says what it carries. `KIND` gives each of eight kinds of flow its
own line, arrowhead and packet: evidence is a solid line with a page running along
it, an LLM judgment is dashed, a code gate ends on a bar, a task is a string of
beads, money runs on a double rail. The line and arrowhead carry the meaning on
their own; the packet is the moving part.

Motion is SMIL <animateMotion> packets along the connectors plus a few CSS
keyframes. Repository screenshots are embedded as PNG data URIs at their original
aspect ratio. No script, no external font or image, no filter (a filter rasterises
the text beneath it, and feTurbulence grain costs far more bytes than a pattern)
— so the diagrams animate inside the README's <img>, stop under
prefers-reduced-motion, and the first frame is already complete.

Every label is sourced from the code or docs it names; change the wording here,
not in the SVG. `fits()` warns when a label would overflow its box, and the
build refuses to write while it does.
"""
import base64
import json
import math
import re
import struct
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
# The figure's structural count is the same one the README headline and
# config/information-layers.json use (#3440). Deriving it here keeps a
# module-list edit from leaving the picture at the previous number.
_LAYERS = json.loads(
    (Path(__file__).resolve().parents[2] / 'config' / 'information-layers.json')
    .read_text(encoding='utf-8'))
INFORMATION_MODULES = sum(len(layer['modules']) for layer in _LAYERS['layers'])
INFORMATION_LAYERS = len(_LAYERS['layers'])
W, M = 520, 24          # one column's width, outer margin
CW = W - 2 * M          # content width of a column
GUTTER = 24             # between the two columns
COL2 = CW + GUTTER      # x offset of the second column
WIDE = W + COL2         # canvas width

SANS = ('-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Inter,Roboto,'
        '"Helvetica Neue",Arial,sans-serif')
MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace'

INK, MUT, FAINT = '#151a21', '#394d61', '#65768b'
LINE, CARD_STROKE, CHIP = '#a9b6c2', '#dde4eb', '#f2f5f8'
ROLE = {
    'blue': '#3f82b5',    # data and dispatch flow
    'green': '#13865f',   # deterministic code, the merge gate
    'warm': '#b8524a',    # isolation, arbitration, bear case
    'slate': '#5d7487',   # agents and harnesses (LLM)
    'violet': '#6f64a8',  # shared context
}
TINT = {'blue': '#e8f1f8', 'green': '#e6f4ee', 'warm': '#fbecea',
        'slate': '#eaeef2', 'violet': '#efedf7'}

# type scale: (size, weight, advance per char used by fits()). The advances are
# Inter's measured mean (.51 regular, .52 bold — the widest face in SANS) plus ~5%;
# caps with tracking for kickers and tags.
TYPE = {
    'kick': (12, 700, .74), 'title': (26, 750, .55), 'sub': (15, 450, .53),
    'h': (18, 700, .55), 'b': (15, 450, .53), 'm': (15, 450, .53),
    'code': (13, 500, .62), 'tag': (12, 700, .78),
    # No figure sets `c` any more. It stays declared so the shared style block, and with
    # it every SVG this change did not redraw, is byte for byte what it was.
    'c': (13, 500, .56),
}
GOLD = '#a8791c'          # money on a connector; no card or label takes it
WARN = []

# What a connector carries: (ink, line, dash, line cap, line width, arrowhead, packet).
# `money` is a real fill on its way to settlement, or the same fills shown back;
# a call being scored, a verdict and a record coming back are not money.
# The packet is what a connector of that kind carries when its call names
# nothing more specific; `wire(carry=)` names the payload of one edge instead.
# These eight glyphs are Lucide icons (ISC, see NOTICE), 24-unit outlines; the
# first shape of a closed glyph is filled so the line does not show through it.
KIND = {
    'data': (ROLE['blue'], '#8fb6d4', None, None, 1.5, 'open', 'file-text'),
    'decision': (ROLE['slate'], '#9aabb9', '7 4', None, 1.5, 'open', 'scale'),
    'gate': (ROLE['green'], '#7dbda4', None, None, 1.5, 'bar', 'shield-check'),
    'task': (ROLE['slate'], '#9aabb9', '.1 5', 'round', 2.6, 'solid', 'clipboard-check'),
    'money': (GOLD, '#cfb378', None, None, 4.4, 'double', 'circle-dollar-sign'),
    'deliver': (ROLE['blue'], '#8fb6d4', None, None, 1.5, 'solid', 'send'),
    'feedback': (ROLE['violet'], '#aaa3cf', '9 3 1.5 3', None, 1.5, 'open', 'rotate-ccw'),
    'alert': (ROLE['warm'], '#d9a19b', '3 5', None, 1.5, 'open', 'triangle-alert'),
}
DISC = '<circle fill="#fff" stroke-width="1.5" cx="12" cy="12" r="14"/>'    # open glyphs ride on one
GLYPH = {
    'file-text': '<path fill="#fff" d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588'
                 'A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"/><path d="M14 2v5a1 1 0 0 0 1 1h5M10 9H8M16 13H8M16 17H8"/>',
    'shield-check': '<path fill="#fff" d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6'
                    'a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>'
                    '<path d="m9 12 2 2 4-4"/>',
    'clipboard-check': '<path fill="#fff" d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
                       '<rect fill="#fff" width="8" height="4" x="8" y="2" rx="1"/><path d="m9 14 2 2 4-4"/>',
    'circle-dollar-sign': '<circle fill="#fff" cx="12" cy="12" r="10"/>'
                          '<path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8M12 18V6"/>',
    'send': '<path fill="#fff" d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5'
            'a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
    'triangle-alert': '<path fill="#fff" d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/>'
                      '<path d="M12 9v4M12 17h.01"/>',
    'scale': DISC + '<path d="M12 3v18M19 8l3 8a5 5 0 0 1-6 0zV7'
             'M3 7h1a17 17 0 0 0 8-2 17 17 0 0 0 8 2h1M5 8l3 8a5 5 0 0 1-6 0zV7M7 21h10"/>',
    'rotate-ccw': DISC +
                  '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5"/>',
}
# Node glyphs: original outlines drawn for clawock (MIT), not provider logos.
ICON = {
    'lens': '<circle cx="10" cy="10" r="6"/><path d="M14 14l7 7M7 10h6m-3-3v6"/>',
    'sector': '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    'balance': '<path d="M12 3v17M5 21h14M4 7h16M6 7l-4 7h8Zm12 0-4 7h8Z"/>',
    'judge': '<path d="M8 4l5-2 5 10-5 2ZM11 10l-6 9M12 21h9"/>',
    'commit': '<circle cx="12" cy="12" r="5"/><path d="M2 12h5m10 0h5"/>',
    'replay': '<path d="M4 8a9 9 0 1 1-1 8M4 3v6h6"/><path d="M10 8l6 4-6 4Z"/>',
    'book': '<path d="M3 4h7l2 2 2-2h7v16h-7l-2 2-2-2H3ZM12 6v16M6 8h3m-3 4h3m6-4h3m-3 4h3"/>',
    'market': '<path d="M3 9L12 3l9 6M4 21h16M6 10v8m6-8v8m6-8v8"/>',
    'fx': '<path d="M4 8h15l-4-4M20 16H5l4 4M20 8v4M4 16v-4"/>',
    'filing': '<path d="M6 3h8l4 4v14H6ZM14 3v5h4M9 12h6m-6 4h6"/>',
    'bars': '<path d="M3 21h18M6 17V9h3v8m3 0V4h3v13m3 0v-6h3v6"/>',
    'news': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h10M7 12h4v4H7Zm7 0h3m-3 4h3"/>',
    'chat': '<path d="M4 4h13a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H9l-5 4v-4a3 3 0 0 1-2-3V7a3 3 0 0 1 2-3Z"/><path d="M7 10h.01m5 0h.01m5 0h.01"/>',
    'calendar': '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18M7 14h3m4 0h3m-10 4h3"/>',
    'factor': '<path d="M3 20h18M5 16l4-5 4 3 6-9"/><circle cx="9" cy="11" r="1.5"/><circle cx="13" cy="14" r="1.5"/>',
    'gate': '<path d="M4 21V4h16v17M8 4v17m8-17v17M4 12h16M10 8l2 2 3-3"/>',
    'shield': '<path d="M12 2l8 4v6c0 5-5 8-8 10-3-2-8-5-8-10V6ZM8 12l3 3 5-6"/>',
    'debate': '<path d="M2 4h12v9H8l-4 3v-3H2ZM17 8h5v11h-2v3l-4-3h-5v-3"/>',
    'up': '<path d="M4 19L19 4M10 4h9v9"/>',
    'down': '<path d="M4 5l15 15M10 20h9v-9"/>',
    'plane': '<path d="M2 11L22 3l-7 19-4-8ZM11 14L22 3"/>',
    'dashboard': '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M2 8h20M7 3v5M6 17l4-4 4 2 4-4"/>',
    'branch': '<circle cx="6" cy="4" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="6" cy="20" r="2"/><path d="M6 6v12m0-4c8 0 12-2 12-6"/>',
    'publish': '<path d="M12 15V3M7 8l5-5 5 5M4 14v7h16v-7"/>',
    'checks': '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 8l2 2 3-4m2 3h3M7 16l2 2 3-4m2 3h3"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    'terminal': '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M6 9l3 3-3 3m6 0h5"/>',
    'seal': '<circle cx="12" cy="9" r="6"/><path d="M9.5 9l2 2 3-4M8.5 14L7 22l5-3 5 3-1.5-8"/>',
    'ci': '<circle cx="5" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><path d="M5 7v10M9 5h6a3 3 0 0 1 3 3v2M13 17l3 3 6-7"/>',
    'followed': '<circle cx="9" cy="7" r="4"/><path d="M2 21v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 3 1M15 19l2 2 5-5"/>',
    'receipt': '<path d="M5 3v18l2.5-2 2.5 2 2-2 2 2 2.5-2 2.5 2V3ZM9 8h6M9 12h6"/>',
    'even': '<circle cx="12" cy="12" r="9"/><path d="M8 10h8M8 14h8"/>',
    # What a source stack, a price bar, the call record and the context pack look like.
    'layers': '<path d="M12 2l9 5-9 5-9-5ZM3 12l9 5 9-5M3 17l9 5 9-5"/>',
    'candles': '<path d="M7 2v4M7 16v5M4 6h6v10H4ZM17 4v5M17 15v4M14 9h6v6h-6Z"/>',
    'record': '<path d="M3 4h18v5H3ZM5 9v11h14V9M10 13h4"/>',
    'pack': '<path d="M12 2l9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10"/>',
    'eight': '<path d="M12 12C9.5 8.5 8 7 6.5 7a5 5 0 0 0 0 10c1.5 0 3-1.5 5.5-5s4-5 5.5-5a5 5 0 0 1 0 10c-1.5 0-3-1.5-5.5-5Z"/>',
    'cycle': '<path d="M4 11a8 8 0 0 1 14-4l2 2M20 4v5h-5M20 13a8 8 0 0 1-14 4l-2-2M4 20v-5h5"/>',
    'closed': '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    'sunrise': '<path d="M2 18h20M6 18a6 6 0 0 1 12 0M12 5v3M4.5 9.5l2 2M19.5 9.5l-2 2M8 22h8"/>',
    'clipboard': '<path d="M9 2h6v4H9ZM15 4h3v18H6V4h3M9 11h6M9 15h4"/>',
    'pulse': '<path d="M2 12h4l3-7 4 14 3-7h6"/>',
    'scan': '<path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3M7 12h10"/>',
    'gear': '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.2 2.2M16.9 16.9l2.2 2.2M4.9 19.1l2.2-2.2M16.9 7.1l2.2-2.2"/>',
    'alarm': '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2M5 3L2 6M19 3l3 3"/>',
    'twin': '<circle cx="9" cy="12" r="6"/><circle cx="15" cy="12" r="6"/>',
    'review': '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    # The plugin host: a plug, a rack of rows, the file that lists them, and what is bolted shut.
    'plug': '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0ZM12 18v4"/>',
    'rows': '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 7h.01M7 17h.01"/>',
    'config': '<path d="M6 3h8l4 4v14H6ZM14 3v5h4M10.5 12l-2 2.5 2 2.5M13.5 12l2 2.5-2 2.5"/>',
    'lock': '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4M12 15v2"/>',
    # The author's host: an entry file that is a link, and the one copy of notes it links to.
    'link': '<rect x="2" y="9" width="11" height="6" rx="3"/><rect x="11" y="9" width="11" height="6" rx="3"/>',
    'notes': '<path d="M8 3h11v15H8ZM5 6v15h11M11 8h5m-5 4h5"/>',
}
# Arrowheads, 10 units tall, tip half a unit past the reference point that sits
# on the connector's end: (path, filled, reference x).
HEAD = {
    'open': ('M1 1.5L6.5 5L1 8.5', False, 6),
    'solid': ('M1 1.5L6.5 5L1 8.5Z', True, 6),
    'bar': ('M1 1.5V8.5M4.5 1.5L10 5L4.5 8.5', False, 9.5),
    # One chevron closing over both rails, as in "⇒": the rails end inside it.
    'double': ('M3 1.5L9 5L3 8.5', False, 5),
}
RAIL_REACH = 3.5          # the rails stop this far short, so the chevron's tip lands where other heads do
MOTION = ('<animateMotion dur="{dur}s" begin="{begin:.2f}s" repeatCount="indefinite" keyPoints="{k}" '
          'keyTimes="0;1" calcMode="spline" keySplines=".45 0 .55 1">'
          '<mpath href="#{pid}" xlink:href="#{pid}"/></animateMotion>')
PACKET_R = 8              # half the widest packet: what it needs clear on either side
PACKET_RUN = 40           # a connector shorter than this carries a plain dot instead


def path_points(d, step=3.0):
    """Points along a connector: the builder writes M, H, V, L, C and Q, all absolute."""
    out, x, y = [], 0.0, 0.0
    for cmd, args in re.findall(r'([MHVLCQ])([^MHVLCQ]*)', d):
        n = [float(v) for v in re.findall(r'-?\d*\.?\d+', args)]
        if cmd == 'M':
            x, y = n
            out.append((x, y))
            continue
        ctrl = {'H': [(n[0], y)], 'V': [(x, n[0])]}.get(cmd) or list(zip(n[::2], n[1::2]))
        pts = [(x, y)] + ctrl
        steps = max(2, int(sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) / step))
        for i in range(1, steps + 1):
            level = pts
            while len(level) > 1:      # de Casteljau: a line, a quadratic or a cubic alike
                level = [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
                         for a, b in zip(level, level[1:])]
            out.append(level[0])
        x, y = ctrl[-1]
    return out


def fits(text, cls, room, where):
    size, _, adv = TYPE[cls]
    need = len(text) * size * adv
    if need > room:
        WARN.append(f'{where}: "{text}" needs {need:.0f}, has {room:.0f}')


def width(text, cls):
    size, _, adv = TYPE[cls]
    return len(text) * size * adv


class D:
    """One diagram: collects SVG fragments on a fixed-width canvas."""

    def __init__(self, title, desc, wide=True):
        # `wide=False` is the 520-unit single column. No diagram here uses it;
        # build_readme_book_charts.py still draws the hero's phone card on it.
        self.title, self.desc, self.wide = title, desc, wide
        self.pw = WIDE if wide else W          # page width
        self.parts, self.n, self.h = [], 0, 0
        self.kinds, self.packets = {}, {}      # connector kinds drawn, and those with a packet
        # Column flows draw in column coordinates and each run of them is a
        # group translated into place. `dx, dy` is the current group's
        # offset; `bottoms` collects where each closed group ended on the page.
        self.dx = self.dy = 0
        self.group, self.bottoms = None, []

    def add(self, s):
        (self.parts if self.group is None else self.group).append(s)

    # --- column flow -------------------------------------------------------
    def at(self, x, y):
        """Page coordinates of a point given in the current column's coordinates."""
        return x + self.dx, y + self.dy

    def _close(self):
        if self.group is not None:
            self.parts.append(f'<g transform="translate({self.dx:g} {self.dy:g})">\n    '
                              + '\n    '.join(self.group) + '\n  </g>')
        self.group = None
        self.dx = self.dy = 0

    def flow(self, y):
        """Start the first column; `y` is where its content begins."""
        self.top = y
        self.group = []

    def place(self, col, first, page_y, bottom):
        """Continue in column `col`, with column-y `first` at `page_y`.

        `bottom` is where the content drawn so far ends, in its own coordinates.
        """
        self.bottoms.append(bottom + self.dy + M)
        self._close()
        self.dx, self.dy, self.group = col * COL2, page_y - first, []

    def page_wire(self, d, **kw):
        """A connector in page coordinates, drawn outside the column groups."""
        group, dx, dy = self.group, self.dx, self.dy
        self.group, self.dx, self.dy = None, 0, 0
        self.wire(d, **kw)
        self.group, self.dx, self.dy = group, dx, dy

    def turn(self, x, top, *, first, enter, reach=M, leave=None, tail=26, **kw):
        """The connector from the foot of the first column into the second.

        The first column ends at `top`; the flow leaves it, runs up the gutter
        and enters the second column from the left at column-y `enter`, stopping
        at column-x `reach`. `first` is the column-y that lines up with the top
        of the first column, `leave` an exit point on a node's right edge
        instead of straight down, and `tail` how far below `top` the first
        column still draws.
        """
        x0, y0 = self.at(*(leave or (x, top)))
        self.place(1, first, self.top, top + tail)
        lane = COL2 + M - GUTTER / 2
        ex, ey = self.at(reach, enter)
        start = f'M{x0:g} {y0:g}' + ('' if leave else f'V{y0 + 16:g}')
        kw.setdefault('dur', 3.2)
        self.page_wire(f'{start}H{lane:g}V{ey:g}H{ex - 2:g}', **kw)

    def text(self, x, y, segs, cls='b', anchor='start', fill=INK):
        if isinstance(segs, str):
            segs = [(segs, fill)]
        spans = ''.join(f'<tspan fill="{c}">{escape(t)}</tspan>' for t, c in segs)
        a = f' text-anchor="{anchor}"' if anchor != 'start' else ''
        self.add(f'<text x="{x:g}" y="{y:g}" class="{cls}"{a}>{spans}</text>')

    # --- building blocks -------------------------------------------------
    def header(self, kicker, title, sub, legend, title_lh=30):
        room = self.pw - 2 * M
        title, sub = [' '.join(title)], [' '.join(sub)]     # one line each
        self.text(M, 46, kicker, 'kick', fill=ROLE['blue'])
        y = 80
        for line in title:
            fits(line, 'title', room, 'title')
            self.text(M, y, line, 'title')
            y += title_lh
        y += 2
        for line in sub:
            fits(line, 'sub', room, 'sub')
            self.text(M, y, line, 'sub', fill=MUT)
            y += 21
        x, y = M, y + 10
        for label, role in legend:
            w = width(label, 'm') + 22
            if x + w > self.pw - M:
                x, y = M, y + 22
            self.add(f'<circle cx="{x + 5}" cy="{y - 4.5}" r="4.5" fill="{ROLE[role]}"/>')
            self.text(x + 15, y, label, 'm', fill=MUT)
            x += w + 14
        self.add(f'<path d="M{M} {y + 20}H{self.pw - M}" stroke="url(#rule)"/>')
        self.header_bottom = y + 20
        return y + 20

    def section(self, y, label, x=M):
        self.text(x, y, label, 'kick', fill=FAINT)

    def card(self, x, y, w, h, role, tint=False):
        """A pane of glass: shadow, translucent body, sheen, rim, top highlight."""
        body = f'url(#glass-{role})' if tint else 'url(#glass)'
        # A shadow wider and softer than the pane: thick material sits off the page.
        # It starts at the pane's lower edge: glass would show a shadow drawn under it.
        self.add(f'<path d="M{x + 10:g} {y + h - 1:g}H{x + w - 10:g}L{x + w - 2:g} {y + h + 15:g}'
                 f'H{x + 2:g}Z" fill="url(#lift)"/>')
        self.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="14" fill="{body}" '
                 f'stroke="url(#rim)" stroke-width="1.2"/>')
        # Sheen over the top third, and the line of light just inside the top edge.
        self.add(f'<rect class="sheen" x="{x + 1:g}" y="{y + 1:g}" width="{w - 2:g}" '
                 f'height="{min(h - 2, 64):g}" rx="13" fill="url(#sheen)"/>')
        self.add(f'<path d="M{x + 14:g} {y + 1.4:g}H{x + w - 14:g}" stroke="#ffffff" '
                 f'stroke-opacity=".95" stroke-linecap="round"/>')
        self.add(f'<path d="M{x + 1.5:g} {y + 14:g}V{y + h - 14:g}" stroke="{ROLE[role]}" '
                 f'stroke-width="4" stroke-linecap="round"/>')

    def tag(self, x, y, label, role, anchor='start'):
        w = width(label, 'tag') + 16
        if anchor == 'end':
            x -= w
        self.add(f'<rect x="{x:g}" y="{y - 14:g}" width="{w:g}" height="20" rx="10" fill="{TINT[role]}" '
                 f'stroke="{ROLE[role]}" stroke-opacity=".16"/>')
        self.text(x + w / 2, y, [(label, ROLE[role])], 'tag', anchor='middle')
        return w

    def chip(self, x, y, w, label, cls='m', fill=INK, bg=CHIP, icon=None, role='slate', h=30):
        fits(label, cls, w - (42 if icon else 12), f'chip {label}')
        self.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h}" rx="9" fill="{bg}" '
                 f'fill-opacity=".62" stroke="url(#rim)"/>')
        if icon:
            self.icon(icon, x + 10, y + (h - 18) / 2, role, size=18)
            self.text(x + 36, y + h / 2 + 5, [(label, fill)], cls)
        else:
            self.text(x + w / 2, y + h / 2 + 5, [(label, fill)], cls, anchor='middle')

    def lines(self, x, y, room, rows, cls='b', lh=21, where='lines'):
        for i, row in enumerate(rows):
            segs = [(row, INK if cls == 'b' else MUT)] if isinstance(row, str) else row
            fits(''.join(s[0] for s in segs), cls, room, where)
            self.text(x, y + i * lh, segs, cls)
        return y + len(rows) * lh

    def bullets(self, x, y, room, rows, role='warm', lh=22):
        for i, row in enumerate(rows):
            yy = y + i * lh
            self.add(f'<rect x="{x:g}" y="{yy - 8.5:g}" width="7" height="7" rx="1" '
                     f'transform="rotate(45 {x + 3.5:g} {yy - 5:g})" fill="{ROLE[role]}"/>')
            fits(row, 'b', room - 18, 'bullet')
            self.text(x + 18, yy, row, 'b')
        return y + len(rows) * lh

    def kv(self, x, y, keyw, room, rows, lh=21):
        """Two-column rows: a muted key, then one or more value lines under each other."""
        for key, values in rows:
            if key:
                self.text(x, y, key, 'm', fill=MUT)
            for v in values:
                segs = [(v, INK)] if isinstance(v, str) else v
                fits(''.join(s[0] for s in segs), 'm', room - keyw, f'kv {key}')
                self.text(x + keyw, y, segs, 'm')
                y += lh
        return y

    def logo(self, name, x, y, size=34):
        """Inline a README harness logo (an <img> SVG cannot load another file).

        Tile, geometry and attribution comment come verbatim from
        site/assets/harness/<name>.svg; only the outer <svg> and <title> go.
        """
        if name == 'clawock':
            inner = ('<rect x="1" y="1" width="94" height="94" rx="22" fill="#ffffff" stroke="#d8dde3" stroke-width="2"/>'
                     '<linearGradient id="mark-bull" x1="14" y1="50" x2="51" y2="31" gradientUnits="userSpaceOnUse">'
                     '<stop offset="0" stop-color="#245574"/><stop offset="1" stop-color="#559ed1"/></linearGradient>'
                     '<g transform="translate(16 16)"><path fill="#10141a" d="M8 13C22 9 40 16 55 28C42 24 28 25 17 32C12 27 9 21 8 13Z"/>'
                     '<path fill="url(#mark-bull)" d="M56 51C42 55 24 48 9 36C22 40 36 39 47 32C52 37 55 43 56 51Z"/></g>')
        else:
            text = (ASSETS / 'harness' / f'{name}.svg').read_text(encoding='utf-8')
            inner = text[text.index('>') + 1:text.rindex('</svg>')]
            a, b = inner.find('<title>'), inner.find('</title>')
            if a >= 0:
                inner = inner[:a] + inner[b + len('</title>'):]
        self.add(f'<svg x="{x:g}" y="{y:g}" width="{size}" height="{size}" viewBox="0 0 96 96">{inner.strip()}</svg>')

    def wordmark_tile(self, x, y, size, left, right):
        """A harness with no logo in this repository: its name, set as text on a tile."""
        self.add(f'<rect x="{x + .5:g}" y="{y + .5:g}" width="{size - 1}" height="{size - 1}" rx="{size * .23:g}" '
                 f'fill="#ffffff" stroke="#d8dde3"/>')
        self.add(f'<text x="{x + size / 2:g}" y="{y + size / 2 + 4:g}" class="code" text-anchor="middle" '
                 f'style="font-size:{size * .3:g}px;font-weight:700"><tspan fill="{FAINT}">{left}</tspan>'
                 f'<tspan fill="{INK}">{right}</tspan></text>')

    def icon(self, name, x, y, role='blue', size=22):
        """Original outline glyphs drawn for clawock (MIT), not provider logos.

        Inline geometry keeps the hero self-contained in GitHub/PyPI <img>s.
        Markets, sources and tools retain their written names beside the glyphs.

        One glyph per role, the same in every diagram: `checks` is code checking
        an output against its rules, `seal` a context certified before the model
        reads it, `balance` settling or grading a call, `even` the neutral voice,
        `followed` what the human executed, `ci` required CI, `receipt` a
        delivery receipt, `shield` risk. A glyph that had come to stand for two
        things was split: `market` is quotes and `layers` the source stack,
        `candles` canonical daily bars; `book` is the portfolio, `record` the
        kept calls and their history, `pack` the context pack; `filing` is a
        regulatory filing, `sunrise` the pre-open brief, `clipboard` a task's
        brief; `chat` is a chat channel and `pulse` sentiment; `clock` a
        schedule and `alarm` the watchdog; `lens` is research and `scan` the
        patrol; `replay` is a backtest, `cycle` a daily loop, `eight` the two
        loops round the record, `closed` a closed issue; `link` an entry file
        that is a link, `notes` the one copy of agent notes it points at.
        """
        self.add(f'<g class="hero-icon" data-icon="{name}" transform="translate({x:g} {y:g}) scale({size / 24:g})" '
                 f'fill="none" stroke="{ROLE[role]}" stroke-width="1.7" stroke-linecap="round" '
                 f'stroke-linejoin="round" aria-hidden="true">{ICON[name]}</g>')

    def screenshot(self, name, x, y, w):
        """An existing, full-frame repo capture; never a simulated product screen."""
        raw = (ASSETS / name).read_bytes()
        iw, ih = struct.unpack('>II', raw[16:24])
        h = w * ih / iw
        uri = 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
        self.add(f'<image x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" '
                 f'preserveAspectRatio="xMidYMid meet" href="{uri}">'
                 f'<title>Existing live-host capture: {escape(name)}</title></image>')
        return h

    def mini_charts(self, x, y, w):
        """Schematic price, factor-rank and risk views; never plotted results."""
        self.text(x, y, 'price · factor ranks · risk  /  schematic', 'm', fill=MUT)
        xs, cw = columns(3, gap=10, x0=x, w=w)
        for left, role in zip(xs, ('blue', 'green', 'warm')):
            self.add(f'<rect x="{left:g}" y="{y + 10:g}" width="{cw:g}" height="42" rx="7" '
                     f'fill="{TINT[role]}"/>')
            self.add(f'<path d="M{left + 10:g} {y + 42:g}H{left + cw - 10:g}" '
                     f'stroke="{CARD_STROKE}"/>')
        # Each panel uses its own scale. Geometry is illustrative, with no axes or values.
        points = [(0, 28), (.16, 21), (.32, 25), (.5, 11), (.65, 17), (.8, 8), (1, 12)]
        path = ' '.join(f'{"M" if i == 0 else "L"}{xs[0] + 10 + t * (cw - 20):g} {y + 12 + v:g}'
                        for i, (t, v) in enumerate(points))
        self.add(f'<path d="{path}" fill="none" stroke="{ROLE["blue"]}" stroke-width="2"/>')
        for i, height in enumerate((10, 18, 26, 14, 22)):
            left = xs[1] + 13 + i * (cw - 26) / 5
            self.add(f'<rect x="{left:g}" y="{y + 42 - height:g}" width="{(cw - 36) / 5:g}" '
                     f'height="{height}" rx="2" fill="{ROLE["green"]}" fill-opacity=".7"/>')
        for i, (role, fraction) in enumerate((('green', .8), ('blue', .55), ('warm', .3))):
            self.add(f'<rect x="{xs[2] + 10:g}" y="{y + 18 + i * 9:g}" width="{(cw - 20) * fraction:g}" '
                     f'height="5" rx="2.5" fill="{ROLE[role]}" fill-opacity=".7"/>')

    # --- connectors --------------------------------------------------------
    def wire(self, d, pulses=(0,), dur=2.2, arrow=True, kind='data', packet=True, inset=None, carry=None):
        """A connector of one `KIND`, with a packet of that kind running along it.

        `carry` names what this edge moves when that is more specific than its
        kind: a `GLYPH` or a node `ICON`, or one per pulse. The line and the
        arrowhead still say the kind; the packet says the payload.

        A packet stays in the open run between the two nodes and fades at either
        end, so it never rides over a card: it starts once it stands clear of the
        edge it left, measured along the direction the connector leaves in, and
        stops clear of the arrowhead. `inset` is that distance along the path for
        a connector that leaves along its node's edge instead of away from it. A
        run too short for a packet carries the plain dot, as does `packet=False`.
        """
        ink, line, dash, cap, sw, head, _ = KIND[kind]
        self.n += 1
        self.kinds[kind] = True
        pid = f'w{self.n}'
        mk = f' marker-end="url(#arr-{kind})"' if arrow else ''
        look = ((f' stroke-dasharray="{dash}"' if dash else '')
                + (f' stroke-linecap="{cap}"' if cap else ''))
        rail = kind == 'money'
        if rail and arrow:             # the tip, not the rails' end, lands on the node
            cmd, end = re.fullmatch(r'.*([HV])(-?[\d.]+)', d).groups()
            (x0, y0), (x1, y1) = path_points(d)[-2:]
            back = RAIL_REACH * (1 if (x1 - x0) + (y1 - y0) < 0 else -1)
            d = f'{d[:-len(end)]}{float(end) + back:g}'
        self.add(f'<path id="{pid}" data-kind="{kind}" d="{d}" fill="none" stroke="{line}" '
                 f'stroke-width="{sw:g}"{look}{"" if rail else mk}/>')
        if rail:                       # the same run again, hollowing the stroke into two rails
            self.add(f'<path d="{d}" fill="none" stroke="#ffffff" stroke-opacity=".92" stroke-width="1.8"{mk}/>')
        pts = path_points(d)
        at = [0.0]
        for p, q in zip(pts, pts[1:]):
            at.append(at[-1] + math.dist(p, q))
        run = at[-1]
        if run < PACKET_RUN or not packet:
            return self._dots(pid, kind, pulses, dur)
        # Clear of the node it leaves and of the arrowhead it runs into.
        ends = []
        for seq, need in ((list(zip(pts, at)), PACKET_R + 2),
                          ([(q, run - a) for q, a in zip(pts[::-1], at[::-1])], PACKET_R + (8 if arrow else 2))):
            (ox, oy), (nx, ny) = seq[0][0], seq[1][0]
            step = math.dist((ox, oy), (nx, ny))
            ends.append(inset or next((a for (x, y), a in seq
                                       if ((x - ox) * (nx - ox) + (y - oy) * (ny - oy)) / step >= need), run))
        if ends[0] + ends[1] > run - 4:            # nowhere to run once both ends are clear
            return self._dots(pid, kind, pulses, dur)
        k = f'{ends[0] / run:.3f};{1 - ends[1] / run:.3f}'
        fade = ('<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.14;.86;1" '
                'dur="{dur}s" begin="{begin:.2f}s" repeatCount="indefinite"/>')
        carried = (carry,) if isinstance(carry, (str, type(None))) else carry
        for i, b in enumerate(pulses[:max(1, int(run // 64))]):
            glyph = carried[i % len(carried)] or KIND[kind][6]
            ref = f'pk-{kind}' + ('' if glyph == KIND[kind][6] else f'-{glyph}')
            self.packets[ref] = (kind, glyph)
            self.add(f'<use class="pulse" href="#{ref}" xlink:href="#{ref}">'
                     + (MOTION + fade).format(dur=dur, begin=-b, k=k, pid=pid) + '</use>')

    def _dots(self, pid, kind, pulses, dur):
        for b in pulses:
            self.add(f'<g class="pulse"><circle r="7" fill="url(#glow-{kind})"/>'
                     f'<circle r="3.4" fill="{KIND[kind][0]}"/>'
                     + MOTION.format(dur=dur, begin=-b, k='0;1', pid=pid) + '</g>')

    def down(self, x, y1, y2, **kw):
        self.wire(f'M{x:g} {y1:g}V{y2 - 2:g}', **kw)

    def curve(self, x1, y1, x2, y2, **kw):
        ym = (y1 + y2) / 2
        # Like down(): the arrowhead lands on the node it points at, not short of it.
        self.wire(f'M{x1:g} {y1:g}C{x1:g} {ym:g} {x2:g} {ym:g} {x2:g} {y2 - 2:g}', **kw)

    def _kind_defs(self, kind):
        """The halo, arrowhead and packet one kind of connector refers to."""
        ink, line, _, _, _, head, _ = KIND[kind]
        path, filled, ref = HEAD[head]
        out = (f'<radialGradient id="glow-{kind}"><stop offset=".4" stop-color="{ink}" stop-opacity=".36"/>'
               f'<stop offset=".72" stop-color="{ink}" stop-opacity=".14"/>'
               f'<stop offset="1" stop-color="{ink}" stop-opacity="0"/></radialGradient>'
               f'<marker id="arr-{kind}" markerWidth="12" markerHeight="10" refX="{ref:g}" refY="5" orient="auto" '
               f'markerUnits="userSpaceOnUse"><path d="{path}" fill="{line if filled else "none"}" stroke="{line}" '
               f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>')
        for ref, (owner, glyph) in self.packets.items():
            if owner != kind:
                continue
            # A closed glyph is drawn 15 units across; an open one 13, on a 16-unit disc.
            shape = GLYPH.get(glyph) or DISC + ICON[glyph]
            scale = .56 if DISC in shape else .64
            out += (f'<g id="{ref}"><circle r="12" fill="url(#glow-{kind})"/>'
                    f'<g class="pk" transform="scale({scale}) translate(-12 -12)" stroke="{ink}">{shape}</g></g>')
        return out

    def render(self, h, *, reflection=True):
        style = (
            f'text{{font-family:{SANS}}}'
            + ''.join(f'.{k}{{font-size:{s}px;font-weight:{w}}}' for k, (s, w, _) in TYPE.items())
            + '.kick{letter-spacing:1.1px}.title{letter-spacing:-.5px}.h{letter-spacing:-.2px}'
            '.tag{letter-spacing:.9px}'
            '.pk{fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}'
            f'.code{{font-family:{MONO}}}'
            '.breathe{animation:breathe 2.4s ease-in-out infinite}'
            '@keyframes breathe{50%{opacity:.35}}'
            '@media (prefers-reduced-motion:reduce){.pulse{display:none}.breathe,.sweep{animation:none}}'
        )
        if self.group is not None:
            self.bottoms.append(h + self.dy)
            self._close()
            h = max(self.bottoms)
        pw = self.pw
        body = '\n'.join(self.parts)
        # Deterministic grain: a 96-unit tile of sparse dots, light and dark.
        seed, dots = 20260930, []
        for _ in range(46):
            seed = (seed * 1103515245 + 12345) % 2 ** 31
            gx = seed % 9600 / 100
            seed = (seed * 1103515245 + 12345) % 2 ** 31
            gy = seed % 9600 / 100
            dots.append(f'<circle cx="{gx:g}" cy="{gy:g}" r=".55" fill="{"#ffffff" if seed % 3 else "#22303c"}" '
                        f'fill-opacity="{".5" if seed % 3 else ".16"}"/>')
        fields = (('blue', 0, 0, .48), ('violet', pw, 0, .41),
                  ('green', pw * .92, h, .37), ('warm', 0, h * .96, .29))
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{pw}" height="{h:g}" viewBox="0 0 {pw} {h:g}" role="img" aria-labelledby="title desc">\n'
                f'  <title id="title">{escape(self.title)}</title>\n'
                f'  <desc id="desc">{escape(self.desc)}</desc>\n'
                '  <!-- Generated by site/tools/build_readme_diagrams.py; edit the builder, not this file. -->\n'
                '  <defs><linearGradient id="page" x1="0" y1="0" x2="1" y2="1">'
                '<stop offset="0" stop-color="#f7f9fc"/><stop offset=".6" stop-color="#eef2f7"/>'
                '<stop offset="1" stop-color="#e6ecf3"/></linearGradient>'
                + ''.join(
                    f'<radialGradient id="field-{role}" cx="{cx:g}" cy="{cy:g}" r="{max(pw, 520) * .62:g}" '
                    f'gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{ROLE[role]}" '
                    f'stop-opacity="{alpha:g}"/><stop offset="1" stop-color="{ROLE[role]}" stop-opacity="0"/>'
                    f'</radialGradient>' for role, cx, cy, alpha in fields)
                + '<pattern id="grain" width="96" height="96" patternUnits="userSpaceOnUse">'
                + ''.join(dots) + '</pattern>'
                '<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">'
                '<stop offset="0" stop-color="#ffffff" stop-opacity=".78"/>'
                '<stop offset="1" stop-color="#ffffff" stop-opacity=".48"/></linearGradient>'
                + ''.join(
                    f'<linearGradient id="glass-{role}" x1="0" y1="0" x2="0" y2="1">'
                    f'<stop offset="0" stop-color="{tint}" stop-opacity=".88"/>'
                    f'<stop offset="1" stop-color="{tint}" stop-opacity=".60"/></linearGradient>'
                    for role, tint in TINT.items() if f'url(#glass-{role})' in body)
                + '<linearGradient id="sheen" x1="0" y1="0" x2="1" y2=".4">'
                '<stop offset="0" stop-color="#ffffff" stop-opacity=".12"/>'
                '<stop offset=".32" stop-color="#ffffff" stop-opacity=".65"/>'
                '<stop offset=".45" stop-color="#ffffff" stop-opacity=".07"/>'
                '<stop offset=".84" stop-color="#ffffff" stop-opacity=".32"/>'
                '<stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient>'
                '<linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">'
                '<stop offset="0" stop-color="#ffffff" stop-opacity=".95"/>'
                '<stop offset=".5" stop-color="#dfe7ef" stop-opacity=".9"/>'
                '<stop offset="1" stop-color="#9fb0c0" stop-opacity=".75"/></linearGradient>'
                '<linearGradient id="lift" x1="0" y1="0" x2="0" y2="1">'
                '<stop offset="0" stop-color="#1c2b3a" stop-opacity=".065"/>'
                '<stop offset="1" stop-color="#1c2b3a" stop-opacity="0"/></linearGradient>'
                f'<linearGradient id="rule" x1="{M}" y1="0" x2="{pw - M}" y2="0" gradientUnits="userSpaceOnUse">'
                f'<stop offset=".5" stop-color="{CARD_STROKE}"/>'
                f'<stop offset="1" stop-color="{CARD_STROKE}" stop-opacity="0"/></linearGradient>'
                + ''.join(f'<radialGradient id="glow-{role}"><stop offset=".4" stop-color="{color}" stop-opacity=".36"/>'
                          f'<stop offset=".72" stop-color="{color}" stop-opacity=".14"/>'
                          f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>'
                          for role, color in ROLE.items() if f'url(#glow-{role})' in body)
                + f'<marker id="arr" markerWidth="10" markerHeight="10" refX="6" refY="5" orient="auto" '
                f'markerUnits="userSpaceOnUse"><path d="M1 1.5L6.5 5L1 8.5" fill="none" stroke="{LINE}" '
                f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>'
                + ''.join(self._kind_defs(kind) for kind in KIND if kind in self.kinds)
                + f'<style>{style}</style></defs>\n'
                f'  <rect x=".5" y=".5" width="{pw - 1}" height="{h - 1:g}" rx="22" fill="url(#page)"/>\n'
                + ''.join(f'  <rect x=".5" y=".5" width="{pw - 1}" height="{h - 1:g}" rx="22" '
                          f'fill="url(#field-{role})"/>\n' for role, *_ in fields)
                + f'  <rect x=".5" y=".5" width="{pw - 1}" height="{h - 1:g}" rx="22" fill="url(#grain)" '
                f'stroke="#d5dde6"/>\n')
        # One pass behind the panes. The shorter book charts have their own
        # staggered glints, and need no second moving layer.
        if reflection:
            head += (
                '  <defs><linearGradient id="reflection" x2="1" y2=".14">'
                '<stop offset="0" stop-color="#fff" stop-opacity="0"/>'
                '<stop offset=".58" stop-color="#fff" stop-opacity=".52"/>'
                '<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
                '<style>@media (prefers-reduced-motion:no-preference){'
                '.reflection{animation:pass 3.6s cubic-bezier(.4,0,.2,1) both}'
                '@keyframes pass{from{transform:translateX(-60%)}to{transform:translateX(75%)}}}'
                '</style>'
                f'<path class="reflection" d="M{pw * .54:g} 1h136l{-pw * .23:g} {h - 2:g}h-136Z" '
                'fill="url(#reflection)" pointer-events="none"/>\n')
        return head + '\n'.join('  ' + p for p in self.parts) + '\n</svg>\n'


def columns(n, gap=16, x0=M, w=CW):
    cw = (w - gap * (n - 1)) / n
    return [x0 + i * (cw + gap) for i in range(n)], cw


def sweep(d, x, y, w, rows, lh=22, period=None):
    """A soft highlight that steps down a list, one row at a time."""
    period = period or rows * 1.5
    d.n += 1
    name = f'sw{d.n}'
    steps = ''.join(f'{i * 100 / rows:.2f}%{{transform:translateY({i * lh}px)}}' for i in range(rows))
    d.add(f'<style>.{name}{{animation:{name} {period:g}s steps(1) infinite}}@keyframes {name}{{{steps}}}'
          f'@media (prefers-reduced-motion:reduce){{.{name}{{animation:none}}}}</style>')
    d.add(f'<rect class="{name} sweep" x="{x:g}" y="{y:g}" width="{w:g}" height="{lh}" rx="6" fill="#000" fill-opacity=".035"/>')


# ---------------------------------------------------------------------------
def harnesses():
    """site/assets/harnesses.svg — dsh user story, from delegation to a delivered result."""
    d = D('The clawock-dsh plugin — delegate, watch, steer, answer, ship, hear back',
          'On a host configured with agent-dispatch, a user can ask in dsh chat to delegate '
          'repository work to Claude Code, Codex, OpenCode or Antigravity (agy). The runner starts '
          'a background systemd task that outlives the conversation; OpenCode patrol remains in its '
          'own queue. The plugin shows provider allowances (including Antigravity dual Gemini and '
          '3P quota groups), each agent queue, running tasks, recent results and notification '
          'receipts. Its '
          'controls reorder waiting work, change the next attempt model where allowed, adjust '
          'budgets, retry an ended unfinished session or cancel a task through the audited ops '
          'entry. A person stage inside the runner card shows the task stopping when it cannot '
          'continue without the person: it asks with options, the person answers, and the same '
          'session resumes. The repository task pictured requests an isolated branch, a PR, '
          'required CI, squash merge and host refresh; these are its delivery instructions, not '
          'automatic plugin actions. The runner records the report and sends best-effort WeChat '
          'and Telegram notifications, with delivery receipts visible in the panel. The queue '
          'image is an existing full-frame capture from a live host, not an example result.')
    d.logo('deepseek-harness', d.pw - M - 34, 26)
    y = d.header('CLAWOCK-DSH · YOUR BACKGROUND TEAM',
                 ['Delegate the work.', 'Keep the controls.'],
                 ['Leave the conversation. Your task keeps running.',
                  'Come back to the queue, the report and the receipts.'],
                 [('request · result', 'blue'), ('background agents', 'slate'),
                  ('checks · live', 'green'), ('quota · control', 'warm')], title_lh=34)

    y += 34
    d.flow(y - 12)
    d.section(y, '01 · ASK IN DSH CHAT')
    y += 14
    h = 156
    d.card(M, y, CW, h, 'blue')
    d.logo('deepseek-harness', M + 20, y + 16)
    d.text(M + 66, y + 38, 'You → your agent', 'h')
    d.tag(W - M - 16, y + 36, 'EXAMPLE REQUEST', 'blue', anchor='end')
    d.lines(M + 20, y + 73, CW - 40,
            ['“Have Codex improve my README.',
             'Open a PR; merge after required checks pass,',
             'refresh the live checkout and send me the result.”'], where='request')
    top = y + h
    y = top + 76
    d.section(y - 14, '02 · THE RUNNER TAKES IT FROM HERE')
    d.down(W / 2, top, y - 38, pulses=(0, 1.1), kind='task')
    h = 216
    runner = y + 40
    d.card(M, y, CW, h, 'blue')
    d.icon('terminal', M + 20, y + 16, size=28)
    d.text(M + 62, y + 36, 'agent-dispatch', 'h')
    d.tag(W - M - 16, y + 34, 'HOST REQUIRED', 'blue', anchor='end')
    d.lines(M + 20, y + 61, CW - 40,
            ['One systemd task per request; independent of chat.'], cls='m', where='runner')
    # A person stage, drawn inside the runner because the runner records it.
    stage_y = y + 76
    d.add(f'<rect x="{M + 12:g}" y="{stage_y:g}" width="{CW - 24:g}" height="126" rx="10" '
          f'fill="{CHIP}" fill-opacity=".55" stroke="{CARD_STROKE}"/>')
    d.text(M + 28, stage_y + 20, 'A person stage', 'b')
    d.tag(W - M - 28, stage_y + 18, 'PERSON STAGE', 'warm', anchor='end')
    d.text(M + 28, stage_y + 42, 'It stops when it cannot continue without you.', 'm', fill=MUT)
    d.chip(M + 26, stage_y + 56, 190, 'Question + options', icon='chat', role='blue', h=28, bg='#ffffff')
    d.chip(M + 232, stage_y + 56, 212, 'Answer → same session', icon='followed', role='warm', h=28, bg='#ffffff')
    d.wire(f'M{M + 216:g} {stage_y + 70:g}H{M + 230:g}', pulses=(0,), arrow=True, kind='task', packet=False)
    d.wire(f'M{M + 338:g} {stage_y + 84:g}V{stage_y + 108:g}H{M + 121:g}V{stage_y + 86:g}',
           pulses=(0,), arrow=True, kind='task', packet=False)
    top = y + h
    y = top + 56
    xs, cw = columns(4, gap=8)
    h = 122
    for i, (x, (logo, name, sub)) in enumerate(zip(xs, (
            ('claude-code', 'Claude Code', 'task unit'),
            ('codex', 'Codex', 'task unit'),
            (None, 'OpenCode', 'patrol unit'),
            ('antigravity', 'Antigravity', 'dual quota')))):
        d.curve(W / 2, top, x + cw / 2, y, pulses=(i * .6,), kind='task')
        d.card(x, y, cw, h, 'slate')
        if logo:
            d.logo(logo, x + cw / 2 - 20, y + 14, size=40)
        else:
            d.wordmark_tile(x + cw / 2 - 20, y + 14, 40, '[', ']')
        d.text(x + cw / 2, y + 80, name, 'b', anchor='middle')
        fits(name, 'b', cw - 12, 'worker name')
        d.text(x + cw / 2, y + 104, sub, 'm', anchor='middle', fill=MUT)
        fits(sub, 'm', cw - 12, 'worker')
    top = y + h
    y = top + 72
    for i, x in enumerate(xs):
        d.curve(x + cw / 2, top, W / 2, y - 38, pulses=(i * .6,), kind='task', carry='branch')

    # The panel watches the work while it runs, so it stands beside the story
    # instead of interrupting it.
    merge = d.at(W / 2, y - 38)[1]
    side = d.at(W - M, runner)
    d.place(1, y - 26, d.top, y - 38)
    d.page_wire(f'M{side[0]:g} {side[1]:g}H{COL2 + M - 2:g}', pulses=(.3,), dur=1.4, kind='data')
    d.section(y - 12, '03 · WATCH AND STEER FROM THE SIDEBAR')
    shot_w = 224
    shot_iw, shot_ih = struct.unpack('>II', (ASSETS / 'dsh-dispatch-queue.png').read_bytes()[16:24])
    shot_h = shot_w * shot_ih / shot_iw
    h = shot_h + 92
    d.card(M, y, CW, h, 'violet')
    d.icon('dashboard', M + 20, y + 14, 'violet')
    d.text(M + 50, y + 32, 'Your team, at a glance', 'h')
    d.tag(W - M - 16, y + 30, 'LIVE-HOST CAPTURE', 'violet', anchor='end')
    d.screenshot('dsh-dispatch-queue.png', M + 12, y + 48, shot_w)
    tx, room = M + 254, CW - 270
    facts = [
        ('clock', 'Allowances', ['5h + weekly use;', 'dual agy groups.'], 'warm'),
        ('terminal', 'Real queue order', ['Running, queued,', 'or waiting for quota.'], 'blue'),
        ('branch', 'Steer the task', ['Move waiting work;', 'change the next model', 'where allowed.'], 'violet'),
        ('gate', 'Set its budgets', ['Deadline, retries', 'and quota resumes.'], 'warm'),
        ('clipboard', 'Open the brief', ['Read the task and', 'appended instructions.'], 'slate'),
        ('receipt', 'See the receipts', ['Report status and', 'notification delivery', 'shown separately.'], 'green'),
    ]
    for i, (icon, title, rows, role) in enumerate(facts):
        yy = y + 68 + i * 112
        d.icon(icon, tx, yy, role, size=24)
        d.text(tx, yy + 42, title, 'b')
        fits(title, 'b', room, 'queue title')
        d.lines(tx, yy + 61, room, rows, cls='m', lh=18, where='queue detail')
    d.text(M + 20, y + h - 20, 'Existing screenshot · open the full-size capture below', 'm', fill=MUT)
    top = y + h
    y = top + 76
    d.place(0, y - 26, merge + 12, top)

    d.section(y - 12, '04 · THE REPO TASK SHIPS WHAT YOU REQUESTED')
    h = 138
    d.card(M, y, CW, h, 'green')
    xs, cw = columns(3, gap=18, x0=M + 16, w=CW - 32)
    for i, (x, (icon, name, sub)) in enumerate(zip(xs, (
            ('branch', 'Branch + PR', 'own worktree'),
            ('ci', 'Required CI', 'all gates pass'),
            ('commit', 'Squash merge', 'review the diff')))):
        d.icon(icon, x + cw / 2 - 16, y + 18, 'green', size=32)
        d.text(x + cw / 2, y + 77, name, 'b', anchor='middle')
        d.text(x + cw / 2, y + 100, sub, 'm', anchor='middle', fill=MUT)
        fits(name, 'b', cw, 'repo step')
        fits(sub, 'm', cw, 'repo sub')
        if i:
            d.wire(f'M{x - 16:g} {y + 34:g}H{x - 3:g}', pulses=(i * .4,), dur=1.2, kind='gate')
    top = y + h
    y = top + 54
    d.down(W / 2, top, y, pulses=(0,), kind='gate')
    h = 92
    d.card(M, y, CW, h, 'green', tint=True)
    d.logo('clawock', M + 20, y + 18, size=40)
    d.text(M + 74, y + 38, 'Merged → live on your host', 'h')
    d.text(M + 74, y + 63, 'refresh_live.sh applies the checked change', 'm', fill=MUT)
    fits('refresh_live.sh applies the checked change', 'm', CW - 94, 'live')
    top = y + h
    y = top + 76
    d.down(W / 2, top, y - 38, pulses=(0, 1.1), kind='deliver')

    d.section(y - 12, '05 · HEAR BACK, EVEN AFTER YOU LEAVE')
    h = 160
    d.card(M, y, CW, h, 'blue')
    d.icon('chat', M + 20, y + 16, size=30)
    d.icon('plane', M + 58, y + 16, size=30)
    d.text(M + 104, y + 38, 'WeChat + Telegram', 'h')
    d.lines(M + 20, y + 74, CW - 40,
            ['Final report: what changed, what passed, what is live.',
             'Best-effort sends; the panel shows each receipt.',
             'If unfinished, inspect the log or retry its session.'], cls='m', where='result')
    d.text(M + 20, y + 144, 'Task outcome ≠ message delivery', 'm', fill=ROLE['warm'])
    return d.render(y + h + M)


# ---------------------------------------------------------------------------
def architecture():
    """site/assets/architecture.svg — the KCNyu live desk: argue, gate, publish, settle, loop."""
    d = D('KCNyu live investment instance built with clawock contracts',
          'This is the KCNyu deployment, not the reusable clawock product architecture. Python '
          'assembles one immutable evidence pack. OpenClaw agents run four analyst lenses, a bull '
          'case, a bear case and three risk voices, and a judge names the strategy frame and writes '
          'plan.json. A Python decision contract checks one daily action per market and ticker, and '
          'flags any risk breach the plan ignores, before the ledger, brief and dashboard publish '
          'it. On the return path code triggers each call against canonical unadjusted daily bars, '
          'groups repeated calls into episodes, grades them against a directional baseline and '
          'publishes the scorecard, which feeds the next brief.')
    y = d.header('KCNYU LIVE DESK · HK + US',
                 ['How this deployment turns', 'a claim into a public record'],
                 ['OpenClaw argues the call. Code gates it, the', 'bars settle it, and the score feeds tomorrow.'],
                 [('python', 'green'), ('agent · LLM', 'slate'), ('settle · grade', 'blue'),
                  ('gate', 'warm')], title_lh=34)
    RAIL = W - M - 18          # the return loop runs up the right edge
    IW = CW - 42              # inner column, leaving room for the loop
    y += 30
    d.flow(y - 12)
    d.section(y, '01 · EVIDENCE')
    y += 14
    ey = y
    h = 118
    d.card(M, y, IW, h, 'green')
    d.icon('pack', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Evidence pack', 'h')
    d.tag(M + IW - 16, y + 30, 'PYTHON', 'green', anchor='end')
    d.text(M + 20, y + 54, [('context.json', INK), (' — reconciled, immutable', MUT)], 'm')
    xs, cw = columns(4, gap=6, x0=M + 16, w=IW - 32)
    for x, label in zip(xs, ('book', 'market', 'risk', 'events')):
        d.chip(x, y + 72, cw, label)
    top = y + h
    y = top + 44
    d.section(y - 12, '02 · DECISION ROOM')
    d.down(M + IW / 2, top, y, pulses=(0,), kind='data', carry='pack')
    h = 74
    d.card(M, y, IW, h, 'slate')
    d.icon('lens', M + 20, y + 12, 'slate')
    d.text(M + 50, y + 30, 'Four analyst lenses', 'h')
    d.tag(M + IW - 16, y + 28, 'LLM', 'slate', anchor='end')
    d.text(M + 20, y + 54, 'fundamental · technical · sentiment · sector', 'm', fill=MUT)
    fits('fundamental · technical · sentiment · sector', 'm', IW - 36, 'lenses')
    top = y + h
    y = top + 44
    xs, cw = columns(3, gap=10, x0=M, w=IW)
    fork = [('Bull case', 'hold / add', 'green'), ('Bear case', 'trim / cut', 'warm'),
            ('Risk voices', 'three of them', 'slate')]
    h = 112
    for i, (x, (name, body, role)) in enumerate(zip(xs, fork)):
        d.curve(M + IW / 2, top, x + cw / 2, y, pulses=(i * .5,), dur=1.8, kind='decision',
                carry=('up', 'down', 'shield')[i])
        d.card(x, y, cw, h, role)
        fits(name, 'h', cw - 24, 'fork')
        d.icon({'Bull case': 'up', 'Bear case': 'down', 'Risk voices': 'shield'}[name], x + 16, y + 14, role)
        d.text(x + 16, y + 64, name, 'h')
        d.text(x + 16, y + 88, body, 'm', fill=MUT)
    top = y + h
    y = top + 48
    for i, x in enumerate(xs):
        d.curve(x + cw / 2, top, M + IW / 2, y, pulses=(i * .5 + .3,), dur=1.8, kind='decision',
                carry=('up', 'down', 'shield')[i])
    h = 96
    d.card(M, y, IW, h, 'slate')
    d.icon('judge', M + 20, y + 14, 'slate')
    d.text(M + 50, y + 32, 'Judge', 'h')
    d.tag(M + IW - 16, y + 30, 'LLM', 'slate', anchor='end')
    d.lines(M + 20, y + 58, IW - 36, ['Names the strategy frame of each call:',
                                      [('action · trigger · confidence → plan.json', MUT)]], lh=21, where='judge')
    top = y + h
    y = top + 50
    d.turn(M + IW / 2, top, first=y - 26, enter=y + 28, pulses=(0, 1.6), kind='decision')
    d.section(y - 14, '03 · DECISION CONTRACT')
    h = 134
    d.card(M, y, IW, h, 'green')
    d.icon('checks', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Code gate', 'h')
    d.tag(M + IW - 16, y + 30, 'PYTHON', 'green', anchor='end')
    d.bullets(M + 22, y + 62, IW - 40, ['plan.json schema: fields, enums, confidence',
                                        'One daily action per market and ticker',
                                        'A risk breach the plan ignores is flagged'], role='green')
    top = y + h
    y = top + 48
    xs, cw = columns(3, gap=10, x0=M, w=IW)
    pubs = [('Ledger', 'daily plan'), ('Brief', 'same plan'), ('Dashboard', 'same plan')]
    h = 106
    for i, (x, (name, body)) in enumerate(zip(xs, pubs)):
        d.curve(M + IW / 2, top, x + cw / 2, y, pulses=(i * .5,), dur=1.8, kind='deliver',
                carry=('record', 'sunrise', 'dashboard')[i])
        d.card(x, y, cw, h, 'blue')
        d.icon(('record', 'sunrise', 'dashboard')[i], x + 16, y + 12)
        d.text(x + 16, y + 60, name, 'h')
        fits(body, 'm', cw - 20, 'pub')
        d.text(x + 12, y + 84, body, 'm', fill=MUT)
    top = y + h
    y = top + 48
    d.text(xs[0] + cw / 2 + 14, y - 14, '04 · SETTLE IN THE OPEN', 'kick', fill=FAINT)
    d.down(xs[0] + cw / 2, top, y, pulses=(0,), kind='data', carry='record')
    steps = [('Record', 'the model submits; it never grades itself'),
             ('Trigger', 'canonical unadjusted daily bars, per market'),
             ('Group', 'repeat calls of one strategy = one episode'),
             ('Grade', 'code scores it against a directional baseline'),
             ('Public scorecard', 'ungradeable calls stay visible in coverage')]
    h = 30 + len(steps) * 46
    d.card(M, y, IW, h, 'blue')
    for i, (name, body) in enumerate(steps):
        yy = y + 34 + i * 46
        d.icon(('record', 'candles', 'sector', 'balance', 'dashboard')[i], M + 20, yy - 16, size=20)
        d.text(M + 52, yy, name, 'b')
        fits(body, 'm', IW - 70, 'settle')
        d.text(M + 52, yy + 20, body, 'm', fill=MUT)
        if i:
            d.add(f'<path d="M{M + 30:g} {yy - 30:g}V{yy - 18:g}" stroke="{LINE}" stroke-width="1.5"/>')
    bottom = y + h
    # the loop: the scorecard feeds the next brief's evidence
    # Up the second column's rail, over both columns, down the first one's.
    x1, yb = d.at(M + IW, bottom - 30)
    r1, over = d.at(RAIL, 0)[0], d.top - 12
    d.page_wire(f'M{x1:g} {yb:g}H{r1 - 8:g}Q{r1:g} {yb:g} {r1:g} {yb - 8:g}V{over + 8:g}'
                f'Q{r1:g} {over:g} {r1 - 8:g} {over:g}H{RAIL + 8:g}Q{RAIL:g} {over:g} {RAIL:g} {over + 8:g}'
                f'V{ey + 24:g}Q{RAIL:g} {ey + 32:g} {RAIL - 8:g} {ey + 32:g}H{M + IW + 4:g}',
                pulses=(0, 3.5), dur=7, kind='feedback', carry=('dashboard', None))
    ty = d.top + (yb - d.top) / 2 - d.dy
    d.add(f'<text x="{W - M - 2:g}" y="{ty:g}" class="kick" fill="{ROLE["blue"]}" '
          f'transform="rotate(90 {W - M - 2:g} {ty:g})" text-anchor="middle">FEEDS THE NEXT BRIEF</text>')
    return d.render(bottom + M)


# ---------------------------------------------------------------------------
def decision_pipeline():
    """site/assets/decision-pipeline.svg — README hero: one trading day, raw data to a graded call."""
    d = D('clawock decision pipeline — collect, compute and gate, debate, deliver, settle and calibrate',
          'Every trading day Python collects quotes through ordered fallback chains (HK Tencent plus '
          'Eastmoney, then stooq, then yfinance; US through a seven-route chain; USD/HKD Frankfurter, '
          'exchangerate.host, Yahoo), SEC and HKEX filings, Eastmoney capital flow, bilingual news, '
          'Reddit and influencer sentiment, and macro and catalyst calendars. It reconciles the book, '
          'computes portfolio risk (beta, volatility, drawdown), per-leg concentration, the leverage '
          'regime dial, quant factors, cross-sectional ranks and peer residuals. Validated factor '
          'authority requires a bootstrap interval clear of 50%; prospective activation and capped '
          'exploration have separate rules. Code gates hold risk caps, the entry gate, earnings '
          'quality, thesis drift and the news evidence graph. A preflight hands the agents one context '
          'pack; four analyst lenses, a bull and a bear who must disagree, three risk voices and a judge '
          'write plan.json. A postflight checks competing actions, books the plan in memory/decisions.jsonl, renders the '
          'brief card, sends WeChat and Telegram and publishes the dashboard. Python then records what '
          'was executed (mark-followed), settles each episode on canonical bars, calibrates confidence, '
          'replays a shadow portfolio against buy and hold and publishes the scorecard, which the next '
          "brief reads. In dsh, Decision Mind shows real fills beside their plans and T+1 verdicts; "
          "the trader can ask a follow-up and record a conversation verdict. Execution stays human, "
          "the trace is read-only, and the model never grades itself.")
    d.logo('clawock', d.pw - M - 34, 26)
    y = d.header('EVERY TRADING DAY · HK + US',
                 ['Raw market data in,', 'graded decisions out'],
                 ['Python collects, computes, gates and settles;',
                  'the agents only argue over the pack it assembles.'],
                 [('fetch · deliver', 'blue'), ('python · code gate', 'green'), ('agents · LLM', 'slate'),
                  ('never self-graded', 'warm')], title_lh=34)

    # 01 collect
    y += 34
    d.flow(y - 12)
    d.section(y, '01 · BEFORE OPEN / THE DATA ARRIVES')
    y += 14
    h = 354
    d.card(M, y, CW, h, 'blue')
    d.icon('layers', M + 20, y + 14)
    d.text(M + 50, y + 32, 'Your HK + US book wakes up', 'h')
    d.text(M + 20, y + 56,
           f'{INFORMATION_MODULES} modules · {INFORMATION_LAYERS} layers · '
           'deterministic collection', 'm', fill=MUT)
    xs, cw = columns(3, gap=10, x0=M + 16, w=CW - 32)
    sources = [('market', 'Quotes + FX', 'Tencent/Nasdaq'),
               ('filing', 'SEC · HKEX', 'filings'),
               ('bars', 'Capital flow', 'Eastmoney'),
               ('news', 'Bilingual news', 'Google/Finnhub'),
               ('pulse', 'Sentiment', 'Reddit · radar'),
               ('calendar', 'Macro + events', 'calendars')]
    for i, (icon, name, source) in enumerate(sources):
        x, yy = xs[i % 3], y + 70 + (i // 3) * 100
        d.add(f'<rect x="{x:g}" y="{yy:g}" width="{cw:g}" height="90" rx="9" '
              f'fill="{TINT["blue"]}"/>')
        d.icon(icon, x + 12, yy + 10, size=24)
        d.text(x + 12, yy + 51, name, 'b')
        d.text(x + 12, yy + 70, source, 'm', fill=MUT)
        fits(name, 'b', cw - 20, 'source tile')
        fits(source, 'm', cw - 20, 'source origin')
    d.lines(M + 20, y + 297, CW - 36,
            ['Ordered quote / FX fallback; one Eastmoney gateway.',
             'An empty fetch keeps the prior value.'], cls='m', lh=19, where='collect note')
    top = y + h
    y = top + 76
    d.down(W / 2, top, y - 36, pulses=(0, 1.1), kind='data', carry='layers')

    # 02 compute and gate
    d.section(y - 12, '02 · BEFORE THE CALL / FACTORS + GATES')
    blocks = [('Factors + risk', 'PYTHON', [
                  ('reconcile', 1, 'money and FX must balance'),
                  ('portfolio-risk', 1, 'β · volatility · drawdown'),
                  ('concentration', 0, 'HHI + top-2, per leg'),
                  ('regime', 1, 'trend × volatility leverage dial'),
                  ('quant', 1, 'trend, momentum, risk factors'),
                  ('cross-factor', 1, 'sector-neutral ranks'),
                  ('peer-residual', 1, 'move vs curated peers')]),
              ('Gates', 'CODE, NOT PROSE', [
                  ('risk', 1, 'caps + a durable breach ledger'),
                  ('entry-gate', 1, 'a new name, before research'),
                  ('earnings', 1, 'quality from ≥4 periods'),
                  ('thesis', 1, 'moves only on new evidence'),
                  ('news-evidence', 1, 'expiring event graph'),
                  ('adds', 0, 'two independent evidence families')])]
    for i, (name, tag, rows) in enumerate(blocks):
        h = 56 + len(rows) * 22 + (78 if i == 0 else 0)
        d.card(M, y, CW, h, 'green')
        d.icon('factor' if i == 0 else 'gate', M + 20, y + 14, 'green')
        d.text(M + 50, y + 32, name, 'h')
        d.tag(W - M - 16, y + 30, tag, 'green', anchor='end')
        for j, (key, cmd, what) in enumerate(rows):
            yy = y + 60 + j * 22
            if cmd:
                d.text(M + 20, yy, key, 'code', fill=ROLE['green'])
            else:
                d.text(M + 20, yy, key, 'code', fill=MUT)
            fits(key, 'code', 146, 'compute key')
            fits(what, 'm', CW - 36 - 150, 'compute what')
            d.text(M + 170, yy, what, 'm')
        if i == 0:
            d.mini_charts(M + 20, y + h - 62, CW - 40)
            top = y + h
            y = top + 24
    top = y + h
    y = top + 24
    h = 104
    d.card(M, y, CW, h, 'green', tint=True)
    d.icon('gate', M + 20, y + 13, 'green')
    d.text(M + 50, y + 31, [('Backtest gate', INK)], 'b')
    d.tag(W - M - 16, y + 30, 'BEFORE IT COUNTS', 'green', anchor='end')
    d.lines(M + 20, y + 58, CW - 36,
            ['validated authority: bootstrap CI clears 50%',
             'prospective activation ≠ capped exploration'],
            cls='m', lh=24, where='backtest')
    top = y + h
    # preflight is a step in the flow, so it is drawn as one: the connector
    # arrives at a node and the next one leaves from it. As a bare label it sat
    # in the path with a line stopping short above it.
    y = top + 66
    d.add(f'<rect x="92" y="{y - 22:g}" width="{W - 184}" height="36" rx="10" fill="#ffffff" '
          f'stroke="{CARD_STROKE}"/>')
    d.text(W / 2 + 12, y + 2, [('preflight', ROLE['green']), (' → one pack per run', MUT)],
           'm', anchor='middle')
    fits('preflight → one pack per run', 'm', W - 184 - 56, 'preflight label')
    d.icon('seal', 106, y - 14, 'green', size=20)
    loop_y = y - 4
    d.down(W / 2, top, y - 22, pulses=(0,), kind='gate')
    top = y + 14
    node = d.at(W / 2, top)
    y = top + 76
    d.turn(W / 2, top, first=y - 26, enter=y + 28, leave=(W - 92, loop_y), tail=40,
           pulses=(0, 1.6), kind='data', carry='pack')

    # 03 decide
    d.section(y - 12, '03 · YOUR MORNING PLAN / DEBATE')
    h = 510
    d.card(M, y, CW, h, 'slate')
    d.logo('openclaw', M + 16, y + 12, size=30)
    d.text(M + 56, y + 32, 'Swarm debate', 'h')
    d.tag(W - M - 16, y + 30, 'LLM · READ ONLY', 'slate', anchor='end')
    d.text(M + 20, y + 62, 'four analyst lenses', 'm', fill=MUT)
    ix, iw = M + 16, CW - 32
    lx, lw = columns(2, gap=18, x0=ix, w=iw)
    for i, (name, icon) in enumerate(zip(('fundamental', 'technical', 'sentiment', 'sector'),
                                         ('lens', 'factor', 'pulse', 'sector'))):
        d.chip(lx[i % 2], y + 74 + (i // 2) * 48, lw, name, icon=icon, h=36)
    ry = y + 172
    d.down(W / 2, ry, ry + 30, pulses=(0,), dur=1.6, kind='decision')
    bx, bw = columns(2, gap=18, x0=ix, w=iw)
    by = ry + 42
    for x, (name, role, sub) in zip(bx, (('Bull', 'green', 'builds the case for'),
                                         ('Bear', 'warm', 'attacks the consensus'))):
        d.add(f'<rect x="{x:g}" y="{by:g}" width="{bw:g}" height="70" rx="10" fill="{TINT[role]}" '
              f'stroke="{CARD_STROKE}"/>')
        d.text(x + 14, by + 26, [(name, ROLE[role])], 'h')
        d.icon('up' if name == 'Bull' else 'down', x + bw - 36, by + 12, role)
        fits(sub, 'm', bw - 24, 'bull bear')
        d.text(x + 14, by + 50, sub, 'm', fill=MUT)
    d.text(W / 2, by + 94, [('must disagree on at least one position', ROLE['warm'])], 'm', anchor='middle')
    vy = by + 110
    d.down(W / 2, vy, vy + 30, pulses=(.5,), dur=1.6, kind='decision')
    d.text(M + 20, vy + 56, 'three risk voices', 'm', fill=MUT)
    vx, vw = columns(3, gap=18, x0=ix, w=iw)
    for x, name in zip(vx, ('aggressive', 'conservative', 'neutral')):
        d.add(f'<rect x="{x:g}" y="{vy + 68:g}" width="{vw:g}" height="56" rx="9" fill="{CHIP}" stroke="{CARD_STROKE}"/>')
        d.text(x + vw / 2, vy + 113, name, 'm', anchor='middle')
        d.icon({'aggressive': 'up', 'conservative': 'shield', 'neutral': 'even'}[name],
               x + vw / 2 - 9, vy + 74, 'slate', size=18)
    jy = vy + 158
    d.icon('judge', M + 20, jy - 17, 'slate', size=22)
    d.text(M + 50, jy, [('Judge', INK), (' names the strategy frame → ', MUT), ('plan.json', ROLE['slate'])],
           'b')
    fits('Judge names the strategy frame → plan.json', 'b', CW - 66, 'judge')
    top = y + h
    y = top + 76
    d.down(W / 2, top, y - 36, pulses=(0, 1.1), kind='decision')

    # 04 deliver
    d.section(y - 12, '04 · THROUGH THE SESSION / REACH YOUR PHONE')
    h = 118
    d.card(M, y, CW, h, 'green')
    d.icon('checks', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Postflight', 'h')
    d.tag(W - M - 16, y + 30, 'PYTHON', 'green', anchor='end')
    d.lines(M + 20, y + 58, CW - 36, [[('checks one action per ticker, writes', INK)],
                                      [('decisions.jsonl', ROLE['green']), (', renders the card', INK)]],
            lh=21, where='postflight')
    top = y + h
    y = top + 56
    xs, cw = columns(3, gap=18)
    outs = [('Brief card', ['same plan', 'in reports', 'and cards']),
            ('Your phone', ['WeChat +', 'Telegram,', '+ watchdog']),
            ('Dashboard', ['data-plane', 'branch, polled', 'every 60 s'])]
    h = 160
    for i, (x, (name, body)) in enumerate(zip(xs, outs)):
        d.curve(W / 2, top, x + cw / 2, y, pulses=(i * .5,), dur=1.8, kind='deliver',
                carry=('sunrise', None, 'dashboard')[i])
        d.card(x, y, cw, h, 'blue')
        d.text(x + 16, y + 30, name, 'h')
        d.lines(x + 16, y + 57, cw - 24, body, cls='m', lh=21, where='deliver')
        if i == 0:
            d.icon('sunrise', x + 16, y + 118, size=26)
        elif i == 1:
            d.icon('chat', x + 16, y + 118, size=26)
            d.icon('plane', x + 52, y + 118, size=26)
        else:
            d.icon('dashboard', x + 16, y + 118, size=26)
    top = y + h
    y = top + 76
    d.down(W / 2, top, y - 36, pulses=(0, 1.1), kind='money')

    # 05 settle and calibrate
    d.section(y - 12, '05 · AFTER THE SESSION / GRADE THE CALL')
    h = 284
    d.card(M, y, CW, h, 'green')
    d.icon('balance', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Graded by code', 'h')
    d.tag(M + 20, y + 61, 'THE MODEL NEVER SCORES', 'warm')
    rows = [('mark-followed', 'what was actually executed'),
            ('settle', 'canonical bars, per episode'),
            ('calibrate', 'beta-binomial, earlier dates only'),
            ('shadow', 'followed calls vs buy-and-hold'),
            ('scorecard', 'public, losses included')]
    sweep(d, M + 12, y + 78, CW - 24, len(rows), lh=28)
    for i, (cmd, what) in enumerate(rows):
        yy = y + 97 + i * 28
        d.icon({'mark-followed': 'followed', 'settle': 'balance', 'calibrate': 'factor',
                'shadow': 'replay', 'scorecard': 'dashboard'}[cmd], M + 20, yy - 15, 'green', size=18)
        d.text(M + 46, yy, cmd, 'code', fill=ROLE['green'])
        fits(what, 'm', CW - 36 - 160, 'settle what')
        d.text(M + 180, yy, what, 'm')
    d.add(f'<path d="M{M + 20:g} {y + 238:g}H{W - M - 16:g}" stroke="{CARD_STROKE}"/>')
    d.text(M + 20, y + 264, [('↺ ', ROLE['blue']), ('tomorrow’s brief reads the record', MUT)], 'm')
    fits('↺ tomorrow’s brief reads the record', 'm', CW - 36, 'loop note')
    # the loop: the settled record returns to the next run's preflight
    # Across to the first column, under everything it draws, and up into the
    # preflight node from below.
    x1, y1 = d.at(M, y + 256)
    y1 = max(y1, node[1] + 22)
    d.page_wire(f'M{x1:g} {y1:g}H{node[0] + 8:g}Q{node[0]:g} {y1:g} {node[0]:g} {y1 - 8:g}V{node[1] + 4:g}',
                pulses=(0,), dur=4.5, kind='feedback', carry='record')
    d.bottoms.append(y1 + 4)
    # dsh is the interactive view of the same real fills, not an execution engine.
    top = y + h
    y = top + 76
    d.down(W / 2, top, y - 36, pulses=(0,), kind='money')
    d.section(y - 12, '06 · BACK AT YOUR DESK / ASK WHY')
    h = 138
    d.card(M, y, CW, h, 'violet')
    d.logo('deepseek-harness', M + 20, y + 16, size=36)
    d.text(M + 70, y + 38, 'dsh · Decision Mind', 'h')
    d.lines(M + 20, y + 71, CW - 40,
            ['Open a real fill: plan → execution → T+1 → P&L.',
             'Ask a follow-up in chat; record the new verdict.',
             'The trace stays read-only. You place the orders.'], cls='m', where='dsh loop')
    # The first column ends at the preflight; the room under the return line holds
    # the same day as a clock strip instead of another box-and-arrow run.
    foot = d.at(0, y + h)[1]
    group, dx, dy = d.group, d.dx, d.dy
    d.group, d.dx, d.dy = None, 0, 0
    _day_strip(d, M, foot - 198, CW, 198)
    assert foot - 198 >= y1 + 24, 'the day strip needs room under the return line'
    d.group, d.dx, d.dy = group, dx, dy
    return d.render(y + h + M)


def _day_strip(d, x, y, w, h):
    """One HKT day of scheduled runs, from config/cron-schedules.json (New York summer time)."""
    d.card(x, y, w, h, 'blue')
    d.icon('clock', x + 20, y + 14)
    d.text(x + 50, y + 32, 'Host cron · US summer', 'h')
    d.tag(x + w - 16, y + 30, 'HKT', 'blue', anchor='end')
    bx, bw, by, bh = x + 20, w - 40, y + 54, 24
    at = lambda hour: bx + bw * hour / 24
    d.add(f'<rect x="{bx:g}" y="{by:g}" width="{bw:g}" height="{bh}" rx="6" fill="{CHIP}" stroke="{CARD_STROKE}"/>')
    for a, b, role in ((9.5, 16, 'blue'), (21.5, 24, 'slate'), (0, 4, 'slate')):
        d.add(f'<rect x="{at(a):g}" y="{by:g}" width="{at(b) - at(a):g}" height="{bh}" rx="6" '
              f'fill="{ROLE[role]}" fill-opacity=".2"/>')
    checkins = ([h_ + m for h_ in (10, 11, 14, 15, 22, 23, 0, 1, 2) for m in (.05, .55)])
    for t in checkins:
        d.add(f'<path d="M{at(t):g} {by + 7:g}V{by + bh - 7:g}" stroke="{ROLE["slate"]}" stroke-width="1.5" '
              f'stroke-linecap="round"/>')
    for t in (9.55, 12.05, 13.55, 16.17, 21.55, 4.05):
        d.add(f'<circle cx="{at(t):g}" cy="{by + bh / 2:g}" r="4" fill="{ROLE["blue"]}" stroke="#ffffff"/>')
    d.add(f'<circle cx="{at(8.05):g}" cy="{by + bh / 2:g}" r="6" fill="{ROLE["green"]}" stroke="#ffffff" '
          f'stroke-width="1.5"/>')
    d.add(f'<circle cx="{at(3):g}" cy="{by + bh / 2:g}" r="4" fill="{ROLE["violet"]}" stroke="#ffffff"/>')
    for hour in range(0, 25, 4):
        d.text(at(hour), by + bh + 18, f'{hour:02d}', 'code', anchor='middle', fill=FAINT)
    rows = [[('dot', 'green', 'brief 08:03'), ('dot', 'blue', 'session reports'), ('tick', 'slate', 'check-ins')],
            [('band', 'blue', 'HK session'), ('band', 'slate', 'US session'), ('dot', 'violet', 'memory 03:00')]]
    for i, row in enumerate(rows):
        lx, ly = bx, by + bh + 46 + i * 22
        for kind, role, label in row:
            if kind == 'dot':
                d.add(f'<circle cx="{lx + 5:g}" cy="{ly - 5:g}" r="4.5" fill="{ROLE[role]}"/>')
            elif kind == 'tick':
                d.add(f'<path d="M{lx + 5:g} {ly - 10:g}V{ly:g}" stroke="{ROLE[role]}" stroke-width="1.5" '
                      f'stroke-linecap="round"/>')
            else:
                d.add(f'<rect x="{lx:g}" y="{ly - 10:g}" width="10" height="10" rx="2.5" fill="{ROLE[role]}" '
                      f'fill-opacity=".3"/>')
            d.text(lx + 16, ly, label, 'm', fill=MUT)
            lx += bw / 3
            fits(label, 'm', bw / 3 - 22, 'day legend')
    note = 'Check-ins every 30 min · US slots follow New York DST'
    d.text(bx, by + bh + 46 + 44, note, 'm', fill=FAINT)
    fits(note, 'm', bw, 'day note')

def _wrap(row, cls, room, scale=1):
    # A separator stays with the word before it: no line opens on "·" or "/".
    tokens = []
    for word in row.split():
        if word in ('·', '/', '+', '→') and tokens:
            tokens[-1] += ' ' + word
        else:
            tokens.append(word)
    lines = ['']
    for word in tokens:
        candidate = f'{lines[-1]} {word}'.strip()
        if lines[-1] and width(candidate, cls) * scale > room:
            lines.append(word)
        else:
            lines[-1] = candidate
    return lines


def _words(d, x, y, room, rows, cls='m', lh=21, scale=1, anchor='start', fill=MUT):
    """Wrap labels into `room`, balancing the lines so none ends on a stray word."""
    for row in rows:
        lines = _wrap(row, cls, room, scale)
        # The narrowest measure that still takes this many lines evens them out.
        even = room
        while even > 40 and len(_wrap(row, cls, even - 6, scale)) == len(lines):
            even -= 6
        for line in _wrap(row, cls, even, scale):
            d.text(x, y, line, cls, anchor=anchor, fill=fill)
            y += lh
    return y


def _panel(d, x, y, w, h, role, icon, title, tag=None, tint=False):
    """A titled pane: glyph, heading and an optional role tag on one baseline."""
    d.card(x, y, w, h, role, tint=tint)
    d.icon(icon, x + 20, y + 14, role)
    d.text(x + 50, y + 32, title, 'h')
    room = w - 66
    if tag:
        room -= d.tag(x + w - 16, y + 30, tag, role, anchor='end') + 10
    fits(title, 'h', room, f'panel {title}')
    return y + 62


def rsi_loop():
    """site/assets/rsi-loop.svg — the whole loop on one page, and who owns each step."""
    d = D('clawock on one page: the whole decision loop and who owns each step',
          'One poster of the whole loop. Eight source layers arrive through ordered fallback '
          'routes; Python reconciles the book and certifies one context pack; the agent you '
          'already run argues a bull and a bear case over it; code holds risk limits, currency '
          'rules and evidence requirements; one daily plan feeds cards and dashboard. The US T+0 exception lasts up to five minutes. You place orders. Code '
          'settles every call as a win, a loss or ungradeable; history, earlier-date calibration '
          'and verified scoring inputs inform the next brief. Evidence rules require named review. No promise of returns.')
    y = d.header('CLAWOCK · THE WHOLE LOOP ON ONE PAGE',
                 ['One stock book. Every step of the loop,', 'and who owns it.'],
                 ['Sources in, an argued decision out, code settles it,',
                  'and the record opens the next judgment.'],
                 [('data · sources', 'blue'), ('python · code gates', 'green'), ('agents · LLM', 'slate'),
                  ('opposing case · limits', 'warm'), ('what returns', 'violet')])
    d.logo('clawock', d.pw - M - 44, 30, 44)
    full, gap = d.pw - 2 * M, 24

    # --- row A: what comes in, and which agent carries it -------------------
    y += 44
    ah, aw = 300, 632
    ax2, aw2 = M + aw + gap, full - aw - gap
    d.section(y - 12, '01 · INFORMATION IN')
    top = _panel(d, M, y, aw, ah, 'blue', 'layers', 'Eight source layers', 'HK + US')
    layers = [('market', 'Quotes + FX', 'Tencent, Nasdaq'), ('filing', 'Filings', 'SEC · HKEX'),
              ('bars', 'Capital flow', 'Eastmoney'), ('news', 'News', 'two languages'),
              ('calendar', 'Macro + mood', 'calendars'), ('factor', 'Quant + risk', 'price history'),
              ('book', 'Your book', 'your ledger'), ('replay', 'Backtest', 'local bars')]
    xs, cw = columns(4, gap=8, x0=M + 16, w=aw - 32)
    for i, (icon, name, origin) in enumerate(layers):
        x, yy = xs[i % 4], top + (i // 4) * 84
        role = 'blue' if i < 5 else 'green'
        d.add(f'<rect x="{x:g}" y="{yy:g}" width="{cw:g}" height="76" rx="9" fill="{TINT[role]}"/>')
        d.icon(icon, x + 12, yy + 9, role, size=20)
        d.text(x + 12, yy + 48, name, 'b')
        d.text(x + 12, yy + 66, origin, 'm', fill=MUT)
        fits(name, 'b', cw - 20, 'layer')
        fits(origin, 'm', cw - 20, 'layer origin')
    d.icon('fx', M + 20, top + 176, 'blue', size=18)
    d.lines(M + 48, top + 190, aw - 68,
            ['Every quote has an ordered fallback route.',
             [('A failed source says “not fetched”, never “no news”.', MUT)]], cls='m', where='fallback')

    d.section(y - 12, 'ANY HARNESS', x=ax2)
    top = _panel(d, ax2, y, aw2, ah, 'slate', 'terminal', 'Your agent', 'LLM')
    agents = [('claude-code', 'Claude Code'), ('codex', 'Codex'), ('openclaw', 'OpenClaw'),
              ('deepseek-harness', 'DeepSeek Harness'), ('antigravity', 'Antigravity'),
              ('any-cli', 'Your own CLI')]
    for i, (logo, name) in enumerate(agents):
        yy = top - 8 + i * 34
        d.logo(logo, ax2 + 20, yy, 28)
        d.text(ax2 + 60, yy + 19, name, 'b')
    d.text(ax2 + 20, y + ah - 18, 'keeps its model · memory · tools', 'm', fill=MUT)
    fits('keeps its model · memory · tools', 'm', aw2 - 36, 'agent note')

    # --- row B: the pack, then the argument over it ---------------------------
    a_bottom = y + ah
    y = a_bottom + 48
    bh, bw = 322, 400
    bx2, bw2 = M + bw + gap, full - bw - gap
    d.down(M + 330, a_bottom, y, pulses=(0, 1.1), kind='data', carry='layers')
    d.down(ax2 + aw2 / 2, a_bottom, y, pulses=(.5,), kind='task')
    d.section(y - 12, '02 · PYTHON BUILDS THE PACK')
    top = _panel(d, M, y, bw, bh, 'green', 'seal', 'Certified context', 'PYTHON')
    rows = [('reconcile', ['money and FX must balance']), ('risk', ['β · volatility · drawdown']),
            ('factors', ['trend · momentum · ranks']), ('backtest', ['bootstrap CI clears 50%']),
            ('certify', ['hashes pin what was read'])]
    sweep(d, M + 12, top - 16, bw - 24, len(rows))
    for i, (key, values) in enumerate(rows):
        d.text(M + 20, top + i * 22, key, 'code', fill=ROLE['green'])
        fits(values[0], 'm', bw - 36 - 112, 'pack row')
        d.text(M + 132, top + i * 22, values[0], 'm')
    d.mini_charts(M + 20, top + 132, bw - 40)
    d.chip(M + 16, y + bh - 46, bw - 32, 'one context pack per run', fill=ROLE['green'])

    d.section(y - 12, '03 · THE DEBATE', x=bx2)
    top = _panel(d, bx2, y, bw2, bh, 'slate', 'debate', 'Argue both sides', 'LLM · READ ONLY')
    xs, cw = columns(4, gap=6, x0=bx2 + 16, w=bw2 - 32)
    for x, lens in zip(xs, ('fundamental', 'technical', 'sentiment', 'sector')):
        d.chip(x, top - 12, cw, lens)
    xs, cw = columns(2, gap=44, x0=bx2 + 16, w=bw2 - 32)
    vy = top + 34
    for x, (icon, name, body, role) in zip(xs, (('up', 'Bull case', 'builds the case for', 'green'),
                                                ('down', 'Bear case', 'attacks the consensus', 'warm'))):
        d.add(f'<rect x="{x:g}" y="{vy:g}" width="{cw:g}" height="72" rx="9" fill="{TINT[role]}" '
              f'stroke="{ROLE[role]}" stroke-opacity=".18"/>')
        d.text(x + 14, vy + 30, [(name, ROLE[role])], 'h')
        d.text(x + 14, vy + 54, body, 'm', fill=MUT)
        d.icon(icon, x + cw - 36, vy + 12, role)
        fits(body, 'm', cw - 28, 'side')
    mid = bx2 + bw2 / 2
    d.wire(f'M{mid - 16:g} {vy + 28:g}H{mid + 14:g}', pulses=(0,), dur=1.6, kind='decision')
    d.wire(f'M{mid + 16:g} {vy + 46:g}H{mid - 14:g}', pulses=(.8,), dur=1.6, kind='alert')
    d.text(mid, vy + 96, [('must disagree on at least one position', ROLE['warm'])], 'm', anchor='middle')
    xs, cw = columns(3, gap=8, x0=bx2 + 16, w=bw2 - 32)
    for x, (icon, voice) in zip(xs, (('up', 'aggressive'), ('shield', 'conservative'), ('even', 'neutral'))):
        d.chip(x, vy + 112, cw, voice, icon=icon)
    d.icon('judge', bx2 + 20, y + bh - 42, 'slate', size=20)
    d.text(bx2 + 50, y + bh - 26, [('Judge', INK), (' names the strategy frame → plan', MUT)], 'm')
    d.wire(f'M{M + bw:g} {y + bh / 2:g}H{bx2 - 2:g}', pulses=(0, 1.2), kind='data')

    # --- row C: one wide band of limits, in three different shapes --------------
    b_bottom = y + bh
    y = b_bottom + 48
    ch = 286
    d.down(bx2 + bw2 / 2, b_bottom, y, pulses=(0, 1.3), kind='decision')
    d.section(y - 12, '04 · CODE HOLDS THE BOUNDARY')
    top = _panel(d, M, y, full, ch, 'green', 'gate', 'Code enforces stops / regime delever; *strategy exemptions apply.',
                 'PYTHON · UNIT-TESTED')
    cx, cw1 = M + 20, 330
    d.text(cx, top, 'RISK POLICY', 'kick', fill=ROLE['warm'])
    caps = [('single name >35%', 'review', .35), ('name / cluster caps', '100%', 1),
            ('ETF sleeve base cap', '100%', 1), ('HK sleeve', '× regime', .7),
            ('US portfolio β', '≤ 6.0', .6), ('ETF hard stop*', '−18%', .18)]
    for i, (label, limit, part) in enumerate(caps):
        yy = top + 30 + i * 32
        d.text(cx, yy, label, 'm')
        d.text(cx + cw1, yy, limit, 'b', anchor='end', fill=ROLE['warm'])
        d.add(f'<rect x="{cx}" y="{yy + 7}" width="{cw1}" height="5" rx="2.5" fill="{CHIP}"/>')
        d.add(f'<rect x="{cx}" y="{yy + 7}" width="{cw1 * part:g}" height="5" rx="2.5" '
              f'fill="{ROLE["warm"]}" fill-opacity=".5"/>')
    mx, mw = cx + cw1 + 28, 252
    rx_, rw = mx + mw + 28, M + full - 20 - (mx + mw + 28)
    for sep in (mx - 14, rx_ - 14):
        d.add(f'<path d="M{sep:g} {top - 10:g}V{y + ch - 22:g}" stroke="{CARD_STROKE}"/>')
    # What happens after a cap is crossed: a short track, not a fourth list.
    d.text(mx, top, 'WHEN A LIMIT BREAKS', 'kick', fill=ROLE['green'])
    track = [('Breach recorded with its age', INK), ('Same-risk adds freeze', INK),
             ('Strategy exemptions apply*', INK), ('Execution stays human', MUT)]
    d.add(f'<path d="M{mx + 7:g} {top + 32:g}V{top + 32 + 40 * (len(track) - 1):g}" stroke="{LINE}" '
          f'stroke-width="1.5"/>')
    for i, (label, fill) in enumerate(track):
        yy = top + 32 + i * 40
        last = i == len(track) - 1
        d.add(f'<circle cx="{mx + 7:g}" cy="{yy:g}" r="6" fill="{"#ffffff" if last else ROLE["green"]}" '
              f'stroke="{ROLE["green"]}" stroke-width="1.5"/>')
        d.text(mx + 26, yy + 5, label, 'm', fill=fill)
        fits(label, 'm', mw - 26, 'breach step')
    d.icon('gate', mx - 3, top + 176, 'green', size=20)
    d.text(mx + 26, top + 191, 'Unreconciled book: no push', 'm')
    fits('Unreconciled book: no push', 'm', mw - 26, 'breach footer')
    d.text(rx_, top, 'EVIDENCE', 'kick', fill=ROLE['blue'])
    # Each rule under the glyph of what it is about, as that thing is drawn elsewhere.
    for i, (icon, rule) in enumerate((('twin', 'Two evidence families per add'),
                                      ('candles', 'Price alone never moves a thesis'),
                                      ('layers', 'Two sources per published number'),
                                      ('down', 'No bear case, no publication'),
                                      ('shield', 'Unknown risk never reads green'))):
        yy = top + 36 + i * 38
        d.icon(icon, rx_, yy - 15, 'blue', size=20)
        d.text(rx_ + 30, yy, rule, 'm')
        fits(rule, 'm', rw - 30, 'evidence rule')

    # --- row D: out to you, your call, back to code -----------------------------
    c_bottom = y + ch
    y = c_bottom + 48
    dh = 208
    w1, w2 = 292, 224
    x2 = M + w1 + gap
    x3 = x2 + w2 + gap
    w3 = M + full - x3
    d.down(M + 240, c_bottom, y, pulses=(0, 1.2), kind='gate')
    d.section(y - 12, '05 · DELIVERED')
    top = _panel(d, M, y, w1, dh, 'blue', 'plane', 'Reaches you', 'PUBLISH')
    for i, (icon, label) in enumerate((('sunrise', 'One daily plan per ticker'),
                                       ('chat', 'WeChat + Telegram cards'),
                                       ('dashboard', 'Same plan on dashboard'),
                                       ('alarm', 'Watchdog backstop, no LLM'))):
        yy = top + 6 + i * 32
        d.icon(icon, M + 20, yy - 15, 'blue', size=20)
        d.text(M + 50, yy, label, 'm')
        fits(label, 'm', w1 - 66, 'delivery')
    d.section(y - 12, '06 · YOUR CALL', x=x2)
    d.card(x2, y, w2, dh, 'warm', tint=True)
    d.text(x2 + 20, y + 32, 'You decide', 'h')
    fits('You decide', 'h', w2 - 46 - d.tag(x2 + w2 - 16, y + 30, 'HUMAN', 'warm', anchor='end'),
         'your call')
    d.lines(x2 + 20, top + 6, w2 - 36, ['US spike · T+0:', 'up to 5 minutes.',
                                        'You place orders.'], cls='m', lh=24, where='you')
    d.chip(x2 + 16, y + dh - 46, w2 - 32, 'mark-followed', cls='code', fill=ROLE['warm'])
    d.section(y - 12, '07 · SETTLED BY CODE', x=x3)
    top = _panel(d, x3, y, w3, dh, 'green', 'balance', 'Code settles it', 'NO SELF-SCORE')
    xs, cw = columns(3, gap=8, x0=x3 + 16, w=w3 - 32)
    for x, (name, body, role) in zip(xs, (('Win', 'published', 'green'), ('Loss', 'published', 'warm'),
                                          ('Ungradeable', 'still shown', 'slate'))):
        d.add(f'<rect x="{x:g}" y="{top - 12:g}" width="{cw:g}" height="62" rx="9" fill="{TINT[role]}" '
              f'stroke="{ROLE[role]}" stroke-opacity=".18"/>')
        d.text(x + 12, top + 14, [(name, ROLE[role])], 'b')
        d.text(x + 12, top + 36, body, 'm', fill=MUT)
        fits(name, 'b', cw - 22, 'verdict')
        fits(body, 'm', cw - 22, 'verdict body')
    d.lines(x3 + 20, top + 78, w3 - 36, ['Canonical bars · each market’s calendar',
                                         [('One thesis = one episode · nothing hand-tuned', MUT)]],
            cls='m', lh=22, where='settle')
    for a, b, kind in ((M + w1, x2, 'deliver'), (x2 + w2, x3, 'money')):
        d.wire(f'M{a:g} {y + dh / 2:g}H{b - 2:g}', pulses=(0, 1.2), kind=kind)

    # --- row E: the record comes back, around two loops ---------------------------
    d_bottom = y + dh
    y = d_bottom + 48
    eh = 306
    d.down(x3 + w3 / 2, d_bottom, y, pulses=(0, 1.2), kind='feedback', carry='balance')
    d.section(y - 12, '08 · WHAT RETURNS')
    top = _panel(d, M, y, full, eh, 'violet', 'eight', 'The next judgment starts from the record',
                 'RSI · RECURSIVE SELF-IMPROVEMENT', tint=True)
    ty, th, r = top + 58, 96, 48
    cy, k = ty + th / 2, 26.5
    hub_x, hub_w = M + full / 2 - 68, 136
    # What goes round each loop is what its stations name, not one icon three times.
    lobes = [
        (hub_x, -1, ('record', 'factor', 'balance'), 'THE JUDGMENT', 'every brief',
         [('History + reviews', ['enter the next brief']),
          ('Calibration', ['earlier dates only', 'shrinks or abstains'])],
         [('Scoring inputs', ['RSI + factor-news', 'adopt or roll back']), ('Settled by code', ['never by the model'])]),
        (hub_x + hub_w, 1, ('branch', 'review', 'commit'), 'THE EVIDENCE RULES', 'when a named review accepts',
         [('Bounded proposal', ['evidence rules only']),
          ('Named review', ['accepts the exact hash', 'or rejects it'])],
         [('Applied', ['with a rollback record']), ('No silent edits', ['strategy stays yours'])]),
    ]
    for x0, s, carry, kick, cadence, out, back in lobes:
        # A stadium that leaves the record along the top and comes back along the foot.
        near, far = x0 + s * r, x0 + s * (376 - r)
        end = x0 + s * 376
        d.wire(f'M{x0:g} {cy:g}C{x0:g} {cy - k:g} {near - s * k:g} {ty:g} {near:g} {ty:g}H{far:g}'
               f'C{far + s * k:g} {ty:g} {end:g} {cy - k:g} {end:g} {cy:g}'
               f'C{end:g} {cy + k:g} {far + s * k:g} {ty + th:g} {far:g} {ty + th:g}H{near:g}'
               f'C{near - s * k:g} {ty + th:g} {x0:g} {cy + k:g} {x0 + s * 2:g} {cy + 3:g}',
               pulses=(0, 3, 6), dur=9, arrow=False, kind='feedback', inset=32, carry=carry)
        mid = x0 + s * 188
        d.text(mid, cy - 3, kick, 'kick', anchor='middle', fill=ROLE['violet'])
        d.text(mid, cy + 18, cadence, 'm', anchor='middle', fill=MUT)
        for row, edge, names in ((out, ty, (0, 1)), (back, ty + th, (1, 0))):
            for (name, body), slot in zip(row, names):
                xx = x0 + s * (97 + slot * 184)
                d.add(f'<circle cx="{xx:g}" cy="{edge:g}" r="6.5" fill="{ROLE["violet"]}" stroke="#ffffff" '
                      f'stroke-width="2"/>')
                # Three lines above the edge end 13 clear of it: room for the packet that runs there.
                base = edge - 56 if edge == ty else edge + 28
                d.text(xx, base, name, 'b', anchor='middle')
                fits(name, 'b', 170, 'loop station')
                for j, line in enumerate(body):
                    d.text(xx, base + 20 + j * 20, line, 'm', anchor='middle', fill=MUT)
                    fits(line, 'm', 176, 'loop station body')
        # Which way round: one chevron on the outbound edge, one on the way back.
        for xx, edge, way in ((mid, ty, s), (mid, ty + th, -s)):
            d.add(f'<path d="M{xx - way * 4:g} {edge - 5:g}L{xx + way * 3:g} {edge:g}L{xx - way * 4:g} {edge + 5:g}" '
                  f'fill="none" stroke="{ROLE["violet"]}" stroke-width="1.8" stroke-linecap="round" '
                  f'stroke-linejoin="round"/>')
    d.add(f'<rect x="{hub_x:g}" y="{cy - 40:g}" width="{hub_w}" height="80" rx="14" fill="#ffffff" '
          f'stroke="{ROLE["violet"]}" stroke-opacity=".45" stroke-width="1.5"/>')
    d.text(hub_x + hub_w / 2, cy - 2, [('The record', ROLE['violet'])], 'h', anchor='middle')
    d.text(hub_x + hub_w / 2, cy + 20, 'every call kept', 'm', anchor='middle', fill=MUT)
    fits('every call kept', 'm', hub_w - 16, 'record hub')
    # The return leaves the far end of the judgment loop and climbs the margin
    # back to the sources, clear of every pane.
    first = d.header_bottom + 44 + ah / 2
    # The margin is 24 wide: room for the line and its dot, not for a packet.
    d.wire(f'M{hub_x - 376:g} {cy:g}H{M - 13:g}V{first:g}H{M - 2:g}', pulses=(0, 4, 8), dur=12, kind='feedback',
           packet=False)

    # --- row F: the desk's own code goes round the same kind of loop --------------
    e_bottom = y + eh
    y = e_bottom + 48
    fh = 336
    d.section(y - 12, '09 · THE DESK FIXES ITSELF THE SAME WAY')
    top = _panel(d, M, y, full, fh, 'blue', 'gear', 'Audited, fixed and shipped in the background',
                 'ON THE AUTHOR’S HOST')
    xs, cw = columns(3, gap=36, x0=M + 20, w=full - 40)
    th, band = 78, 52
    y1, y2 = top - 4, top - 4 + th + 22 + band + 22
    stations = [
        (xs[0], y1, 'scan', 'Patrol round', 'opencode · audits published desk'),
        (xs[1], y1, 'gate', 'Filing gate', 'proven first, or it is not filed'),
        (xs[2], y1, None, 'Background agent', 'own worktree · own task unit'),
        (xs[2], y2, 'ci', 'PR + required CI', 'every gate passes before merge'),
        (xs[1], y2, 'commit', 'Merged → live', 'the refresh applies what passed'),
        (xs[0], y2, 'closed', 'A closed issue is feedback', 'repeat false alarms get demoted'),
    ]
    for x, yy, icon, name, body in stations:
        d.add(f'<rect x="{x:g}" y="{yy:g}" width="{cw:g}" height="{th}" rx="9" fill="{TINT["blue"]}" '
              f'stroke="{ROLE["blue"]}" stroke-opacity=".18"/>')
        if icon:
            d.icon(icon, x + 12, yy + 12, 'blue', size=20)
        d.text(x + (42 if icon else 14), yy + 28, name, 'b')
        d.text(x + 14, yy + 58, body, 'm', fill=MUT)
        fits(name, 'b', cw - (56 if icon else 132), 'system station')
        fits(body, 'm', cw - 24, 'system station body')
    lx = xs[2] + cw - 12 - 105
    d.logo('claude-code', lx, y1 + 10, 24)
    d.logo('codex', lx + 27, y1 + 10, 24)
    d.wordmark_tile(lx + 54, y1 + 10, 24, '[', ']')
    d.logo('antigravity', lx + 81, y1 + 10, 24)
    for a, b in ((0, 1), (1, 2)):
        d.wire(f'M{xs[a] + cw:g} {y1 + th / 2:g}H{xs[b] - 2:g}', pulses=(a * .5,), dur=1.6, kind=('alert', 'task')[a])
        d.wire(f'M{xs[b]:g} {y2 + th / 2:g}H{xs[a] + cw + 2:g}', pulses=(a * .5 + 1.5,), dur=1.6, kind=('feedback', 'gate')[a])
    d.wire(f'M{xs[2] + cw / 2:g} {y1 + th:g}V{y2 - 2:g}', pulses=(1,), dur=2, kind='task')
    d.wire(f'M{xs[0] + cw / 2:g} {y2:g}V{y1 + th + 2:g}', pulses=(3,), dur=2, kind='feedback', carry='closed')
    bx, bw_, by = xs[1] - 18, cw + 36, y1 + th + 22
    d.add(f'<rect x="{bx:g}" y="{by:g}" width="{bw_:g}" height="{band}" rx="12" fill="{TINT["violet"]}" '
          f'stroke="{ROLE["violet"]}" stroke-opacity=".2"/>')
    d.logo('deepseek-harness', bx + 10, by + 8, 36)
    d.text(bx + 56, by + 22, 'Watched and steered from dsh', 'b')
    d.text(bx + 56, by + 42, 'queue · quota · receipts', 'm', fill=MUT)
    fits('Watched and steered from dsh', 'b', bw_ - 66, 'dsh band')
    eh = fh
    bottom = y + eh
    note = 'No promise of returns. The active calls have yet to show an edge; what accumulates is a record you can check.'
    fits(note, 'm', full - 40, 'overview note')
    d.text(M + 20, bottom + 36, note, 'm', fill=MUT)
    return d.render(bottom + 36 + M)

def product_architecture():
    """site/assets/product-architecture.svg — runtime / package / instance ownership."""
    d = D('clawock product architecture',
          'External agent runtimes own the model, conversation, memory, planning, tools, permissions '
          'and credentials. They install a standard skill and call the clawock CLI using JSON. The '
          'clawock package owns portable decision workflows, certified inputs, artifact contracts, '
          'deterministic money and foreign-exchange reconciliation, outcome evaluation, receipts, '
          'and bounded proposal review and rollback. User instances own strategy, evidence, ledgers, '
          'schedules, delivery and user interfaces. Every harness drives the same three steps: '
          'clawock run prepare, the agent writes decision.json, clawock run publish.')
    y = d.header('PRODUCT ARCHITECTURE · RUNTIME NEUTRAL',
                 ['The runtime thinks.', 'clawock keeps it reconciled.'],
                 ['Three owners, one contract between them:', 'skill + CLI + JSON in, adapter-owned I/O out.'],
                 [('external runtime', 'slate'), ('clawock package', 'green'), ('user instance', 'violet')], title_lh=34)
    y += 30
    d.flow(y - 12)
    d.section(y, 'OWNED BY THE EXTERNAL RUNTIME')
    y += 14
    h = 124
    d.card(M, y, CW, h, 'slate')
    for i, name in enumerate(('openclaw', 'claude-code', 'codex', 'deepseek-harness', 'antigravity', 'any-cli')):
        d.logo(name, M + 20 + i * 42, y + 16)
    d.lines(M + 20, y + 78, CW - 36, ['OpenClaw · Claude Code · Codex · dsh · Antigravity',
                                      [('or your own CLI — each owns model, memory, tools', MUT)]], lh=21, where='runtime')
    top = y + h
    y = top + 54
    # Two runs 24 apart with a label against each: dots, there is no room for packets.
    d.wire(f'M{W / 2 - 12:g} {top:g}V{y - 2:g}', pulses=(0, 1.2), kind='task', packet=False)
    d.wire(f'M{W / 2 + 12:g} {y:g}V{top + 2:g}', pulses=(.6, 1.8), kind='data', packet=False)
    d.text(W / 2 - 24, top + 32, 'install skill · call CLI', 'm', anchor='end', fill=MUT)
    d.text(W / 2 + 24, top + 32, 'JSON back', 'm', fill=MUT)
    stages = [('Workflow', 'evidence + opposition, bounded', 'workflow install'),
              ('Certify', 'pinned input · context hashes', 'run prepare'),
              ('Reconcile', 'order · cash · FX · validation', 'run publish'),
              ('Evaluate', 'observed price + FX · receipt', 'workflow evaluate'),
              ('Improve', 'bounded proposal, exact diff', 'review · apply · rollback')]
    h = 70 + len(stages) * 52 + 10
    d.card(M, y, CW, h, 'green')
    d.logo('clawock', M + 20, y + 16, size=30)
    d.text(M + 60, y + 37, 'clawock package', 'h')
    d.tag(W - M - 16, y + 36, 'IN THE WHEEL', 'green', anchor='end')
    sweep(d, M + 12, y + 60, CW - 24, len(stages), lh=52, period=10)
    for i, (name, what, cmd) in enumerate(stages):
        yy = y + 86 + i * 52
        d.add(f'<circle cx="{M + 32:g}" cy="{yy - 5:g}" r="11" fill="{TINT["green"]}"/>')
        d.text(M + 32, yy, f'0{i + 1}', 'tag', anchor='middle', fill=ROLE['green'])
        d.icon(('debate', 'seal', 'balance', 'dashboard', 'branch')[i], M + 52, yy - 15, 'green', size=18)
        d.text(M + 78, yy, [(name, INK), (' · ', FAINT), (what, MUT)], 'm')
        fits(name + ' · ' + what, 'm', CW - 94, 'stage')
        d.text(M + 78, yy + 20, cmd, 'code', fill=ROLE['green'])
    top = y + h
    y = top + 44
    d.text(W / 2 + 14, top + 40, 'adapter-owned I/O', 'm', fill=MUT)
    d.turn(W / 2, top, first=y - 26, enter=y + 28, tail=48, pulses=(0,), kind='data')
    h = 118
    d.card(M, y, CW, h, 'violet')
    d.icon('book', M + 20, y + 14, 'violet')
    d.text(M + 50, y + 32, 'Your instance', 'h')
    d.tag(W - M - 16, y + 30, 'NOT IN THE WHEEL', 'violet', anchor='end')
    d.lines(M + 20, y + 58, CW - 36, ['strategy, evidence, ledger, schedules, delivery, UI',
                                      [('default store: FilesystemStore. KCNyu is one live', MUT)],
                                      [('proof, not the product.', MUT)]], lh=20, where='instance')
    top = y + h
    y = top + 36
    d.section(y, 'EVERY HARNESS, THE SAME THREE STEPS')
    y += 16
    xs, cw = columns(3, gap=18)
    stepsb = [('run prepare', '→ request.json', 'green'), ('agent writes', 'decision.json', 'slate'),
              ('run publish', '→ published', 'green')]
    h = 110
    for i, (x, (name, body, role)) in enumerate(zip(xs, stepsb)):
        d.card(x, y, cw, h, role)
        d.icon(('seal', 'terminal', 'publish')[i], x + 16, y + 12, role)
        d.text(x + 16, y + 64, name, 'b')
        fits(body, 'm', cw - 24, 'steps')
        d.text(x + 16, y + 88, body, 'm', fill=MUT)
        if i:
            d.wire(f'M{x - 17:g} {y + h / 2:g}H{x - 3:g}', pulses=(i * .4,), dur=1.2, kind=('data', 'decision')[i - 1])
    y += h + 26
    d.lines(M, y, CW, ['Drop the opposing evidence from decision.json and',
                       'publish refuses it with exit code 1.'], cls='m', lh=19, where='steps note')
    return d.render(y + 20 + M)


def debate_flow():
    """site/assets/debate-flow.svg — the three-tier debate inside the pre-open brief."""
    d = D('Inside the clawock multi-agent debate',
          "A pipeline. One shared evidence pack feeds four analyst lenses that merge into a single "
          "table. Two researchers are asked to argue opposing bull and bear cases and to record where "
          "they disagree, so unanimous agreement reads as a flag. Three risk voices then stress every "
          "call and a judge names the strategy frame driving each decision, resolving the argument "
          "into plan.json — which enters the next session's grading pipeline, where code, not the "
          "model, settles the score.")
    y = d.header('THE DEBATE · HK + US',
                 ['Disagreement is required.', 'The resolution is attributed.'],
                 ['Protocol rules set in the brief prompt; code only', 'checks that each tier was written.'],
                 [('evidence · python', 'green'), ('agents · LLM', 'slate'), ('opposing case', 'warm'),
                  ('grading', 'blue')], title_lh=34)
    y += 30
    d.flow(y - 12)
    d.section(y, 'SHARED INPUT')
    y += 14
    h = 76
    d.card(M, y, CW, h, 'green')
    d.icon('pack', M + 20, y + 12, 'green')
    d.text(M + 50, y + 30, [('context.json', INK)], 'h')
    d.text(M + 20, y + 54, 'one immutable evidence pack; every claim cites it', 'm', fill=MUT)
    top = y + h
    d.section(top + 34, 'TIER 1 · ANALYST LENSES')
    y = top + 48
    d.down(W / 2, top, y, pulses=(0,), kind='data', carry='pack')
    h = 176
    d.card(M, y, CW, h, 'slate')
    d.text(M + 20, y + 32, 'Four analyst lenses', 'h')
    d.tag(W - M - 16, y + 30, 'LLM', 'slate', anchor='end')
    xs, cw = columns(2, gap=12, x0=M + 16, w=CW - 32)
    for i, name in enumerate(['Fundamental', 'Technical', 'Sentiment', 'Sector rotation']):
        d.chip(xs[i % 2], y + 50 + (i // 2) * 48, cw, name, h=36,
               icon=('lens', 'factor', 'pulse', 'sector')[i])
    d.text(M + 20, y + h - 14, 'same context → one merged table', 'm', fill=MUT)
    top = y + h
    d.section(top + 34, 'TIER 2 · RESEARCHERS')
    y = top + 48
    d.down(W / 2, top, y, pulses=(0,), kind='decision')
    h = 112
    xs, cw = columns(2, gap=40)
    for x, (name, body, sub, role) in zip(xs, (('Bull case', 'hold / add', 'cites the pack', 'green'),
                                              ('Bear case', 'trim / cut', 'hits the strongest view', 'warm'))):
        d.card(x, y, cw, h, role)
        d.icon('up' if role == 'green' else 'down', x + 18, y + 14, role)
        d.text(x + 48, y + 32, name, 'h', fill=ROLE[role])
        d.text(x + 18, y + 56, body, 'b')
        fits(sub, 'm', cw - 26, 'bullbear')
        d.text(x + 18, y + 78, sub, 'm', fill=MUT)
    mx = xs[0] + cw
    d.wire(f'M{mx + 2:g} {y + 40:g}H{xs[1] - 4:g}', pulses=(0,), dur=1.3, kind='decision')
    d.wire(f'M{xs[1] - 2:g} {y + 58:g}H{mx + 4:g}', pulses=(.65,), dur=1.3, kind='alert')
    top = y + h
    y = top + 14
    d.add(f'<rect x="{M:g}" y="{y:g}" width="{CW:g}" height="34" rx="10" fill="{TINT["warm"]}"/>')
    d.text(W / 2, y + 22, [('OPPOSING CASE REQUIRED', ROLE['warm'])], 'tag', anchor='middle')
    top = y + 34
    fy = top + 48
    d.turn(W / 2, top, first=top + 22, enter=fy, reach=W / 2 + 2, tail=20,
           pulses=(0,), arrow=False, kind='decision')
    d.section(top + 34, 'TIER 3 · RISK + JUDGE')
    y = fy + 40
    xs, cw = columns(3, gap=10)
    for i, (x, name) in enumerate(zip(xs, ('Aggressive', 'Conservative', 'Neutral'))):
        d.curve(W / 2, fy, x + cw / 2, y, pulses=(i * .5,), dur=1.8, kind='decision',
                carry=('up', 'shield', 'even')[i])
        d.card(x, y, cw, 84, 'slate')
        d.icon(('up', 'shield', 'even')[i], x + cw / 2 - 11, y + 15, 'slate')
        fits(name, 'b', cw - 20, 'risk')
        d.text(x + cw / 2 + 2, y + 65, name, 'b', anchor='middle')
    top = y + 84
    y = top + 46
    for i, x in enumerate(xs):
        d.curve(x + cw / 2, top, W / 2, y, pulses=(i * .5 + .3,), dur=1.8, kind='decision',
                carry=('up', 'shield', 'even')[i])
    h = 96
    d.card(M, y, CW, h, 'slate')
    d.icon('judge', M + 20, y + 14, 'slate')
    d.text(M + 50, y + 32, 'Judge', 'h')
    d.tag(W - M - 16, y + 30, 'ATTRIBUTED', 'slate', anchor='end')
    d.lines(M + 20, y + 58, CW - 36, ['Names the strategy frame driving each call',
                                      [('→ plan.json', ROLE['blue'])]], lh=21, where='judge')
    top = y + h
    y = top + 40
    d.down(W / 2, top, y, pulses=(0, 1.1), kind='decision')
    h = 76
    d.card(M, y, CW, h, 'blue')
    d.icon('balance', M + 20, y + 12)
    d.text(M + 50, y + 30, "Next session's grading", 'h')
    d.text(M + 20, y + 54, 'code, not the model, settles the score', 'm', fill=MUT)
    y += h + 26
    d.lines(M, y, CW, ['The bear attacks the strongest consensus, not the weakest;',
                       'the first risk voice rotates every four trading days.'],
            cls='m', lh=19, where='notes')
    return d.render(y + 20 + M)


def information_flow():
    """site/assets/information-flow.svg — the live desk's data flow, end to end."""
    d = D('clawock data flow — sources, fetch fallback, portfolio and risk, three cadences, '
          'agent, postflight, data plane and delivery',
          'Eight information layers feed ordered fetch-fallback routes (HK quotes Tencent plus '
          'Eastmoney HK, then stooq, then yfinance; US quotes Nasdaq, Eastmoney, Finnhub, Yahoo, '
          'yfinance, Alpha Vantage, Polygon; USDHKD Frankfurter, exchangerate.host, Yahoo; every '
          'live Eastmoney call through one throttled gateway; an empty fetch keeps the prior value). '
          'Python reconciles the book, runs the integrity gate and builds risk. The pre-open brief, '
          'session reports and intraday check-ins each run a preflight that assembles only the '
          'blocks that run can use; the agent reads those files and never fetches; a Python '
          'postflight validates and publishes to the data-plane branch the dashboard '
          'polls, and to WeChat and Telegram. An LLM-free crontab watchdog checks every slot and '
          'mirrors to Telegram when the send is not confirmed.')
    y = d.header('DATA FLOW · HK + US',
                 ['From eight source layers', 'to a delivered card'],
                 ['Python fetches, computes and settles; the model', 'only reads the files a run assembles.'],
                 [('source · fetch', 'blue'), ('python', 'green'), ('agent · LLM', 'slate'),
                  ('gate · watchdog', 'warm')], title_lh=34)

    y += 30
    d.flow(y - 12)
    d.section(y, '1 · SOURCES')
    y += 14
    h = 262
    d.card(M, y, CW, h, 'blue')
    d.text(M + 20, y + 32, '8 information layers', 'h')
    d.tag(W - M - 16, y + 30, 'HK + US', 'blue', anchor='end')
    xs, cw = columns(2, gap=12, x0=M + 16, w=CW - 32)
    layers = ['L1 market', 'L2 SEC · HKEX', 'L3 capital flow', 'L4 news', 'L5 macro · mood',
              'L6 quant · risk', 'L7 book · FX', 'L8 backtest']
    for i, name in enumerate(layers):
        col, row = i % 2, i // 2
        d.chip(xs[col], y + 54 + row * 52, cw, name, h=36, role='blue',
               icon=('market', 'filing', 'bars', 'news', 'calendar', 'shield', 'fx', 'replay')[i])
    top = y + h
    y = top + 44
    d.down(W / 2, top, y, pulses=(0, 1.1), kind='data', carry='layers')

    h = 312
    d.card(M, y, CW, h, 'blue')
    d.icon('layers', M + 20, y + 14)
    d.text(M + 50, y + 32, 'Fetch with fallback', 'h')
    d.tag(W - M - 16, y + 30, 'ORDERED ROUTES', 'blue', anchor='end')
    yy = y + 66
    routes = [
        ('HK quotes', [[('Tencent + Eastmoney HK', INK)], [('→ stooq → yfinance', MUT)]], 'market'),
        ('US quotes', [[('Nasdaq', INK), (' → Eastmoney → Finnhub', MUT)],
                       [('→ Yahoo → yfinance', MUT)], [('→ Alpha Vantage → Polygon', MUT)]], 'market'),
        ('USD/HKD', [[('Frankfurter', INK), (' → exchangerate.host', MUT)], [('→ Yahoo', MUT)]], 'fx'),
    ]
    for key, values, icon in routes:
        d.icon(icon, M + 20, yy - 15, size=18)
        yy = d.kv(M + 48, yy, 100, CW - 64, [(key, values)], lh=22) + 12
    d.add(f'<path d="M{M + 20:g} {yy - 6:g}H{W - M - 16:g}" stroke="{CARD_STROKE}"/>')
    d.lines(M + 20, yy + 14, CW - 36, [[('One throttled gateway for every live Eastmoney', MUT)],
                                       [('call; an empty fetch keeps the prior value.', MUT)]],
            cls='m', lh=19, where='fetch note')
    top = y + h
    y = top + 44
    d.down(W / 2, top, y, pulses=(.4, 1.5), kind='data', carry='bars')

    h = 150
    d.card(M, y, CW, h, 'green')
    d.icon('shield', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Portfolio + risk', 'h')
    d.tag(W - M - 16, y + 30, 'PYTHON', 'green', anchor='end')
    d.kv(M + 20, y + 60, 84, CW - 36, [
        ('reconcile', ['recompute every money field']),
        ('integrity', ['data-health gate on the book']),
        ('fx', ['HK + US sum only through it']),
        ('risk', ['β · vol · drawdown → risk.json']),
    ])
    top = y + h
    y = top + 30
    label = 'preflight · only the blocks this run can use'
    d.turn(W / 2, top, first=y - 14, enter=y - 3, reach=W / 2 - width(label, 'm') / 2 - 6,
           pulses=(0,), arrow=False, kind='gate')
    d.text(W / 2, y + 2, [('preflight', ROLE['green']), (' · only the blocks this run can use', MUT)],
           'm', anchor='middle')
    fits(label, 'm', CW, 'preflight label')
    y += 50
    xs, cw = columns(3)
    cad = [('Brief', ['pre-open', '08:03 HKT', 'weekdays', '→ plan.json']),
           ('Report', ['HK open, mid,', 'pm, close', 'US open, close', 'fresh quotes']),
           ('Intraday', ['scheduled', 'check-ins', 'US T+0 alert:', 'up to 5 min'])]
    h = 150
    for i, (x, (name, body)) in enumerate(zip(xs, cad)):
        d.curve(W / 2, y - 26, x + cw / 2, y, pulses=(i * .5,), dur=1.6, kind='data',
                carry=('sunrise', None, 'clock')[i])
        d.card(x, y, cw, h, 'green')
        d.text(x + 16, y + 30, name, 'h')
        d.lines(x + 16, y + 56, cw - 24, body, cls='m', lh=20, where='cadence')
    top = y + h
    y = top + 50
    for i, x in enumerate(xs):
        d.curve(x + cw / 2, top, W / 2, y, pulses=(i * .5 + .3,), dur=1.8, kind='data', carry='pack')

    h = 96
    d.card(M, y, CW, h, 'slate')
    d.icon('debate', M + 20, y + 14, 'slate')
    d.text(M + 50, y + 32, 'Agent', 'h')
    d.tag(W - M - 16, y + 30, 'LLM', 'slate', anchor='end')
    d.lines(M + 20, y + 58, CW - 36, ['Reads the context files, never fetches;',
                                      'the brief also writes plan.json.'], lh=21, where='agent')
    top = y + h
    y = top + 40
    d.down(W / 2, top, y, pulses=(0, 1.1), kind='decision')
    h = 96
    d.card(M, y, CW, h, 'green')
    d.icon('checks', M + 20, y + 14, 'green')
    d.text(M + 50, y + 32, 'Postflight', 'h')
    d.tag(W - M - 16, y + 30, 'PYTHON', 'green', anchor='end')
    d.lines(M + 20, y + 58, CW - 36, ['Validates the output, then publishes;',
                                      'sends WeChat and co-sends Telegram.'], lh=21, where='postflight')
    top = y + h
    y = top + 50
    outs = [('Deliver', ['WeChat +', 'Telegram']),
            ('data-plane', ['one verified', 'generation']),
            ('Receipts', ['same slot,', 'per channel'])]
    h = 132
    for i, (x, (name, body)) in enumerate(zip(xs, outs)):
        d.curve(W / 2, top, x + cw / 2, y, pulses=(i * .5,), dur=1.8, kind='deliver',
                carry=(None, 'publish', 'record')[i])
        d.card(x, y, cw, h, 'blue')
        d.text(x + 16, y + 30, name, 'h')
        d.lines(x + 16, y + 56, cw - 24, body, cls='m', lh=20, where='outputs')
        d.icon(('plane', 'publish', 'record')[i], x + 16, y + 96, size=22)
    top = deliver_bottom = y + h
    d.lines(xs[1], top + 24, W - M - xs[1], [[('WeChat cannot confirm a send;', FAINT)],
                                            [('Telegram can. The dashboard polls', FAINT)],
                                            [('data-plane every 60 s. Check', FAINT)],
                                            [('each receipt for that slot.', FAINT)]], cls='m', lh=19,
            where='outputs note')
    top += 16
    top += 70
    y = top + 40
    d.wire(f'M{xs[0] + cw / 2:g} {y - 2:g}V{deliver_bottom + 4:g}', pulses=(0, 1.2), dur=2.4, kind='alert')
    h = 136
    d.card(M, y, CW, h, 'warm')
    d.icon('alarm', M + 20, y + 14, 'warm')
    d.text(M + 50, y + 32, 'Watchdog', 'h')
    d.tag(W - M - 16, y + 30, 'CRONTAB · NO LLM', 'warm', anchor='end')
    yy = d.kv(M + 20, y + 60, 84, CW - 36, [
        ('brief', [[('08:46', INK), (' · miss check 09:05', MUT)]]),
        ('report', ['20 min after its slot']),
        ('intraday', [':23 and :53']),
    ])
    d.text(M + 20, yy + 2, 'Unconfirmed send → mirror to Telegram', 'm', fill=ROLE['warm'])
    return d.render(y + h + M)


def feedback_learning():
    """site/assets/feedback-learning.svg — settlement, then the two ways the record returns."""
    d = D('After the close: code settles the call and the record feeds the next one',
          'Top: a call is recorded once by the model, checked against canonical daily bars on each '
          'market’s own calendar, grouped so one thesis is one episode, and settled by code as a '
          'win, a loss or ungradeable; all three stay published and ungradeable calls sit outside '
          'the win rate. Lower left: on the live desk, execution status, settlement, history and '
          'earlier-date calibration circle back into the next brief. Lower right: in any other '
          'harness, an observed outcome can anchor a bounded proposal that a named review accepts '
          'or rejects, applied with a rollback record. Only evidence requirements change, never '
          'strategy. A directional evaluation is not realized P&L and nothing here promises returns.')
    y = d.header('AFTER THE CLOSE · SETTLE, THEN LEARN',
                 ['Code settles the call.', 'The record teaches the next one.'],
                 ['Wins, losses and ungradeable calls all stay published;',
                  'calibration only ever looks backwards.'],
                 [('written by the model', 'slate'), ('settled by python', 'green'),
                  ('live desk', 'blue'), ('portable workflow', 'warm')])
    full, gap = d.pw - 2 * M, 24
    y += 44
    d.section(y - 12, 'ONE CALL, SETTLED IN THE OPEN')
    xs, cw = columns(4, gap=gap, x0=M, w=full)
    sh = 150
    steps = [('slate', 'record', 'Record', ['the model submits once', 'no write access after']),
             ('green', 'candles', 'Trigger', ['canonical daily bars', 'each market’s calendar']),
             ('green', 'sector', 'Episode', ['one thesis, one episode', 'repeats add no samples'])]
    for x, (role, icon, name, body) in zip(xs, steps):
        top = _panel(d, x, y, cw, sh, role, icon, name)
        d.lines(x + 20, top + 12, cw - 36, [[(row, MUT)] for row in body], cls='m', lh=24, where='settle step')
    x = xs[3]
    top = _panel(d, x, y, cw, sh, 'green', 'balance', 'Verdict')
    used = d.tag(x + 20, top + 8, 'WIN', 'green')
    d.tag(x + 26 + used, top + 8, 'LOSS', 'warm')
    d.tag(x + 20, top + 36, 'UNGRADEABLE', 'slate')
    d.text(x + 20, top + 64, 'all published', 'm', fill=MUT)
    for i, x in enumerate(xs[:3]):
        d.wire(f'M{x + cw:g} {y + sh / 2:g}H{x + cw + gap - 2:g}', pulses=(i * .4,), kind=('decision', 'gate', 'gate')[i])
    s_bottom = y + sh

    y = s_bottom + 52
    lw = (full - gap) / 2
    rx_ = M + lw + gap
    h = 380
    d.down(xs[1] + cw / 2, s_bottom, y, pulses=(0, 1.1), kind='feedback', carry='record')
    d.down(xs[3] + cw / 2, s_bottom, y, pulses=(.5, 1.6), kind='feedback', carry='balance')
    d.section(y - 12, 'ON THE LIVE DESK')
    top = _panel(d, M, y, lw, h, 'blue', 'cycle', 'A loop around the next brief', 'EVERY DAY')
    live = [('followed', 'Execution', 'followed / not-followed / unknown'),
            ('balance', 'Settle', 'wins, losses and ungradeable kept'),
            ('record', 'History', 'metrics + reviews in the next brief'),
            ('factor', 'Calibrate', 'earlier dates only · shrink or abstain')]
    # Four stations at the corners of a loop that closes around the next brief.
    # Every leg starts and ends on a station, so no stroke runs behind a label.
    sw_, ch = 168, 32
    left, right, hi, low = M + 22, M + lw - 22 - sw_, top + 10, top + 202
    feet = {}
    for (icon, heading, body), (xx, yy) in zip(live, ((left, hi), (right, hi), (right, low), (left, low))):
        d.chip(xx, yy, sw_, heading, fill=ROLE['blue'], icon=icon, role='blue', h=ch)
        feet[heading] = _words(d, xx + sw_ / 2, yy + ch + 24, sw_, [body], lh=21, anchor='middle') - 21
    legs = [f'M{left + sw_:g} {hi + ch / 2:g}H{right - 2:g}',
            f'M{right + sw_ / 2:g} {feet["Settle"] + 12:g}V{low - 2:g}',
            f'M{right:g} {low + ch / 2:g}H{left + sw_ + 2:g}',
            f'M{left + sw_ / 2:g} {low:g}V{feet["Execution"] + 14:g}']
    for i, leg in enumerate(legs):
        d.wire(leg, pulses=(i * .5,), dur=2.4, kind=('money', 'data', 'data', 'feedback')[i],
               carry=(None, 'balance', 'record', 'factor')[i])
    cx, cy = M + lw / 2, (feet['Execution'] + low) / 2 + 6
    d.add(f'<circle cx="{cx:g}" cy="{cy:g}" r="44" fill="{TINT["blue"]}" stroke="{ROLE["blue"]}" '
          'stroke-width="10" stroke-opacity=".16"/>')
    d.text(cx, cy - 3, [('Next', ROLE['blue'])], 'b', anchor='middle')
    d.text(cx, cy + 16, [('brief', ROLE['blue'])], 'b', anchor='middle')

    d.section(y - 12, 'IN ANY OTHER HARNESS', x=rx_)
    top = _panel(d, rx_, y, lw, h, 'warm', 'branch', 'A reviewed adoption path', 'PORTABLE')
    portable = [('observe', 'Observed outcome', 'outcome → directional evaluation'),
                ('propose', 'Bounded proposal', 'evidence requirements only'),
                ('review', 'Named review', 'accept the exact hash, or reject'),
                ('apply', 'Adopt with a way back', 'prior values kept for rollback')]
    # A staircase, not a list: each state sits one step right of the one before,
    # and each connector drops out of its step and turns into the side of the next.
    step_w = 286
    for i, (verb, heading, body) in enumerate(portable):
        xx, yy = rx_ + 20 + i * 44, top - 8 + i * 80
        d.add(f'<rect x="{xx:g}" y="{yy:g}" width="{step_w}" height="62" rx="9" fill="{TINT["warm"]}" '
              f'stroke="{ROLE["warm"]}" stroke-opacity=".18"/>')
        d.text(xx + 14, yy + 26, heading, 'b')
        d.tag(xx + step_w - 12, yy + 25, verb.upper(), 'warm', anchor='end')
        d.text(xx + 14, yy + 48, body, 'm', fill=MUT)
        fits(body, 'm', step_w - 26, 'adoption step')
        if i < 3:
            d.wire(f'M{xx + 22:g} {yy + 62:g}V{yy + 103:g}Q{xx + 22:g} {yy + 111:g} {xx + 30:g} {yy + 111:g}H{xx + 42:g}',
                   pulses=(i * .4,), kind=('data', 'decision', 'gate')[i], carry=('balance', 'branch', None)[i])
    bottom = y + h
    note = ['A directional evaluation is not realized P&L. Only evidence requirements change: no silent strategy edits.',
            'A diagnostic, not proof of return.']
    for i, row in enumerate(note):
        fits(row, 'm', full - 40, 'feedback note')
        d.text(M + 20, bottom + 36 + i * 22, row, 'm', fill=MUT)
    return d.render(bottom + 58 + M)


# --- the plugin figures: drawn the way the overview is (see "House style") ---
HAIR, BOLD = 1.5, 2.5          # a divider; a mark that has to be seen


def _line(d, path, ink=LINE, width=HAIR):
    d.add(f'<path d="{path}" fill="none" stroke="{ink}" stroke-width="{width:g}" '
          f'stroke-linecap="round" stroke-linejoin="round"/>')


def _tile(d, x, y, w, h, role, strong=False):
    """A tinted cell inside a pane. `strong` rims the one cell a figure follows."""
    rim = 'stroke-width="1.5"' if strong else 'stroke-opacity=".18"'
    d.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="9" fill="{TINT[role]}" '
          f'stroke="{ROLE[role]}" {rim}/>')


def _said(d, x, y, room, rows, where, cls='m', fill=MUT, lh=20):
    """Lines set as written, each checked against the room it has."""
    for i, row in enumerate(rows):
        fits(row, cls, room, where)
        d.text(x, y + i * lh, row, cls, fill=fill)
    return y + len(rows) * lh


# --- the plugin host: things drawn as what they are at run time -----------------
#: Both compositions in config/strategy-plugins.json, in file order: (row id, the
#: last part of its `module`). The test reads them back from the file.
HOST_ROWS = {
    'live': (('factors', 'quant_factors'), ('daily-bars', 'daily_bars'), ('add-policy', 'add_policy'),
             ('add-alpha', 'add_alpha'), ('left-side', 'left_side'), ('add-side', 'add_side'),
             ('preposition', 'preposition'), ('intraday-policy', 'intraday_policy'),
             ('bar-signals', 'bar_signals'), ('signal-panel', 'signal_panel'), ('sentiment', 'sentiment'),
             ('morning-scans', 'morning_scans'), ('strategy-scores', 'strategy_scores')),
    'plugins': (('strategies', 'registry'), ('factors', 'quant_factors'), ('bars', 'adjusted_bars'),
                ('costs', 'registered_costs'), ('intraday-reversion', 'intraday_reversion'),
                ('intraday-vwap', 'intraday_vwap'), ('intraday-breakout', 'intraday_breakout'),
                ('promoter', 'row_edits'), ('rsi', 'rsi'), ('factor-news', 'factor_news'),
                ('optimizer', 'walkforward')),
}
#: What the host does when one research row is pulled, as the kernel itself
#: answers (the test mounts the rows and pulls it): the row's one registration is
#: undone, the row that declared it waits, the others are not stopped.
PULL = {'row': 'bars', 'undone': 'provide(bars)', 'waits': 'optimizer',
        'declared': ('strategies', 'bars', 'costs'),
        'untouched': ('strategies', 'factors', 'costs', 'intraday-reversion', 'intraday-vwap', 'intraday-breakout', 'promoter', 'rsi', 'factor-news')}
#: The one setting on the live `daily-bars` row, and the value its docs name as the way back.
EDIT = {'row': 'daily-bars', 'key': 'adjustment', 'now': 'qfq', 'then': 'raw', 'undone': 'provide(daily_bars)'}
LIGHTS = ('#e58a80', '#e2b65a', '#69bd96')        # a window's three title-bar lights


def _json(line):
    """One line of JSON as coloured runs: keys in ink, strings blue, numbers green."""
    segs = []
    for text, colon, number, rest in re.findall(r'("[^"]*")(\s*:)?|(-?\d[\d.]*)|([^"\d]+)', line):
        if text:
            segs.append((text, INK if colon else ROLE['blue']))
            if colon:
                segs.append((colon, MUT))
        else:
            segs.append((number or rest, ROLE['green'] if number else MUT))
    return segs


def _code(d, x, y, line, room, where, fill=None):
    """A line set in the code face: JSON coloured by `_json`, or one ink."""
    fits(line, 'code', room, where)
    d.text(x, y, [(line, fill)] if fill else _json(line), 'code')


def _window(d, x, y, w, h, name):
    """An editor or terminal window: title bar, three lights, the file's name."""
    d.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="10" fill="#ffffff" fill-opacity=".94" '
          f'stroke="{CARD_STROKE}"/>')
    d.add(f'<path d="M{x:g} {y + 26:g}V{y + 10:g}q0 -10 10 -10H{x + w - 10:g}q10 0 10 10V{y + 26:g}Z" '
          f'fill="{CHIP}" stroke="{CARD_STROKE}"/>')
    for i, light in enumerate(LIGHTS):
        d.add(f'<circle cx="{x + 16 + i * 14:g}" cy="{y + 13:g}" r="4" fill="{light}"/>')
    fits(name, 'code', w - 140, f'window {name}')
    d.text(x + w / 2, y + 18, name, 'code', anchor='middle', fill=MUT)
    return y + 26


def _led(d, x, y, role, hollow=False, cls=None):
    """A status light: lit in the role's colour, or an empty ring."""
    look = f' class="{cls}"' if cls else ''
    core = (f'fill="#ffffff" stroke="{ROLE[role]}" stroke-width="1.5"' if hollow else f'fill="{ROLE[role]}"')
    d.add(f'<g{look}><circle cx="{x:g}" cy="{y:g}" r="8" fill="{"#ffffff" if hollow else ROLE[role]}" '
          f'fill-opacity="{"1" if cls else ".18"}"/><circle cx="{x:g}" cy="{y:g}" r="4" {core}/></g>')


BLADE = 46          # a mounted row's height in the rack


def _blade(d, x, y, w, name, module, role='green', state=None, hollow=False):
    """One mounted row: a module with a grip, its plug into the bus, and a status light."""
    d.add(f'<path d="M{x - 12:g} {y + BLADE / 2:g}H{x:g}" stroke="{ROLE["green"]}" stroke-width="4" '
          f'stroke-linecap="round"/>')
    d.add(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{BLADE}" rx="9" fill="#ffffff" fill-opacity=".94" '
          f'stroke="{ROLE[role]}" stroke-opacity=".45"/>')
    d.add(f'<path d="M{x + 9:g} {y + 13:g}v20M{x + 14:g} {y + 13:g}v20" stroke="{LINE}" stroke-width="1.5" '
          f'stroke-linecap="round"/>')
    room = w - 26 - 30 - (width(state, 'm') + 10 if state else 0)
    fits(name, 'b', room, f'row {name}')
    fits(module, 'code', w - 56, f'module {module}')
    d.text(x + 26, y + 20, name, 'b')
    d.text(x + 26, y + 38, module, 'code', fill=MUT)
    _led(d, x + w - 16, y + BLADE / 2, role, hollow=hollow)


def _socket(d, x, y, w):
    """An empty place in the rack, dashed."""
    d.add(f'<path d="M{x + 9:g} {y:g}H{x + w - 9:g}q9 0 9 9V{y + BLADE - 9:g}q0 9 -9 9H{x + 9:g}q-9 0 -9 -9'
          f'V{y + 9:g}q0 -9 9 -9Z" fill="none" stroke="{LINE}" stroke-width="1.5" stroke-dasharray="5 4"/>')


def plugin_system():
    """site/assets/plugin-system.svg — the whole plugin system as a rack you can pull a row out of."""
    pull, edit = PULL, EDIT
    live, lab = HOST_ROWS['live'], HOST_ROWS['plugins']
    d = D('The plugin system: twenty-four rows in one file, on a host you can pull a row out of while it runs',
          'A layered picture of the plugin system, in seven numbered parts. One: whatever agent runs '
          'the desk, Claude Code, Codex, OpenClaw, dsh, Antigravity or any command line, calls the brief, report, '
          'intraday and strategy-lab commands. Two: one file, strategy-plugins.json, lists every row: '
          'thirteen live rows and eleven research rows, each an id, a module and its settings. Three: '
          'the host mounts every row into a socket; the picture shows all twenty-four by name, with the '
          'research row called bars pulled out of its socket. Four: pulling bars undoes its one '
          'registration, the optimizer row that declared it needs bars waits, and the other nine '
          'rows are not stopped; pushed back in, the optimizer starts by itself. Five: changing a '
          'setting, here the adjustment on the daily-bars row from qfq to raw, stops that row, undoes '
          'what it registered and starts it again under the new setting. Six: the same five primitives '
          'dsh is built on, side by side: a row in a file, a fiber, provide and inject, effect, update. '
          'Seven: what has no socket: settlement, the ledger and the risk limits.')
    y = d.header('CLAWOCK · THE PLUGIN SYSTEM',
                 ['Pull a row out. Everything else keeps running.'],
                 ['Twenty-four rows in one file, mounted on a host built from the primitives dsh runs on.'],
                 [('your agent', 'slate'), ('rows · the file', 'blue'), ('the host · code', 'green'),
                  ('unplugged · waiting', 'warm'), ('the same in dsh', 'violet')])
    d.logo('clawock', d.pw - M - 44, 30, 44)
    full, gap = d.pw - 2 * M, 24
    # The row that is pulled slides home and out again; what waits on it is lit while it is out.
    d.add('<style>.plug{animation:plug 12s cubic-bezier(.77,0,.175,1) infinite}'
          '.out{animation:out 12s cubic-bezier(.77,0,.175,1) infinite}'
          '@keyframes plug{0%,38%{transform:translateX(0)}50%,88%{transform:translateX(-36px)}'
          '100%{transform:translateX(0)}}'
          '@keyframes out{0%,38%{opacity:1}50%,88%{opacity:0}100%{opacity:1}}'
          '@media (prefers-reduced-motion:reduce){.plug,.out{animation:none}}</style>')

    # --- 01 and 02: who asks, and the one file that says what is mounted ------------
    y += 44
    ah, aw = 318, 392
    ax2, aw2 = M + aw + gap, full - aw - gap
    d.section(y - 12, '01 · YOUR AGENT RUNS A COMMAND')
    top = _panel(d, M, y, aw, ah, 'slate', 'terminal', 'Your agent asks', 'ANY HARNESS')
    for i, logo in enumerate(('claude-code', 'codex', 'openclaw', 'deepseek-harness', 'antigravity', 'any-cli')):
        d.logo(logo, M + 22 + i * 58, top - 8, 40)
    wy = _window(d, M + 16, top + 48, aw - 32, 132, 'your terminal')
    for i, command in enumerate(('brief preflight', 'report preflight', 'intraday preflight',
                                 'strategy-lab list')):
        _code(d, M + 30, wy + 22 + i * 23, f'$ clawock {command}', aw - 60, 'command', fill=INK)
    _said(d, M + 20, y + ah - 42, aw - 36,
          ['Claude, Codex, OpenClaw, dsh, agy, any CLI.', 'Each command reads a row by its name.'],
          'callers note')

    d.section(y - 12, '02 · ONE FILE SAYS WHAT IS MOUNTED', x=ax2)
    top = _panel(d, ax2, y, aw2, ah, 'blue', 'config', 'A row is one line', f'{len(live) + len(lab)} ROWS')
    wy = _window(d, ax2 + 16, top - 8, aw2 - 32, 252, 'strategy-plugins.json')
    listing = (
        (0, '"live": [', f'{len(live)} rows'),
        (1, '{"id": "factors", …, "config": {"sigma_target": 0.25}},', None),
        (1, '{"id": "daily-bars", …, "config": {"adjustment": "qfq"}},', None),
        (1, '{"id": "add-policy", "module": "…plugins.add_policy"},', None),
        (1, f'… {len(live) - 3} more', None),
        (0, '],', None),
        (0, '"plugins": [', f'{len(lab)} rows · research'),
        (1, '{"id": "bars", …, "config": {"sessions": 800}},', None),
        (1, '{"id": "rsi", …, "config": {"params": {"period": 14, …}}},', None),
        (1, f'… {len(lab) - 2} more', None),
        (0, ']', None),
    )
    for i, (indent, line, count) in enumerate(listing):
        ly = wy + 24 + i * 19.5
        _code(d, ax2 + 28 + indent * 12, ly, line, aw2 - 54 - indent * 12, 'listing')
        if count:
            d.text(ax2 + aw2 - 30, ly, count, 'code', anchor='end', fill=FAINT)

    # --- 03: the rack ---------------------------------------------------------------
    a_bottom = y + ah
    y = a_bottom + 48
    rh = 492 + (max(7, len(lab)) - 7) * (BLADE + 6)
    d.down(M + aw - 60, a_bottom, y, pulses=(0, 1.2), kind='data', carry='terminal')
    d.down(ax2 + aw2 / 2 + 40, a_bottom, y, pulses=(.5,), kind='task', carry='config')
    d.section(y - 12, '03 · THE HOST MOUNTS EVERY ROW')
    top = _panel(d, M, y, full, rh, 'green', 'rows', 'One host, twenty-four sockets', 'CODE · NOT A ROW')
    by, pitch = top + 22, BLADE + 6
    bays = ((M + 12, 630, 'blue', f'LIVE · {len(live)} ROWS · BRIEF, REPORT, INTRADAY'),
            (M + 12 + 630 + 14, 300, 'violet', f'RESEARCH · {len(lab)} ROWS · THE LAB'))
    for bx, bw, role, label in bays:
        d.add(f'<rect x="{bx:g}" y="{top - 14:g}" width="{bw:g}" height="{max(7, len(lab)) * pitch + 38:g}" rx="12" '
              f'fill="{TINT[role]}" fill-opacity=".7" stroke="{ROLE[role]}" stroke-opacity=".16"/>')
        fits(label, 'kick', bw - 24, 'bay')
        d.text(bx + 12, top + 6, label, 'kick', fill=ROLE[role])
    lw, lx = 282, (M + 36, M + 36 + 282 + 24)
    for col, x in enumerate(lx):
        d.add(f'<path d="M{x - 12:g} {by + 6:g}V{by + 6 * pitch + BLADE - 6:g}" stroke="{ROLE["green"]}" '
              f'stroke-opacity=".35" stroke-width="6" stroke-linecap="round"/>')
        for row, (name, module) in enumerate(live[col * 7:col * 7 + 7]):
            _blade(d, x, by + row * pitch, lw, name, module)
    # The fourteenth socket is empty: a row may be a module of your own.
    ex, ey = lx[1], by + 6 * pitch
    _socket(d, ex, ey, lw)
    d.text(ex + 26, ey + 20, 'your own row', 'b', fill=MUT)
    d.text(ex + 26, ey + 38, 'apply(ctx, config)', 'code', fill=FAINT)
    rx, rw = bays[1][0] + 26, 226
    d.add(f'<path d="M{rx - 12:g} {by + 6:g}V{by + (len(lab) - 1) * pitch + BLADE - 6:g}" stroke="{ROLE["green"]}" '
          f'stroke-opacity=".35" stroke-width="6" stroke-linecap="round"/>')
    for row, (name, module) in enumerate(lab):
        ry = by + row * pitch
        if name == pull['row']:
            _socket(d, rx, ry, rw)
            d.add('<g class="plug">')
            _blade(d, rx + 36, ry, rw, name, module, role='slate', state='unplugged', hollow=True)
            d.text(rx + 36 + rw - 30, ry + 20, 'unplugged', 'm', anchor='end', fill=MUT)
            d.add('</g>')
        elif name == pull['waits']:
            _blade(d, rx, ry, rw, name, module, state='waiting')
            d.add('<g class="out">')
            _led(d, rx + rw - 16, ry + BLADE / 2, 'warm', cls='breathe')
            d.text(rx + rw - 30, ry + 20, 'waiting', 'm', anchor='end', fill=ROLE['warm'])
            d.add('</g>')
        else:
            _blade(d, rx, ry, rw, name, module)
    ky = y + rh - 24
    for kx, role, hollow, word in ((M + 28, 'green', False, 'mounted'), (M + 140, 'warm', False, 'waiting for a row it declared'),
                                   (M + 400, 'slate', True, 'unplugged')):
        _led(d, kx, ky - 5, role, hollow=hollow)
        d.text(kx + 14, ky, word, 'm', fill=MUT)
    note = 'Mount order does not matter. A broken row fails alone.'
    fits(note, 'm', 440, 'rack note')
    d.text(M + full - 20, ky, note, 'm', anchor='end', fill=MUT)

    # --- 04 and 05: pull one out, change one setting ----------------------------------
    r_bottom = y + rh
    y = r_bottom + 48
    ch = 262
    d.down(M + aw - 60, r_bottom, y, pulses=(0,), kind='alert', carry='plug')
    d.down(ax2 + aw2 / 2 + 40, r_bottom, y, pulses=(.8,), kind='deliver', carry='gear')
    d.section(y - 12, '04 · PULL ONE OUT')
    top = _panel(d, M, y, aw, ch, 'warm', 'plug', f'Pull {pull["row"]} out', 'NO RESTART')
    steps = ((pull['row'], 'unplugged', MUT, 'slate', True, f'{pull["undone"]}  undone'),
             (pull['waits'], f'waiting for {pull["row"]}', ROLE['warm'], 'warm', False,
              'inject = (' + ', '.join(f"'{name}'" for name in pull['declared']) + ')'),
             (f'the other {len(pull["untouched"])}', 'never stopped', ROLE['green'], 'green', False,
              'independent rows in the research rack'))
    for i, (name, state, ink, role, hollow, detail) in enumerate(steps):
        sy = top + i * 50
        _led(d, M + 28, sy - 5, role, hollow=hollow)
        d.text(M + 44, sy, name, 'b')
        d.text(M + aw - 20, sy, state, 'm', anchor='end', fill=ink)
        _code(d, M + 44, sy + 20, detail, aw - 64, 'pull detail', fill=MUT)
    _said(d, M + 20, y + ch - 22, aw - 36, [f'Push it back in: {pull["waits"]} starts by itself.'], 'pull note')

    d.section(y - 12, '05 · CHANGE ONE SETTING', x=ax2)
    top = _panel(d, ax2, y, aw2, ch, 'blue', 'gear', 'A new setting restarts the row', 'NEVER PATCHED')
    wy = _window(d, ax2 + 16, top - 8, aw2 - 32, 84, 'strategy-plugins.json')
    for i, (sign, value, role) in enumerate((('−', edit['now'], 'warm'), ('+', edit['then'], 'green'))):
        ly = wy + 22 + i * 24
        d.add(f'<rect x="{ax2 + 22:g}" y="{ly - 15:g}" width="{aw2 - 44:g}" height="21" rx="4" fill="{TINT[role]}"/>')
        d.text(ax2 + 30, ly, sign, 'code', fill=ROLE[role])
        _code(d, ax2 + 50, ly, f'{{"id": "{edit["row"]}", …, "config": {{"{edit["key"]}": "{value}"}}}}',
              aw2 - 90, 'edit line')
    for i, (n, line) in enumerate((('1', f'the row stops, and {edit["undone"]} is undone'),
                                   ('2', f'it starts again, now with {edit["key"]} {edit["then"]}'))):
        sy = top + 108 + i * 26
        d.text(ax2 + 20, sy, n, 'b', fill=ROLE['blue'])
        fits(line, 'm', aw2 - 64, 'edit step')
        d.text(ax2 + 44, sy, line, 'm')
    _said(d, ax2 + 20, y + ch - 42, aw2 - 36,
          ['The host reads the file again when it changes.', 'A change is a restart, never a patch.'], 'edit note')

    # --- 06: the same primitives as dsh ------------------------------------------------
    c_bottom = y + ch
    y = c_bottom + 48
    dh = 216
    d.section(y - 12, '06 · THE SAME DESIGN AS dsh')
    top = _panel(d, M, y, full, dh, 'violet', 'twin', 'Five primitives, the ones dsh is built on', 'CORDIS',
                 tint=True)
    d.logo('deepseek-harness', M + 22, top - 2, 26)
    d.logo('clawock', M + 22, top + 26, 26)
    pairs = (('cordis.patch.yml', 'strategy-plugins.json', 'one line mounts it', 220),
             ('fiber', 'Fiber', 'a mounted plugin', 160), ('provide · inject', 'provide · inject', 'ask by name, wait', 160),
             ('ctx.effect()', 'ctx.effect()', 'undo is recorded', 160),
             ('fiber.update()', 'Fiber.update()', 'a clean restart', 160))
    px = M + 60
    for theirs, ours, meaning, pw in pairs:
        d.add(f'<rect x="{px:g}" y="{top - 10:g}" width="{pw:g}" height="100" rx="9" fill="#ffffff" '
              f'fill-opacity=".8" stroke="{ROLE["violet"]}" stroke-opacity=".3"/>')
        _code(d, px + 12, top + 14, theirs, pw - 22, 'dsh term', fill=ROLE['violet'])
        _code(d, px + 12, top + 40, ours, pw - 22, 'our term', fill=ROLE['green'])
        d.add(f'<path d="M{px + 12:g} {top + 54:g}H{px + pw - 12:g}" stroke="{CARD_STROKE}"/>')
        fits(meaning, 'm', pw - 22, 'primitive meaning')
        d.text(px + 12, top + 76, meaning, 'm', fill=MUT)
        px += pw + 8
    _said(d, M + 20, y + dh - 40, full - 40,
          ['Top line: what dsh calls it. Second line: what it is called here.',
           'Restated in Python, because a row has to run inside this desk’s data and gates.'], 'dsh note')

    # --- 07: what is bolted shut --------------------------------------------------------
    y = y + dh + 48
    eh = 168
    d.section(y - 12, '07 · WHAT HAS NO SOCKET')
    top = _panel(d, M, y, full, eh, 'green', 'lock', 'Bolted to the host', 'NOT A ROW')
    xs, cw = columns(3, gap=12, x0=M + 16, w=full - 32)
    for x, (icon, name, body) in zip(xs, (('balance', 'Settlement', 'win, loss or ungradeable'),
                                          ('record', 'The ledger', 'every call, the losses too'),
                                          ('shield', 'Risk limits', 'checked on every plan'))):
        d.add(f'<rect x="{x:g}" y="{top - 12:g}" width="{cw:g}" height="62" rx="9" fill="{TINT["green"]}" '
              f'stroke="{ROLE["green"]}" stroke-opacity=".35"/>')
        for bx, byy in ((x + 9, top - 3), (x + cw - 9, top - 3), (x + 9, top + 41), (x + cw - 9, top + 41)):
            d.add(f'<circle cx="{bx:g}" cy="{byy:g}" r="3.2" fill="#ffffff" stroke="{ROLE["green"]}"/>'
                  f'<path d="M{bx - 2:g} {byy - 2:g}l4 4" stroke="{ROLE["green"]}"/>')
        d.icon(icon, x + 22, top - 2, 'green')
        d.text(x + 54, top + 14, name, 'b')
        d.text(x + 54, top + 36, body, 'm', fill=MUT)
        fits(body, 'm', cw - 76, 'bolted')
    _said(d, M + 20, y + eh - 22, full - 40,
          ['No row can mark its own call, pick a kinder reference price or keep a result off the record.'],
          'bolted note')
    return d.render(y + eh + M)



#: One real call, `dec-6d9e8bdc8817` in memory/decisions.jsonl: Goldwind, 2026-10-08.
CALL = {'name': 'Goldwind · 02208', 'ticker': '02208', 'date': '2026-10-08', 'under_ma200_pct': 31.8,
        'act': 8.97, 'dead': 8.923, 'sessions': 5, 'reference': 8.645, 'next_pct': -4.2221,
        'confidence': 0.34, 'outcome': 'loss', 'id': 'dec-6d9e8bdc8817'}
#: Goldwind's daily bars around that call, as memory/bars/02208.json holds them:
#: (session, open, high, low, close). The reference is the open of 2026-10-08 and
#: the mark is the close of the session after it.
CALL_BARS = (('2026-09-29', 8.74, 8.835, 8.61, 8.795), ('2026-09-30', 8.745, 8.97, 8.71, 8.92),
             ('2026-10-02', 8.92, 8.92, 8.57, 8.835), ('2026-10-05', 8.97, 8.97, 8.755, 8.805),
             ('2026-10-06', 8.805, 8.925, 8.745, 8.82), ('2026-10-07', 8.82, 8.82, 8.52, 8.72),
             ('2026-10-08', 8.645, 8.71, 8.305, 8.305), ('2026-10-09', 8.46, 8.475, 8.21, 8.28))


def _minus(text):
    return str(text).replace('-', '−')


def _tick(d, x, y, role='green'):
    """A check mark, set on a text baseline."""
    _line(d, f'M{x:g} {y - 5:g}l4 4l8 -9', ROLE[role], BOLD)


def _cross(d, x, y, role='warm'):
    _line(d, f'M{x:g} {y - 9:g}l8 8M{x + 8:g} {y - 9:g}l-8 8', ROLE[role], BOLD)


def _pair(d, x, y, w, key, value, where, ink=INK, rule=True):
    """One line of a form: what it is on the left, the value it holds on the right."""
    if width(key, 'm') + width(value, 'b') + 10 > w:
        WARN.append(f'{where}: "{key}" and "{value}" do not fit {w:.0f}')
    d.text(x, y, key, 'm', fill=MUT)
    d.text(x + w, y, value, 'b', anchor='end', fill=ink)
    if rule:
        d.add(f'<path d="M{x:g} {y + 9:g}H{x + w:g}" stroke="{CARD_STROKE}"/>')


def strategy_plugins():
    """One real call: the row you can swap computed a reading, and code that is not a row judged it."""
    call = CALL
    d = D('Plugins: one real call, the row you can swap and the code that judged it',
          'Five numbered steps of one real call, Goldwind on 2026-10-08. One: the factors row, '
          'drawn as a module in its socket with an empty socket for a row of your own beside it, '
          'computed one reading: trend off, price 31.8 percent under its 200-day average. Two: the '
          'model argued a bull case and a bear case over that reading. Three: the plan on paper, '
          'watch, act only above 8.97 within five sessions, dead at 8.923, confidence 0.34. Below '
          'a line marked "not rows": four, a chart of Goldwind\'s eight daily bars to 2026-10-09 '
          'with the act and dead prices ruled across it; code took the open of 2026-10-08, 8.645, '
          'as the reference, marked the next close, 8.28, 4.22 percent lower and called it a loss. '
          'Five, the ledger entry as it is stored, decision dec-6d9e8bdc8817 with its outcome. No '
          'row can mark its own call, pick a kinder reference, change the outcome or keep it off '
          'the ledger.')
    y = d.header('CLAWOCK · PLUGINS',
                 ['Swap what computes. Not what a result is allowed to do.'],
                 [f'One real call, {call["name"]}, {call["date"]}: which step was a row, and which were not.'],
                 [('a row · swap it', 'blue'), ('agent · LLM', 'slate'), ('code · not a row', 'green'),
                  ('the case against · the loss', 'warm'), ('the record', 'violet')])
    full, gap = d.pw - 2 * M, 24

    # --- 01: the row in its socket, and the one reading it handed over -----------
    y += 44
    ah = 300
    d.section(y - 12, '01 · A ROW COMPUTED ITS NUMBERS')
    top = _panel(d, M, y, full, ah, 'blue', 'plug', 'One row, one socket, one reading', 'THE STEP YOU CAN SWAP')
    d.text(M + 20, top, 'THE ROW THAT RAN', 'kick', fill=ROLE['blue'])
    bx, by, bw = M + 36, top + 14, 262
    d.add(f'<path d="M{bx - 12:g} {by + 6:g}V{by + 2 * BLADE + 28:g}" stroke="{ROLE["green"]}" '
          f'stroke-opacity=".35" stroke-width="6" stroke-linecap="round"/>')
    _blade(d, bx, by, bw, 'factors', 'quant_factors', role='blue')
    _line(d, f'M{bx + 30:g} {by + BLADE + 8:g}v18m-5 -6l5 6l5 -6M{bx + 46:g} {by + BLADE + 26:g}v-18m-5 6l5 -6l5 6',
          ROLE['blue'])
    d.text(bx + 62, by + BLADE + 22, 'or swap in', 'm', fill=MUT)
    _socket(d, bx, by + BLADE + 34, bw)
    d.text(bx + 26, by + BLADE + 54, 'your own row', 'b', fill=MUT)
    d.text(bx + 26, by + BLADE + 72, 'apply(ctx, config)', 'code', fill=FAINT)
    _said(d, M + 20, top + 166, 310, ['Twelve more live rows sit in sockets', 'like this one.'], 'rows note')
    ox, ow = M + 354, full - 354 - 16
    d.text(ox, top, 'WHAT IT HANDED OVER', 'kick', fill=ROLE['blue'])
    _tile(d, ox, by, ow, 126, 'blue', strong=True)
    d.text(ox + 16, by + 30, call['name'], 'h')
    d.tag(ox + ow - 14, by + 28, 'TREND OFF', 'warm', anchor='end')
    # The price as a share of its own 200-day average: the whole bar is the average.
    bar = ow - 32
    share = 1 - call['under_ma200_pct'] / 100
    d.add(f'<rect x="{ox + 16:g}" y="{by + 44:g}" width="{bar:g}" height="10" rx="5" fill="#ffffff"/>')
    d.add(f'<rect x="{ox + 16:g}" y="{by + 44:g}" width="{bar * share:g}" height="10" rx="5" fill="{ROLE["blue"]}" '
          f'fill-opacity=".7"/>')
    d.text(ox + 16, by + 78, 'price', 'm', fill=ROLE['blue'])
    d.text(ox + 16 + bar, by + 78, f'{call["under_ma200_pct"]}% under its 200-day average', 'b', anchor='end')
    _said(d, ox + 16, by + 106, bar, ['computed from Goldwind’s daily bars'], 'reading source')
    d.wire(f'M{bx + bw:g} {by + BLADE / 2:g}H{ox - 2:g}', pulses=(0,), kind='data', carry='factor')
    _said(d, ox, top + 166, ow, ['A row turns inputs into a reading, and nothing more.'], 'row note')
    _said(d, M + 20, y + ah - 22, full - 40,
          ['A row declares its inputs, its units and what it holds when it cannot measure. A broken row fails alone.'],
          'rows footer')

    # --- 02 and 03: the argument over that reading, and the plan it left ---------
    a_bottom = y + ah
    y = a_bottom + 48
    bw = 584
    bx2, bw2 = M + bw + gap, full - bw - gap
    bull = ('The only one of its peers with a confirmation price you could act on, '
            'and the book has almost nothing that is not Hong Kong tech or AI.')
    bear = ('Trend off, 31.8% under the average, four risk limits already tripped: '
            'adding the weakest position on the weakest evidence.')
    xs, cw = columns(2, gap=12, x0=M + 16, w=bw - 32)
    cases = [(name, icon, role, _wrap(case, 'm', cw - 28))
             for name, icon, role, case in (('Bull', 'up', 'green', bull), ('Bear', 'down', 'warm', bear))]
    th = 46 + 20 * max(len(lines) for *_, lines in cases)
    bh = 62 + th + 58
    d.down(M + 330, a_bottom, y, pulses=(0, 1.1), kind='data', carry='factor')
    d.section(y - 12, '02 · THE MODEL ARGUED BOTH SIDES')
    top = _panel(d, M, y, bw, bh, 'slate', 'debate', 'Two cases over one reading', 'LLM · READ ONLY')
    for x, (name, icon, role, lines) in zip(xs, cases):
        _tile(d, x, top - 12, cw, th, role)
        d.icon(icon, x + cw - 36, top - 2, role)
        d.text(x + 14, top + 14, [(name, ROLE[role])], 'h')
        _said(d, x + 14, top + 38, cw - 28, lines, f'{name} case')
    d.icon('judge', M + 20, y + bh - 40, 'slate', size=20)
    verdict = ' watch, and write the trigger down before price gets there'
    fits('Judge' + verdict, 'm', bw - 70, 'judge')
    d.text(M + 50, y + bh - 24, [('Judge', INK), (verdict, MUT)], 'm')
    d.section(y - 12, '03 · THE PLAN', x=bx2)
    top = _panel(d, bx2, y, bw2, bh, 'slate', 'clipboard', 'Specific enough to be wrong')
    rows = [('action', 'watch'), ('act only above', f'{call["act"]}'),
            ('within', f'{call["sessions"]} sessions'), ('dead at', f'{call["dead"]}'),
            ('confidence', f'{call["confidence"]} · contested')]
    for i, (key, value) in enumerate(rows):
        _pair(d, bx2 + 20, top + i * 30, bw2 - 40, key, value, 'plan')
    _said(d, bx2 + 20, y + bh - 44, bw2 - 36,
          ['A number the market can prove wrong,', 'on paper before the price gets there.'], 'plan note')
    d.wire(f'M{M + bw:g} {y + bh / 2:g}H{bx2 - 2:g}', pulses=(0,), kind='decision')

    # --- the line: from here down nothing is a row -------------------------------
    b_bottom = y + bh
    line = 'NOT ROWS FROM HERE DOWN · THE SAME CODE JUDGES EVERY STRATEGY'
    edge = M + width(line, 'kick') + 14
    d.text(M, b_bottom + 34, line, 'kick', fill=ROLE['green'])
    _line(d, f'M{edge:g} {b_bottom + 30:g}H{d.pw - M}', ROLE['green'], BOLD)
    y = b_bottom + 92
    ch, w5 = 378, 384
    x4, w4 = M + w5 + gap, full - w5 - gap
    d.down(bx2 + bw2 / 2, b_bottom, y, pulses=(0, 1.3), kind='decision')

    # --- 04: settled on the bars themselves, by code -------------------------------
    d.section(y - 12, '04 · CODE SETTLED IT', x=x4)
    top = _panel(d, x4, y, w4, ch, 'green', 'balance', 'Code settled it', 'NOT THE MODEL · NOT THE ROW')
    c0, step, high, scale = x4 + 52, 44, 9.02, 165

    def at(price):
        return top + 18 + (high - price) * scale
    last = c0 + (len(CALL_BARS) - 1) * step
    for level, role in ((call['act'], 'green'), (call['dead'], 'warm')):
        d.add(f'<path d="M{x4 + 24:g} {at(level):.1f}H{last + 22:g}" stroke="{ROLE[role]}" stroke-width="1.5" '
              f'stroke-dasharray="6 4"/>')
    d.text(x4 + 24, at(call['act']) - 7, f'act only above {call["act"]}', 'm', fill=ROLE['green'])
    d.text(last + 30, at(call['dead']) + 5, f'dead at {call["dead"]}', 'm', fill=ROLE['warm'])
    for i, (session, opened, top_price, low, close) in enumerate(CALL_BARS):
        cx, role = c0 + i * step, 'green' if close >= opened else 'warm'
        body = max(2, abs(at(close) - at(opened)))
        d.add(f'<path d="M{cx:g} {at(top_price):.1f}V{at(low):.1f}" stroke="{ROLE[role]}" stroke-width="1.5"/>')
        d.add(f'<rect x="{cx - 8:g}" y="{min(at(opened), at(close)):.1f}" width="16" height="{body:.1f}" rx="2" '
              f'fill="{ROLE[role]}"/>')
        if session[5:] in ('09-29', call['date'][5:]):
            d.text(cx, top + 176, session[5:], 'code', anchor='middle', fill=MUT)
    close = CALL_BARS[-1][4]
    ref_y, close_y, rx = at(call['reference']), at(close), last + 34
    d.add(f'<path d="M{last - step - 8:g} {ref_y:.1f}H{rx:g}M{last + 8:g} {close_y:.1f}H{rx:g}" '
          f'stroke="{LINE}" stroke-width="1.5" stroke-dasharray="2 3"/>')
    _line(d, f'M{rx:g} {ref_y:.1f}V{close_y:.1f}M{rx - 5:g} {ref_y:.1f}h10M{rx - 5:g} {close_y:.1f}h10',
          ROLE['warm'], BOLD)
    d.text(rx + 12, ref_y + 5, f'reference {call["reference"]}', 'm')
    d.text(rx + 12, (ref_y + close_y) / 2 + 5, _minus(f'{call["next_pct"]:.2f}%'), 'b', fill=ROLE['warm'])
    d.text(rx + 12, close_y + 5, f'next close {close}', 'm')
    fits(f'reference {call["reference"]}', 'm', x4 + w4 - 16 - rx - 12, 'chart label')
    xs, cw = columns(3, gap=8, x0=x4 + 16, w=w4 - 32)
    for x, (name, body, role) in zip(xs, (('Win', 'not this one', 'green'), ('Loss', 'this call', 'warm'),
                                          ('Ungradeable', 'not this one', 'slate'))):
        _tile(d, x, top + 196, cw, 58, role, strong=name.lower() == call['outcome'])
        d.text(x + 12, top + 220, [(name, ROLE[role])], 'b')
        d.text(x + 12, top + 242, body, 'm', fill=MUT)
        fits(body, 'm', cw - 22, 'verdict body')
    _said(d, x4 + 20, top + 280, w4 - 36,
          ['Reference: the first price it could have traded at after the plan',
           'was published. Marked at the next session’s close.'], 'settle note')

    # --- 05: the entry as the ledger holds it, and what no row can do about it ------
    d.section(y - 12, '05 · THE LOSS WENT BACK IN')
    top = _panel(d, M, y, w5, ch, 'violet', 'record', 'The record kept it', 'LEDGER', tint=True)
    wy = _window(d, M + 16, top - 8, w5 - 32, 136, 'decisions.jsonl')
    entry = (f'"decision_id": "{call["id"]}",', f'"ticker": "{call["ticker"]}", "action": "watch",',
             f'"reference_price": {call["reference"]},', f'"benefit_t1_pct": {call["next_pct"]},',
             f'"outcome": "{call["outcome"]}"')
    for i, text in enumerate(entry):
        _code(d, M + 30, wy + 22 + i * 20, text, w5 - 60, 'ledger entry')
    _said(d, M + 20, top + 154, w5 - 36, ['The track record the next brief reads', 'counts it.'], 'record note')
    d.text(M + 20, top + 210, 'NO ROW CAN', 'kick', fill=ROLE['warm'])
    for i, ban in enumerate(('mark its own call', 'pick a kinder reference price',
                             'turn this loss into something else', 'keep it off the ledger')):
        yy = top + 234 + i * 24
        _cross(d, M + 22, yy)
        fits(ban, 'm', w5 - 66, 'ban')
        d.text(M + 44, yy, ban, 'm')
    d.wire(f'M{x4:g} {y + ch / 2:g}H{M + w5 + 2:g}', pulses=(0,), kind='feedback', carry='balance')
    # Back up the margin to the next argument, clear of every pane.
    d.wire(f'M{M} {y + ch / 2 + 40:g}H{M - 13}V{a_bottom + 48 + bh / 2:g}H{M - 2}', pulses=(0, 4), dur=10,
           kind='feedback', packet=False)
    bottom = y + ch
    note = 'Replace the factors row and Goldwind’s line is computed another way. Steps 04 and 05 do not move.'
    fits(note, 'm', full - 40, 'plugins note')
    d.text(M + 20, bottom + 36, note, 'm', fill=MUT)
    return d.render(bottom + 36 + M)


#: One real search, as memory/strategy-lab/ledger.jsonl and registrations.jsonl hold it:
#: `rsi` recorded 2026-10-12 on the desk's 28 names, and the same search on the
#: 16 confirmed-adjusted names that every later entry carries. The grid is the
#: `space` the rsi row declares in config/strategy-plugins.json. The figure draws
#: these records and nothing else; `strategy-lab evolution rsi` prints the current run.
RSI_RUN = {
    'date': '2026-10-12',
    'periods': (5, 7, 9, 14, 21, 28), 'directions': ('momentum', 'reversion'),
    'registered': ('reversion', 14),
    'selected': ('momentum', 28),
    'names': 28, 'later_sessions': 705, 'needs_sessions': 60,
    'beats_chance': (.0171, .1117), 'beats_current': (.0408, .2195), 'fitted': 0.0,
    'confirmed': (16, (-.043, .0529)),
    'after_session': '2026-10-09', 'scored': 0,
    'second_opinions': (('net-of-cost', 'after trading costs'), ('statistics-only', 'on the statistics alone')),
}


def strategy_evolution():
    """A strategy searching its own setting, drawn from one real run, and where that stops."""
    run = RSI_RUN
    d = D('RSI from search to forward testing in one real run',
          'RSI on 2026-10-12, in five numbered steps. One: the rsi row as the file holds it, with '
          'today\'s setting and the settings it may try; the twelve are drawn as a grid of six '
          'look-back lengths by two ways of reading the number, the row today on 14 sessions read '
          'as a rebound and the search picking 28 sessions read as strength continuing. Two: a gate '
          'judges the best of them on five checks, each with what was measured and what it needs: '
          '705 sessions against 60, a range of 0.0171 to 0.1117 against chance and 0.0408 to 0.2195 '
          'against today\'s setting, both above zero, 0.0 against a ceiling of 0.5, adjusted prices. '
          'Three: two second opinions, after trading costs and on the statistics alone, would pass '
          'it. Four: the ledger holds two entries, a candidate on all 28 names and a refusal on the '
          '16 whose prices were confirmed as adjusted, whose range, minus 0.043 to 0.0529, crosses '
          'zero. Five: only later sessions count from here, none of 60 scored yet, and the edit to '
          'the row, 14 sessions to 28, has not been proposed and would need a person\'s review.')
    y = d.header('CLAWOCK · A STRATEGY THAT SEARCHES ITSELF',
                 ['One RSI candidate, two different verdicts.'],
                 [f'One real search, drawn from the ledger: RSI on {run["date"]}, {run["names"]} names, '
                  'Goldwind among them.'],
                 [('the row · measured', 'blue'), ('code gate · passed', 'green'), ('refused · your review', 'warm'),
                  ('second opinion', 'slate'), ('the ledger', 'violet')])
    full, gap = d.pw - 2 * M, 24
    now, picked = run['registered'], run['selected']

    # --- 01: the row as the file holds it, and the grid it declares ----------------
    y += 44
    ah = 318
    d.section(y - 12, '01 · IT TRIES ONLY WHAT WAS DECLARED')
    top = _panel(d, M, y, full, ah, 'blue', 'config', 'Six look-backs, two readings', 'ALL 12 COUNTED')
    wy = _window(d, M + 16, top - 8, full - 32, 96, 'strategy-plugins.json')
    listing = ((0, '{"id": "rsi", "module": "…plugins.rsi", "config": {', None),
               (1, f'"params": {{"period": {now[1]}, "direction": "{now[0]}"}},', 'today’s setting'),
               (1, '"space": {"period": [' + ', '.join(map(str, run['periods'])) + '], "direction": ['
                + ', '.join(f'"{name}"' for name in run['directions']) + ']}}}', 'what it may try'))
    for i, (indent, text, says) in enumerate(listing):
        _code(d, M + 30 + indent * 16, wy + 22 + i * 20, text, full - 220, 'rsi row')
        if says:
            d.text(M + full - 30, wy + 22 + i * 20, says, 'code', anchor='end', fill=FAINT)
    gx, gy, cw, ch, cg = M + 176, top + 106, 96, 40, 8
    reads = {'momentum': 'strength continues', 'reversion': 'a rebound is due'}
    for row, direction in enumerate(run['directions']):
        cy = gy + row * (ch + cg)
        d.text(M + 20, cy + 17, direction, 'b')
        d.text(M + 20, cy + 35, reads[direction], 'm', fill=MUT)
        for col, period in enumerate(run['periods']):
            x = gx + col * (cw + cg)
            mark = {now: ('today', INK), picked: ('picked', ROLE['green'])}.get((direction, period))
            rim = (f'stroke="{mark[1]}" stroke-width="2"' if mark else f'stroke="{ROLE["blue"]}" stroke-opacity=".18"')
            d.add(f'<rect x="{x:g}" y="{cy:g}" width="{cw}" height="{ch}" rx="8" '
                  f'fill="{"#ffffff" if mark else TINT["blue"]}" {rim}/>')
            label = f'{period} · {mark[0]}' if mark else str(period)
            d.text(x + cw / 2, cy + 26, label, 'b', anchor='middle', fill=mark[1] if mark else MUT)
    sx = gx + 6 * (cw + cg) + 8
    _said(d, sx, gy + 17, M + full - 20 - sx, ['look-back,', 'in sessions'], 'grid unit')
    _said(d, M + 20, y + ah - 22, full - 40,
          ['Twelve settings, declared before the search. All twelve are counted, so a lucky one cannot pass as '
           'the only one.'], 'grid note')

    # --- 02: the gate, as what was measured against what it needs ------------------
    a_bottom = y + ah
    y = a_bottom + 48
    bh, bw = 306, 584
    bx2, bw2 = M + bw + gap, full - bw - gap
    d.down(M + bw - 60, a_bottom, y, pulses=(0, 1.2), kind='data', carry='sector')
    d.section(y - 12, '02 · A GATE JUDGES THE BEST OF THEM')
    top = _panel(d, M, y, bw, bh, 'green', 'gate', 'Five checks, all passed', 'PYTHON')
    d.text(M + 44, top, 'CHECK', 'kick', fill=FAINT)
    d.text(M + bw - 20, top, 'MEASURED · NEEDS', 'kick', anchor='end', fill=FAINT)
    span = '{} to {}'
    checks = (('sessions it was not tuned on', str(run['later_sessions']), f'at least {run["needs_sessions"]}'),
              ('its ranking beats chance', span.format(*run['beats_chance']), 'above 0'),
              ('and beats today’s setting', span.format(*run['beats_current']), 'above 0'),
              ('chance it was fitted to the past', str(run['fitted']), 'under 0.5'),
              ('prices adjusted for splits', 'yes', ''))
    for i, (label, seen, needs) in enumerate(checks):
        ly = top + 30 + i * 32
        _tick(d, M + 22, ly)
        d.text(M + 44, ly, label, 'm')
        tail = f' · {needs}' if needs else ''
        d.text(M + bw - 20, ly, [(seen, ROLE['green']), (tail, MUT)], 'b', anchor='end')
        if width(label, 'm') + width(seen + tail, 'b') + 34 > bw - 40:
            WARN.append(f'gate check "{label}" does not fit')
        d.add(f'<path d="M{M + 20:g} {ly + 11:g}H{M + bw - 20:g}" stroke="{CARD_STROKE}"/>')
    _said(d, M + 20, top + 204, bw - 36,
          ['A configuration line can make this gate stricter,', 'never looser than the floor in the code.'],
          'gate note')

    # --- 03: second opinions ---------------------------------------------------------
    d.section(y - 12, '03 · SECOND OPINIONS MAY OBJECT', x=bx2)
    top = _panel(d, bx2, y, bw2, bh, 'slate', 'review', 'Other thresholds')
    for i, (name, says) in enumerate(run['second_opinions']):
        yy = top - 10 + i * 88
        _tile(d, bx2 + 16, yy, bw2 - 32, 80, 'slate')
        d.text(bx2 + 30, yy + 24, name, 'code', fill=ROLE['slate'])
        d.text(bx2 + 30, yy + 46, says, 'b')
        _tick(d, bx2 + 30, yy + 67)
        d.text(bx2 + 50, yy + 68, 'would pass it', 'm', fill=ROLE['green'])
        fits(says, 'b', bw2 - 60, 'second opinion')
    _said(d, bx2 + 20, top + 204, bw2 - 36,
          ['They can block. They cannot pass', 'what the gate refused.'], 'opinion note')
    d.wire(f'M{M + bw:g} {y + bh / 2:g}H{bx2 - 2:g}', pulses=(0,), kind='gate')

    # --- 04: the two entries on the ledger, as two measured ranges ----------------------
    b_bottom = y + bh
    y = b_bottom + 48
    lh = 262
    d.down(bx2 + bw2 / 2, b_bottom, y, pulses=(.4,), kind='decision')
    d.down(M + bw - 60, b_bottom, y, pulses=(0, 1.2), kind='gate')
    d.section(y - 12, '04 · THE VERDICT IS WRITTEN DOWN')
    top = _panel(d, M, y, full, lh, 'violet', 'record', 'One run, two entries', 'LEDGER', tint=True)
    confirmed, held = run['confirmed']
    ix0, lo, per = M + 372, -.06, 360 / .19

    def ic(v):
        return ix0 + (v - lo) * per
    zero = ic(0)
    d.add(f'<path d="M{zero:.1f} {top - 14:g}V{top + 104:g}" stroke="{INK}" stroke-width="1.5"/>')
    d.text(zero + 10, top + 122, '0 · the whole range has to stay above it', 'm', fill=MUT)
    entries = ((f'{run["names"]} names', 'every name the lab has prices for', run['beats_chance'], 'green', 'CANDIDATE'),
               (f'{confirmed} names', 'prices confirmed as adjusted', held, 'warm', 'REFUSED'))
    for row, (names, which, (low, top_end), role, verdict) in enumerate(entries):
        ry = top + 12 + row * 56
        d.text(M + 20, ry + 2, names, 'h')
        d.text(M + 20, ry + 24, which, 'm', fill=MUT)
        fits(which, 'm', ic(low) - 16 - M - 20, 'entry')
        d.add(f'<rect x="{ic(low):.1f}" y="{ry - 9:g}" width="{ic(top_end) - ic(low):.1f}" height="12" rx="6" '
              f'fill="{ROLE[role]}" fill-opacity=".8"/>')
        d.text(ic(low), ry + 24, _minus(low), 'b')
        d.text(ic(top_end), ry + 24, _minus(top_end), 'b', anchor='end')
        d.tag(M + full - 20, ry + 2, verdict, role, anchor='end')
    _said(d, M + 20, top + 160, full - 40,
          [f'On the {confirmed} confirmed names, Goldwind among them, the search is refused: its range crosses zero.',
           f'The result leans on the other {run["names"] - confirmed}, where one provider’s word is all there is.'],
          'ledger note')

    # --- 05: what counts from here, and the edit nobody has made --------------------------
    l_bottom = y + lh
    y = l_bottom + 48
    ch, cw1 = 252, 552
    cx2, cw2 = M + cw1 + gap, full - cw1 - gap
    d.down(M + cw1 - 60, l_bottom, y, pulses=(0, 1.2), kind='feedback', carry='record')
    d.section(y - 12, '05 · THEN IT HAS TO KEEP WORKING')
    top = _panel(d, M, y, cw1, ch, 'blue', 'clock', 'Only later days count now', 'LATER DAYS')
    p0, p1 = M + 20, M + cw1 - 20
    for i, (label, value, share) in enumerate(
            (('what the search was judged on', f'{run["later_sessions"]} sessions', 1),
             (f'scored since {run["after_session"]}', f'{run["scored"]} of {run["needs_sessions"]} sessions',
              run['scored'] / run['needs_sessions']))):
        py = top + 2 + i * 58
        d.text(p0, py, label, 'm', fill=MUT)
        d.text(p1, py, value, 'b', anchor='end')
        d.add(f'<rect x="{p0:g}" y="{py + 10:g}" width="{p1 - p0:g}" height="12" rx="6" fill="#ffffff" '
              f'stroke="{ROLE["blue"]}" stroke-opacity=".5"/>')
        if share:
            d.add(f'<rect x="{p0:g}" y="{py + 10:g}" width="{(p1 - p0) * share:g}" height="12" rx="6" '
                  f'fill="{ROLE["blue"]}" fill-opacity=".7"/>')
    _said(d, p0, top + 130, cw1 - 36,
          [f'Automatic adoption needs {run["needs_sessions"]} later sessions,',
           'a gain after costs and an adjusted-price check.', 'This candidate failed that check.'], 'registration note')
    d.section(y - 12, 'YOUR REVIEW', x=cx2)
    d.card(cx2, y, cw2, ch, 'warm', tint=True)
    d.text(cx2 + 20, y + 32, 'The row stays yours', 'h')
    fits('The row stays yours', 'h', cw2 - 46 - d.tag(cx2 + cw2 - 16, y + 30, 'HUMAN', 'warm', anchor='end'),
         'your review')
    top = y + 62
    wy = _window(d, cx2 + 16, top - 8, cw2 - 32, 84, 'row edit · not proposed')
    for i, (sign, (direction, period), role) in enumerate((('−', now, 'warm'), ('+', picked, 'green'))):
        ly = wy + 22 + i * 24
        d.add(f'<rect x="{cx2 + 22:g}" y="{ly - 15:g}" width="{cw2 - 44:g}" height="21" rx="4" fill="{TINT[role]}"/>')
        d.text(cx2 + 30, ly, sign, 'code', fill=ROLE[role])
        _code(d, cx2 + 48, ly, f'"period": {period}, "direction": "{direction}"', cw2 - 78, 'row edit')
    d.lines(cx2 + 20, top + 104, cw2 - 36, ['Goldwind’s RSI the next morning:', f'still {now[1]} sessions. Nothing changed.'],
            cls='m', lh=21, where='row')
    d.chip(cx2 + 16, y + ch - 46, cw2 - 32, 'strategy-lab row-edits', cls='code', fill=ROLE['warm'])
    d.wire(f'M{M + cw1:g} {y + ch / 2:g}H{cx2 - 2:g}', pulses=(0,), kind='decision')
    bottom = y + ch
    note = 'Code can switch scoring inputs or restore the control. The search itself places no order.'
    fits(note, 'm', full - 40, 'evolution note')
    d.text(M + 20, bottom + 36, note, 'm', fill=MUT)
    return d.render(bottom + 36 + M)


#: One real proposal, `prop-7c966b4a33172e8c` in memory/proposals.jsonl: a trim of
#: MiniMax the registered policy objected to twice and no channel refused. Its
#: call, `dec-ec2d9b719e87`, never triggered. `lot` is the board lot in portfolio.json.
PROPOSAL = {'id': 'prop-7c966b4a33172e8c', 'decision': 'dec-ec2d9b719e87', 'name': 'MiniMax · 00100',
            'ticker': '00100', 'date': '2026-10-12', 'action': 'trim_on_rebound', 'shares': 20, 'lot': 20,
            'above': 225.0, 'within': 1, 'under': 213.0, 'horizon': 5, 'probability': 0.55,
            'confidence': 0.58, 'receipt': 'cr-de7febf6a9806a14', 'sigma': -1.14738,
            'objections': ('STRAT_SELL_WITHOUT_ESCALATED_EVENT', 'STRAT_ACTIVE_WITHOUT_CATALYST'),
            'status': 'filed', 'outcome': 'not_triggered'}
#: The comparison's three arms, and the first plan date any of them recorded a proposal.
TRIAL = {'arms': (('old_policy', 'the policy as it was'), ('observations_only', 'measured inputs only'),
                  ('policy_reference', 'the policy as a reference')), 'start': '2026-10-13'}


def proposal_review():
    """One real proposal the policy objected to: three channels, four outcomes, and what the record then shows."""
    prop, trial = PROPOSAL, TRIAL
    d = D('Open proposals: one real proposal the policy objected to twice, and what the record kept',
          'Five numbered steps of one real proposal, MiniMax on 2026-10-12. One: the model proposes to '
          'trim 20 shares if the price rebounds above 225 within one session, and forecasts with '
          'probability 0.55 that it closes under 213 on the fifth session. Two: code reviews it on '
          'three channels; facts and feasibility can refuse it and did not, the strategy channel can '
          'only object and objected twice: a sale without an escalated event, an active move without '
          'a catalyst. Three: of the four outcomes the record keeps, published, published over an '
          'objection, refused and unpublished, this one was published with its objections attached. '
          'Four: the record is read on two separate axes; its payoff is not triggered, because the '
          'price never traded above 225, and its forecast is scored on its own. Five: a comparison of '
          'three arms, old policy, observations only and policy reference, frozen before it starts, '
          'with first records on 2026-10-13. Nothing is promoted and no order is placed.')
    y = d.header('CLAWOCK · PROPOSALS AND EVIDENCE',
                 ['A different strategy can still be a valid proposal.'],
                 [f'One real proposal, {prop["name"]}, {prop["date"]}: the registered policy objected twice. '
                  'It was still filed.'],
                 [('the model’s proposal', 'slate'), ('code review · can refuse', 'green'),
                  ('objection · refusal', 'warm'), ('the method record', 'violet'), ('evaluation', 'blue')])
    full, gap = d.pw - 2 * M, 24

    # --- 01: the proposal, as its record holds it ---------------------------------
    y += 44
    ah, aw = 322, 400
    ax2, aw2 = M + aw + gap, full - aw - gap
    d.section(y - 12, '01 · THE MODEL PROPOSES')
    top = _panel(d, M, y, aw, ah, 'slate', 'lens', 'An open proposal', 'LLM')
    d.chip(M + 16, top - 12, 204, prop['id'], cls='code', fill=ROLE['slate'])
    form = (('action', prop['action']), ('size', f'{prop["shares"]} shares'),
            ('act only above', f'{prop["above"]:g}, within {prop["within"]} session'),
            ('it forecasts a close under', f'{prop["under"]:g} on session {prop["horizon"]}'),
            ('with probability', f'{prop["probability"]}'), ('confidence', f'{prop["confidence"]}'))
    for i, (key, value) in enumerate(form):
        _pair(d, M + 20, top + 44 + i * 30, aw - 40, key, value, 'proposal')
    _said(d, M + 20, y + ah - 22, aw - 36, ['Its own hypothesis and method, as written.'], 'proposal note')

    # --- 02: three channels, two that can refuse ---------------------------------------
    d.section(y - 12, '02 · CODE REVIEWS IT ON THREE CHANNELS', x=ax2)
    top = _panel(d, ax2, y, aw2, ah, 'green', 'checks', 'Two can refuse it. One can only object.', 'PYTHON')
    xs, cw = columns(2, gap=12, x0=ax2 + 16, w=aw2 - 32)
    channels = (('filing', 'Facts', 'one cited calculation', prop['receipt']),
                ('book', 'Feasibility', f'{prop["shares"]} shares to sell', f'one board lot of {prop["lot"]}'))
    for x, (icon, name, first, second) in zip(xs, channels):
        _tile(d, x, top - 12, cw, 118, 'green')
        d.icon(icon, x + 12, top - 2, 'green', size=20)
        d.text(x + 40, top + 14, name, 'b')
        d.text(x + 12, top + 42, first, 'm', fill=MUT)
        d.text(x + 12, top + 62, second, 'code' if second == prop['receipt'] else 'm', fill=MUT)
        fits(second, 'code', cw - 22, 'channel')
        _tick(d, x + 12, top + 89)
        d.text(x + 32, top + 90, 'could refuse · did not', 'm', fill=ROLE['green'])
        fits('could refuse · did not', 'm', cw - 44, 'channel verdict')
    sy = top + 118
    _tile(d, ax2 + 16, sy, aw2 - 32, 122, 'warm', strong=True)
    d.icon('judge', ax2 + 28, sy + 10, 'warm', size=20)
    d.text(ax2 + 56, sy + 26, 'Strategy', 'b')
    d.tag(ax2 + aw2 - 28, sy + 26, 'CAN ONLY OBJECT', 'warm', anchor='end')
    d.text(ax2 + 28, sy + 54, f'objected {len(prop["objections"])} times: the registered policy disagrees', 'm')
    for i, code in enumerate(prop['objections']):
        _code(d, ax2 + 28, sy + 78 + i * 20, code, aw2 - 56, 'objection', fill=ROLE['warm'])
    d.wire(f'M{M + aw:g} {y + ah / 2:g}H{ax2 - 2:g}', pulses=(0,), kind='decision')

    # --- 03: the record keeps every outcome ---------------------------------------
    a_bottom = y + ah
    y = a_bottom + 48
    bh = 196
    d.down(ax2 + aw2 / 2, a_bottom, y, pulses=(0, 1.2), kind='gate')
    d.section(y - 12, '03 · EVERY OUTCOME IS KEPT')
    top = _panel(d, M, y, full, bh, 'violet', 'record', 'Refused and unpublished proposals still count',
                 'THE METHOD RECORD', tint=True)
    xs, cw = columns(4, gap=12, x0=M + 16, w=full - 32)
    for x, (name, body, role, this) in zip(xs, (('Published', 'both checks passed', 'green', False),
                                                ('Published over objection', 'objection stays attached', 'warm', True),
                                                ('Refused', 'false claim or infeasible', 'warm', False),
                                                ('Unpublished', 'still in the denominator', 'slate', False))):
        rim = 'stroke-width="2"' if this else 'stroke-opacity=".45"'
        d.add(f'<rect x="{x:g}" y="{top - 12:g}" width="{cw:g}" height="90" rx="9" fill="#ffffff" '
              f'stroke="{ROLE[role]}" {rim}/>')
        d.text(x + 12, top + 15, [(name, ROLE[role])], 'b')
        d.text(x + 12, top + 37, body, 'm', fill=MUT)
        if this:
            d.text(x + 12, top + 62, prop['id'], 'code', fill=ROLE[role])
        else:
            d.text(x + 12, top + 62, 'not this one', 'm', fill=FAINT)
        fits(name, 'b', cw - 22, 'outcome')
        fits(body, 'm', cw - 22, 'outcome body')
        fits(prop['id'], 'code', cw - 22, 'outcome id')
    _said(d, M + 20, top + 110, full - 40,
          ['Each record freezes the method text, forecast, inputs and review. '
           'Revisions append; nothing is rewritten.'], 'record note')

    # --- 04 and 05: two readings of that record ------------------------------------
    b_bottom = y + bh
    y = b_bottom + 48
    ch, w4 = 262, 520
    x5, w5 = M + w4 + gap, full - w4 - gap
    d.down(M + 330, b_bottom, y, pulses=(0, 1.2), kind='feedback', carry='record')
    d.down(x5 + w5 / 2 + 60, b_bottom, y, pulses=(.6, 1.8), kind='feedback', carry='record')
    d.section(y - 12, '04 · READ ON TWO AXES')
    top = _panel(d, M, y, w4, ch, 'blue', 'balance', 'Payoff and being right, scored apart')
    xs, cw = columns(2, gap=12, x0=M + 16, w=w4 - 32)
    axes = (('DID IT PAY', prop['outcome'].replace('_', ' '), 'slate',
             [f'it never traded above {prop["above"]:g}:', 'no fill, nothing to count']),
            (f'WAS {prop["probability"]} RIGHT', f'under {prop["under"]:g}, session {prop["horizon"]}', 'blue',
             ['scored on its own, once', 'that session has closed']))
    for x, (kicker, value, role, lines) in zip(xs, axes):
        _tile(d, x, top - 12, cw, 128, role)
        d.text(x + 14, top + 12, kicker, 'kick', fill=ROLE[role])
        d.text(x + 14, top + 40, value, 'h')
        fits(value, 'h', cw - 26, 'axis value')
        _said(d, x + 14, top + 66, cw - 26, lines, 'axis note')
    _said(d, M + 20, top + 146, w4 - 36,
          ['A call can be right and still lose money, so neither', 'score stands in for the other.'], 'axes note')
    d.section(y - 12, '05 · FROZEN, THEN RUN FORWARD', x=x5)
    top = _panel(d, x5, y, w5, ch, 'blue', 'replay', 'A comparison frozen before it starts')
    for i, (arm, means) in enumerate(trial['arms']):
        ay = top - 12 + i * 44
        d.add(f'<rect x="{x5 + 16:g}" y="{ay:g}" width="{w5 - 32:g}" height="38" rx="9" fill="{TINT["blue"]}" '
              f'stroke="{ROLE["blue"]}" stroke-opacity=".18"/>')
        d.icon('lock', x5 + 26, ay + 10, 'blue', size=18)
        d.text(x5 + 54, ay + 24, arm, 'code', fill=ROLE['blue'])
        d.text(x5 + w5 - 28, ay + 24, means, 'm', anchor='end', fill=MUT)
        if width(arm, 'code') + width(means, 'm') + 10 > w5 - 82:
            WARN.append(f'arm "{arm}" does not fit')
    _said(d, x5 + 20, top + 146, w5 - 36,
          [f'First records {trial["start"]}. Same capital, costs.', 'A missing mark stays a hole.'], 'trial note')
    bottom = y + ch
    note = 'Evidence for human review: no automatic method promotion, sizing or order placement.'
    fits(note, 'm', full - 40, 'proposal footer')
    d.text(M + 20, bottom + 36, note, 'm', fill=MUT)
    return d.render(bottom + 36 + M)

#: How each coding agent reaches the notes (ops/host/shared-memory/wiring.json lists the
#: entry files `memctl doctor` checks). The memory itself never ships; only the tools do.
AGENTS = (('claude-code', 'Claude Code', 'CLAUDE.md', 'loads index'),
          ('codex', 'Codex', 'AGENTS.md', 'searches on demand'),
          ('deepseek-harness', 'dsh', 'AGENTS.md', 'searches on demand'),
          (None, 'OpenCode', 'AGENTS.md', 'searches on demand'),
          ('antigravity', 'Antigravity', 'AGENTS.md', 'searches on demand'))
#: The shared instructions' own headings, and the index's file-name prefixes.
GUIDANCE = ('# Shared coding-agent guidance', '## Where things live', '## Memory',
            '## Working on this host', '## Delegation')
TOPICS = (('feedback-', 'what the user asked for'), ('lessons-', 'what several incidents taught'),
          ('decision-', 'a product decision'), ('project-', 'how one system works'),
          ('incident-', 'one failure, analysed'), ('reference-', 'where to look something up'),
          ('archive', 'older notes, still searched'))


def shared_memory():
    """site/assets/shared-memory.svg — one store for coding agents; the assistant only reads it."""
    d = D('One memory store for coding agents and the assistant',
          'The shared-memory tools in ops/host/shared-memory, in four numbered parts. One: where work '
          'starts decides which memory it uses. Sessions you open and tasks the agent-dispatch queue '
          'starts, interactive or headless, start in the home folder and use the shared memory; the '
          'OpenClaw assistant starts in its own workspace and uses a locally generated memory '
          'view. Two: Claude Code, Codex, dsh, OpenCode and Antigravity each read their own '
          'instruction file, CLAUDE.md or AGENTS.md, and every one of those files is a link to the same '
          'shared instructions; Claude Code loads the memory index when it starts, the others '
          'search it when a task needs it. Three: there is one copy on disk, the shared instructions '
          'and a memory index of topic notes named by kind, read and written through memory.py; every '
          'write becomes a commit in a history kept outside the notes, with the agent that made it. '
          'Four: what keeps it honest: every change is in the history and can be restored. '
          'Only eligible private archives expire with cleanup enabled. A daily '
          'self-check proves each agent still finds the files from each place work starts, headless '
          'dispatch included; configured assistant sessions can search the store with read-only '
          'tools. The package ships the tools and starts with an empty store.')
    y = d.header('OPS/HOST/SHARED-MEMORY · SHARED AGENT MEMORY',
                 ['Coding agents share one memory store.'],
                 ['Links to one copy, a history of every change, a daily check. You get the tools, not the notes.'],
                 [('where work starts', 'blue'), ('the agents', 'slate'), ('the one copy', 'violet'),
                  ('checked', 'green'), ('kept apart', 'warm')])
    full, gap = d.pw - 2 * M, 24

    # --- 01: the folder work starts in decides the memory -----------------------------
    y += 44
    ah, aw = 116, 470
    ax2, aw2 = M + aw + gap, full - aw - gap
    d.section(y - 12, '01 · WHERE WORK STARTS DECIDES THE MEMORY')
    top = _panel(d, M, y, aw, ah, 'blue', 'clipboard', 'Sessions and queued tasks', 'HOME FOLDER')
    _said(d, M + 20, top + 4, aw - 40,
          ['Opened by you or started by the queue,', 'interactive or headless: the shared memory.'], 'start note')
    top = _panel(d, ax2, y, aw2, ah, 'warm', 'lock', 'The OpenClaw assistant', 'ITS OWN WORKSPACE')
    _said(d, ax2 + 20, top + 4, aw2 - 40,
          ['Reads its locally generated MEMORY.md.', 'Opens store topics on demand (part 04).'],
          'workspace note')

    # --- 02: one target for the agent entry files --------------------------------
    a_bottom = y + ah
    y = a_bottom + 48
    bh = 178
    d.down(M + aw - 90, a_bottom, y, pulses=(0, .9), kind='task', carry='clipboard')
    d.section(y - 12, '02 · EACH AGENT’S OWN FILE IS A LINK')
    top = _panel(d, M, y, full, bh, 'slate', 'link', 'Agent entry files share one target', 'LINKED · NOT COPIED')
    xs, tw = columns(len(AGENTS), gap=12, x0=M + 16, w=full - 32)
    th = 100
    for x, (logo, name, entry, load) in zip(xs, AGENTS):
        _tile(d, x, top - 12, tw, th, 'slate')
        if logo:
            d.logo(logo, x + 14, top + 2, 34)
        else:
            d.wordmark_tile(x + 14, top + 2, 34, '[', ']')
        fits(name, 'b', tw - 70, 'agent name')
        d.text(x + 60, top + 16, name, 'b')
        d.icon('link', x + 60, top + 22, 'slate', size=16)
        _code(d, x + 82, top + 35, entry, tw - 96, 'entry file', fill=MUT)
        fits(load, 'm', tw - 28, 'agent load')
        d.text(x + 14, top + 72, load, 'm', fill=MUT)

    # --- 03: the one copy -------------------------------------------------------------
    b_bottom = y + bh
    y = b_bottom + 56
    ch = 318
    for i, x in enumerate(xs):
        d.wire(f'M{x + tw - 40:g} {y:g}V{b_bottom + 2:g}', pulses=(i * .5,), kind='data', carry='notes')
    d.wire(f'M{xs[1] + tw + 6:g} {b_bottom:g}V{y - 2:g}', pulses=(.3,), kind='feedback')
    d.section(y - 12, '03 · THE STORE')
    top = _panel(d, M, y, full, ch, 'violet', 'notes', 'Shared by the coding agents', 'ONE STORE',
                 tint=True)
    lw = 380
    rx, rw = M + 16 + lw + 16, full - 48 - lw
    wy = _window(d, M + 16, top - 8, lw, 186, 'AGENTS.md · shared rules')
    for i, line in enumerate(GUIDANCE):
        _code(d, M + 30, wy + 24 + i * 22, line, lw - 28, 'guidance', fill=INK if i == 0 else ROLE['violet'])
    wy = _window(d, rx, top - 8, rw, 186, 'MEMORY.md · the index')
    for i, (prefix, kind) in enumerate(TOPICS):
        ly = wy + 22 + i * 21
        _code(d, rx + 14, ly, prefix, 110, 'topic prefix', fill=ROLE['violet'])
        fits(kind, 'm', rw - 140, 'topic kind')
        d.text(rx + 126, ly, kind, 'm', fill=MUT)
    sy = top + 210
    _code(d, M + 20, sy, "$ memory.py add <topic>", 300, 'script', fill=INK)
    _said(d, M + 330, sy, full - 350, ['Every write is a commit in a history kept outside the notes.'], 'script note')
    _said(d, M + 20, sy + 26, full - 40,
          ['The commit names the agent and the dispatched task, so a correction is traceable to who made it.'],
          'copy note', fill=INK)

    # --- 04: what keeps it honest -----------------------------------------------------
    c_bottom = y + ch
    y = c_bottom + 48
    dh = 192
    d.down(M + full / 2, c_bottom, y, pulses=(0,), kind='data')
    d.section(y - 12, '04 · WHAT KEEPS IT HONEST')
    top = _panel(d, M, y, full, dh, 'green', 'checks', 'Checked, recorded, kept apart', 'MEMCTL')
    gx, gw = columns(2, gap=12, x0=M + 16, w=full - 32)
    keeps = (('Every change has an author', 'Recorded in a history; memctl restore undoes it.', 'green'),
             ('Opt-in archive cleanup', 'Expired private notes only. Restore by commit.', 'green'),
             ('The assistant only reads', 'Read-only search for configured sessions.', 'warm'),
             ('You get the tools, not the notes', 'A fresh install starts with an empty store.', 'green'))
    for i, (head, body, role) in enumerate(keeps):
        x, ty = gx[i % 2], top - 12 + (i // 2) * 66
        _tile(d, x, ty, gw, 56, role)
        _tick(d, x + 16, ty + 22, role)
        fits(head, 'b', gw - 56, 'keep head')
        fits(body, 'm', gw - 56, 'keep body')
        d.text(x + 40, ty + 24, head, 'b')
        d.text(x + 40, ty + 44, body, 'm', fill=MUT)
    return d.render(y + dh + M)


LAYOUTS = {
    'plugin-system': plugin_system,
    'strategy-plugins': strategy_plugins,
    'strategy-evolution': strategy_evolution,
    'proposal-review': proposal_review,
    'rsi-loop': rsi_loop,
    'feedback-learning': feedback_learning,
    'decision-pipeline': decision_pipeline,
    'harnesses': harnesses,
    'shared-memory': shared_memory,
    'information-flow': information_flow,
    'architecture': architecture,
    'product-architecture': product_architecture,
    'debate-flow': debate_flow,
}
#: Every file this builder owns: one composition per diagram, at every width.
DIAGRAMS = {f'{name}.svg': draw for name, draw in LAYOUTS.items()}


def main(argv):
    rendered = {name: build() for name, build in DIAGRAMS.items()}
    if WARN:
        print('\n'.join(WARN), file=sys.stderr)
        return 1
    stale = [n for n, svg in rendered.items()
             if not (ASSETS / n).exists() or (ASSETS / n).read_text(encoding='utf-8') != svg]
    if '--check' in argv:
        for n in stale:
            print(f'site/assets/{n} differs from its builder', file=sys.stderr)
        return 1 if stale else 0
    for n in stale:
        (ASSETS / n).write_text(rendered[n], encoding='utf-8')
        print(f'wrote site/assets/{n}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
