"""Pure trading-prose checks shared by workflow and harness output gates."""
import re
from importlib.resources import files


# Typography only. Keep units in sync with prose_claims._numeric_display.
_BARE_SCALAR = re.compile(
    r'[+−-]?\d[\d,.]*(?:[eE][+-]?\d+)?(?:\s*(?:[%％]|股|天|次|倍|个百分点|USD|HKD|只|条))?'
)


def bare_scalar_line(line: str) -> bool:
    payload = line.strip().lstrip('>').strip()
    if payload.startswith(('- ', '* ', '• ')):
        payload = payload[2:].strip()
    return bool(_BARE_SCALAR.fullmatch(payload.strip('*`。 \t')))


def storytelling_prompt():
    return files('clawock').joinpath('trading-prose.md').read_text(encoding='utf-8').strip()


ADVISORY_MARK = '(advisory)'


class Advisory(str):
    """A finding whose severity is assigned by the validator, not its wording."""

    def __new__(cls, message):
        return super().__new__(cls, f'{message} {ADVISORY_MARK}')

# Words that only exist on the writer's side of the prompt. kcn reads the pushed
# message; he never sees a preflight, a decision packet or a context file, so a
# sentence built on them is the prompt showing through rather than analysis.
# Every entry was observed in delivered prose, not guessed: 2026-09-14 HK mid
# "00100 / 02208 / 03032 / 03033 全部 hold_and_watch packet 锁定"; 2026-09-01
# "按 harness 严令只能停在 `add_side_reads: wait`"; 2026-09-09 card "9/9
# preflight 仍 4 breach". 15 of 244 prose bodies sent 2026-08-31..09-14 carried
# one. The first-person kind ("我将为您…" / "根据以上指令") was searched for and
# never found, so it is not listed.
#
# ASCII boundaries are explicit lookarounds: `\b` does not fire between
# "packet" and a following 锁, because CJK characters count as word characters.
PIPELINE_TERMS = (
    'harness', 'preflight', 'postflight', 'packet', 'sidecar',
    'context_id', 'raw_wechat_block', 'wechat_prefix', 'SKILL.md',
)
_PIPELINE_TERM = re.compile(
    r'(?<![A-Za-z0-9_])(' + '|'.join(re.escape(t) for t in PIPELINE_TERMS)
    + r')(?![A-Za-z0-9_])', re.IGNORECASE)


def check_pipeline_self_reference(text, label='散文'):
    """One advisory issue when model-written text names pipeline internals.

    Advisory on purpose, like check_numeric_claims: the sentence around the word
    is usually a correct read ("风控只允许持有观察") phrased in the wrong
    vocabulary, and turning 6% of otherwise good slots into data-block-only sends
    would cost kcn the analysis to spare him one word. The prompt rule in the
    SKILLs is the fix; this is what makes a relapse visible.
    """
    found = []
    for match in _PIPELINE_TERM.finditer(text or ''):
        term = match.group(1).lower()
        if term not in found:
            found.append(term)
    if not found:
        return []
    return [Advisory(f'{label}出现内部管线术语（{", ".join(found)}）—— 读者看不到管线，'
                     '改写成交易语言')]


# A context field or enum name printed in the judgment. The pipeline-term list
# above names words; it cannot name every key, and 2026-09-25 HK 14:33 shipped
# 「本档无实质变化（semantic_unchanged）」 with a clean pass because
# `semantic_unchanged` was on no list. A snake_case identifier (or a `key=value`
# pair: 2026-09-24 US 「CRCL verdict=wait」) is never trading language, so the
# shape is the rule rather than a vocabulary. Escalating, unlike the word list:
# an identifier is unambiguous, and a card that shows one must say so on top.
_IDENTIFIER = re.compile(
    r'(?<![A-Za-z0-9_./-])([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)(?![A-Za-z0-9_])')
# Two letters at least: 「z=2.22」 is the zscore shorthand the card itself
# prints as 「z 2.22」 (2026-09-25 US 22:03), not a field name.
_KEY_VALUE = re.compile(r'(?<![A-Za-z0-9_])([a-z][a-z0-9_]+)\s*=\s*[A-Za-z0-9_]')


# Citation links may carry query parameters. Keep labels and adjacent prose in scope.
_CITATION_URL = re.compile(r'https?://[^\s<>()，。！？；：（）「」《》]+', re.IGNORECASE)


def check_identifier_leak(text, label='判断段'):
    """One escalating issue listing every field/enum identifier in `text`."""
    prose = _CITATION_URL.sub(' ', text or '')
    found = []
    for pattern in (_IDENTIFIER, _KEY_VALUE):
        for match in pattern.finditer(prose):
            if match.group(1) not in found:
                found.append(match.group(1))
    if not found:
        return []
    return [f'{label}出现字段名/内部标识（{", ".join(found[:4])}）—— 读者看不到 context，'
            f'改写成交易语言']


# Context-free hard defects that are never valid trading prose in ANY surface
# (report, intraday, or brief):
# 1. Opaque internal ledger IDs (`dec-*`, `risk-*`, `breach-*`, `ctx-*`, `ep-*`)
# 2. Missing day unit on overdue counts (`硬止损已逾期123`, `未决达100`)
# 3. Verbatim duplicate citations (`《...》（...）`) inside the same paragraph
#
# Deliberately NOT placed here: heuristic bare-float allowlists (empirically
# false-positive on valid brief prose like 「胜率 0.48」/「命中率是 0.61」) or
# context-dependent ticker typo / research tape-conflict checks (owned by
# report-specific validation with context grounding).
HARD_DEFECT = '正文硬伤'
_QUOTED_CITE_STRIP = re.compile(r'《[^》\n]*》(?:[ \t]*（[^）\n]*）)?')
_OPAQUE_INTERNAL_ID = re.compile(
    r'(?<![A-Za-z0-9_-])(?:(?:dec|risk|breach|ctx)-[0-9a-f]{4,}|ep-\d{6,8}-[A-Za-z0-9-]+)(?![A-Za-z0-9_-])',
    re.IGNORECASE,
)
_MISSING_DAYS_UNIT = re.compile(
    r'((?:硬止损|软止损|止损|纪律|风险)?(?:已)?(?:逾期|未决达)\s*\d+)(?=\s*(?:[，,。；;！？!?\n]|$))'
)
_CITE_SPAN = re.compile(r'《[^》\n]{4,}》（[^）\n]{2,}）')


def check_universal_hard_defects(text, *, label='散文', structured=False):
    """Catch unambiguous, style-independent prose hard defects across report/intraday/brief."""
    if not isinstance(text, str) or not text.strip():
        return []
    issues = []
    no_url = _CITATION_URL.sub(' ', text)
    plain = _QUOTED_CITE_STRIP.sub(' ', no_url)

    raw_ids = list(dict.fromkeys(_OPAQUE_INTERNAL_ID.findall(no_url)))
    if raw_ids:
        issues.append(
            f'{HARD_DEFECT}（{label}）：出现裸露内部 ID（{"、".join(raw_ids[:4])}）—— 删除内部 ID，改用可读交易表述'
        )

    missing_units = [] if structured else list(dict.fromkeys(m.group(1) for m in _MISSING_DAYS_UNIT.finditer(plain)))
    if missing_units:
        issues.append(
            f'{HARD_DEFECT}（{label}）：天数缺少单位「天」（{"、".join(missing_units[:4])}）—— 补全「天」'
        )

    dup_cites = []
    for para in re.split(r'\n\s*\n', text):
        seen_para = set()
        for match in _CITE_SPAN.finditer(para):
            cite = match.group(0)
            if cite in seen_para and cite not in dup_cites:
                dup_cites.append(cite[:48] + ('…' if len(cite) > 48 else ''))
            seen_para.add(cite)
    if dup_cites:
        issues.append(
            f'{HARD_DEFECT}（{label}）：同段重复引用同一资讯（{"；".join(dup_cites[:2])}）—— 同一条资讯在段内只引一次'
        )
    return issues


# These are editorial hints. They must never make an otherwise correct report
# drop its judgment or make the editor touch the source data.
_VAGUE_AUTHORITY = re.compile(r'业内普遍认为|业内认为|市场普遍认为|专家普遍认为')
_ATTRIBUTION = re.compile(r'据\s*[^，。！？；：,:]{1,40}|[^，。！？；：,:]{1,40}(?:指出|表示|报道|披露|撰文)[：:]?')
_QUOTED = re.compile(r'《[^》\n]*》|“[^”\n]*”|「[^」\n]*」|『[^』\n]*』|"[^"\n]*"')
_STOCK_CLOSER = re.compile(r'^\s*(?:总而言之|综上所述|归根结底)[，,]\s*(.+)')
_GENERIC_CLOSER = re.compile(r'(?:仍需|继续|保持|建议|需要|应当)?\s*(?:谨慎|关注|观望|观察|耐心|跟踪)[。！!\s]*$')
# Plumbing and evidence do not count as the author's own explanation.
_PROSE_DECORATION = re.compile(
    r'\[\[[^\r\n]*?\]\]|<!--.*?-->|&lt;!--.*?-->|'
    r'!?\[[^\]\n]*\]\((?:[^()\n]|\([^()\n]*\))*\)|'
    r'https?://[^\s<>，。！？；「」《》]+|`[^`\n]*`|'
    r'《[^》\n]*》(?:[ \t]*（[^）\n]*）)?|'
    r'“[^”\n]*”|「[^」\n]*」|『[^』\n]*』',
    re.DOTALL,
)
_PLACEHOLDER_TEXT = re.compile(
    r'(?:今天|本档|本周|目前|暂时)?(?:没(?:有)?|暂无|无)(?:可用(?:的)?)?数据|'
    r'(?:今天|本档|本周)?数据(?:尚)?未取到|'
    r'看情况|继续观察|维持观望|后续再看|总而言之|综上所述|归根结底'
)
_HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]')
MIN_NARRATIVE_HAN = 6


_MIN_SUBSTANTIVE_HAN = 3


def has_han_narrative(text, *, structured=False):
    """Count a small floor of author-written Han characters outside references.

    Pure placeholder sentences (e.g. 「今天没数据。」「继续观察」) contribute no
    substantive narrative, whereas a real judgment sentence that starts with a
    data-gap note (e.g. 「无数据，趋势向上」「无数据不影响判断」) keeps its full
    sentence count once it carries genuine non-placeholder prose.
    """
    plain = '\n'.join(line for _, line in section_prose_lines(text)
                      if not line.lstrip().startswith(('>', '#')))
    plain = _PROSE_DECORATION.sub(' ', plain)
    if structured:
        return len(_HAN.findall(plain)) >= MIN_NARRATIVE_HAN
    total = 0
    for sentence in _SENTENCE_END.split(plain):
        if not sentence.strip():
            continue
        real = len(_HAN.findall(_PLACEHOLDER_TEXT.sub(' ', sentence)))
        total += len(_HAN.findall(sentence)) if real >= _MIN_SUBSTANTIVE_HAN else real
    return total >= MIN_NARRATIVE_HAN


MEASUREMENT = '\uFFF0'
CITATION = '\uFFF1'
_SENTENCE_END = re.compile(r'[。！？；!?;\n]')


def check_storytelling(draft, label, *, dense_measurements=True, repeated_measurement=False):
    """Flag rhetorical tics and strings of measurements in authored prose."""
    findings = []
    sentences = _SENTENCE_END.split(_QUOTED.sub(' ', draft))
    if any(_VAGUE_AUTHORITY.search(sentence) and CITATION not in sentence
           and not _ATTRIBUTION.search(sentence) for sentence in sentences):
        findings.append('归因没说是谁')
    lines = draft.rstrip().splitlines()
    if lines and (closer := _STOCK_CLOSER.match(lines[-1])) and _GENERIC_CLOSER.fullmatch(closer[1]):
        findings.append('套话收尾')
    if any(sentence.count('——') > 1 for sentence in sentences):
        findings.append('一句里连用破折号')
    if dense_measurements and any(sentence.count(MEASUREMENT) >= 3 for sentence in sentences):
        findings.append('一句里连报多项读数')
    if repeated_measurement:
        findings.append('重复引用同一数值字段')
    if not findings:
        return []
    return [Advisory(f'{label}写作提示（{"、".join(findings)}），留下影响判断的那件事')]


_FENCE_LINE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')


def section_prose_lines(text):
    """Yield (offset, line) for lines outside Markdown fenced code blocks."""
    fence = None
    offset = 0
    for raw_line in (text or '').splitlines(keepends=True):
        line = raw_line.rstrip('\r\n')
        match = _FENCE_LINE.match(line)
        if fence:
            if (match and match[1][0] == fence[0] and len(match[1]) >= len(fence)
                    and not match[2].strip(' \t')):
                fence = None
        elif match and (match[1][0] == '~' or '`' not in match[2]):
            fence = match[1]
        else:
            yield offset, line
        offset += len(raw_line)


_PEER_NAG = (
    (re.compile(r'^\s*(?:题材|板块|同业)\s*[加减强弱+−-][，,、 /]+(?:自己|个股|自身)\s*[加减强弱+−-]'), '用实际同业差别代替四选一开头'),
    (re.compile(r'^\s*(?:这一格还是老样子[，,]\s*)?(?:继续观察|维持观望|看情况)[。！\s]*$'), '写明继续观察的具体条件'),
    (re.compile(r'^\s*(?:被市场抛售[，,]\s*所以掉队|跟板块\s*beta[，,]\s*没有自己的消息)[。！\s]*$', re.I), '指出判断所依据的成交、同行或消息'),
)


def peer_style_issues(value):
    if not isinstance(value, str):
        return []
    return [Advisory(f'简报同业判断：{note}') for pattern, note in _PEER_NAG
            if pattern.search(value)]
