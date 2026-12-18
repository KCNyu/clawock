"""
Shared safe-write helpers for portfolio.json and other critical state files.

Atomic write pattern: write to a sibling .tmp file, fsync, then os.replace().
On POSIX os.replace is atomic — the file at the final path is either the old
content or the new content; never partial / truncated.

Strict JSON: `NaN`, `Infinity` and `-Infinity` are Python-specific tokens that
`json.dump` emits by default and that no strict parser accepts — including the
browser's `JSON.parse`, which consumes every file under `assets/data/`. One
non-finite float therefore takes the whole dashboard card down, and the ratio
computations upstream (β, Sharpe, correlation) produce them from degenerate
windows without anyone writing a literal `nan`. `json_repair` already refuses
these tokens on the read side; this module closes the same hole on the write
side.
"""
import contextlib
import copy
import fcntl
import hashlib
import json
import math
import os
import sys
import tempfile
from typing import Any
from datetime import datetime, timezone
from pathlib import Path


@contextlib.contextmanager
def file_lock(path: str):
    """Advisory exclusive flock on `<path>.lock`, held for the `with` block.

    Atomic write (safe_write_json) prevents a *half-written* file, but NOT a
    lost update: two writers that both load -> modify-in-memory -> write will
    have the second clobber the first's fields (the load-modify-write race that
    has bitten portfolio.json, e.g. the gold-vs-market overlap). Hold this lock
    across the WHOLE read-modify-write so writers serialize. Keep the critical
    section short — do any network I/O BEFORE acquiring, never inside.
    """
    lock_path = os.path.realpath(path) + '.lock'
    lf = open(lock_path, 'w')
    try:
        fcntl.flock(lf, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(lf, fcntl.LOCK_UN)
        finally:
            lf.close()


def temp_dir_lock(path, namespace: str):
    """Use the shared lock primitive without placing `.lock` in published data."""
    if not namespace.isalnum():
        raise ValueError('lock namespace must be alphanumeric')
    lock_dir = Path(tempfile.gettempdir()) / f'clawock-{namespace}-locks'
    lock_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(os.path.abspath(str(path)).encode()).hexdigest()[:16]
    return file_lock(str(lock_dir / digest))


def mutate_json(path: str, mutate_fn, default=None):
    """Lock + read-fresh + mutate + atomic-write, as one serialized critical
    section. `mutate_fn(data)` receives the freshly-read dict (so it never works
    off a stale copy) and returns the dict to write (or mutates in place).
    Correct pattern for fetchers: do the network fetch first, then
    `mutate_json(PORTFOLIO, lambda d: merge(d, fetched))` — the merge re-reads
    the current file under lock and applies fetched fields without clobbering a
    concurrent writer's changes."""
    path = os.path.realpath(path)
    with file_lock(path):
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except FileNotFoundError:
            data = default
        new = mutate_fn(data)
        if new is None:
            new = data
        safe_write_json(path, new)
        return new


def json_safe(data, _path: str = '$', _found=None):
    """Return `data` with every non-finite float replaced by `None`.

    Returns `(sanitized, paths)` where `paths` names each replaced value, e.g.
    `['$.us.beta', '$.holdings[3].sharpe']`. Producers that can reason about a
    degenerate result should call this themselves and attach a reason to the
    field; `safe_write_json` calls it as the last line of defence.

    numpy scalars are coerced through `.item()` — `np.float32('nan')` is not a
    Python float and would otherwise slip past both the finiteness check and
    `json.dump`.
    """
    found = [] if _found is None else _found

    if isinstance(data, dict):
        out = {k: json_safe(v, f'{_path}.{k}', found)[0] for k, v in data.items()}
    elif isinstance(data, (list, tuple)):
        out = [json_safe(v, f'{_path}[{i}]', found)[0] for i, v in enumerate(data)]
    else:
        out = data
        # numpy scalars (np.float32/np.int64/...) expose .item(); str/bytes and
        # the JSON primitives do not, so this only catches the foreign types.
        if not isinstance(data, (str, bytes, bool, int, float, type(None))) \
                and hasattr(data, 'item') and callable(data.item):
            try:
                out = data.item()
            except (TypeError, ValueError):
                out = data
        if isinstance(out, float) and not math.isfinite(out):
            found.append(_path)
            out = None

    return out, found


def jsonl_line(record, *, label: str, strict: bool = False) -> str:
    """One JSONL line, sanitized the way `safe_write_json` sanitizes a document.

    Append-only logs (including decisions, proposals and bar conflicts) must
    use this writer instead of bare `json.dumps`.
    Python emits bare `NaN`/`Infinity` tokens for non-finite floats, which the
    rest of the world's parsers reject: `JSON.parse` in the browser, Go's
    `encoding/json`, and strict `json.loads(..., parse_constant=...)` all refuse
    the file, so one degenerate evaluation takes the whole ledger with it
    (#1733).

    Same trade as `safe_write_json`: a hole is written as `null` and reported,
    because refusing to write would turn one bad field into a lost record.
    `strict=True` raises instead. `allow_nan=False` stays on afterwards so a
    hole in the sanitizer fails loudly rather than reaching the file.
    """
    record, non_finite = json_safe(record)
    if non_finite:
        detail = ', '.join(non_finite[:5])
        if len(non_finite) > 5:
            detail += f' … (+{len(non_finite) - 5} more)'
        msg = (f'{label}: {len(non_finite)} non-finite float(s) written as '
               f'null: {detail}')
        if strict:
            raise ValueError(msg)
        print(f'⚠ {msg}', file=sys.stderr)
    return json.dumps(record, ensure_ascii=False, sort_keys=True,
                      allow_nan=False) + '\n'


def safe_write_json(path: str, data, indent: int | None = 2, strict: bool = False) -> None:
    """Atomically write `data` as JSON to `path`. Use indent=None for one line.

    Guarantees: if the process crashes or disk fills, `path` either keeps its
    old content or gets the full new content. Never a half-written file, and
    never a file a strict parser rejects.

    Non-finite floats are replaced by `null` and reported on stderr. They are
    NOT a reason to drop the write: refusing to publish would turn a single bad
    field into a missing dashboard, which is the failure this is meant to
    prevent. Pass `strict=True` (tests, and producers that would rather abort
    than publish a hole) to raise instead.
    """
    data, non_finite = json_safe(data)
    if non_finite:
        detail = ', '.join(non_finite[:5])
        if len(non_finite) > 5:
            detail += f' … (+{len(non_finite) - 5} more)'
        msg = (f'{os.path.basename(path)}: {len(non_finite)} non-finite float(s) '
               f'written as null: {detail}')
        if strict:
            raise ValueError(msg)
        print(f'⚠ {msg}', file=sys.stderr)

    if indent is None:
        # Bounded single-line drafts can use the one-shot encoder instead
        # of streaming each token through the text file object.
        safe_write_text(path, json.dumps(data, ensure_ascii=False, allow_nan=False) + '\n')
        return

    path = os.path.realpath(path)
    dirname = os.path.dirname(path) or '.'
    os.makedirs(dirname, exist_ok=True)

    # Create temp file in same dir so os.replace stays atomic (same filesystem)
    fd, tmp = tempfile.mkstemp(dir=dirname, prefix='.tmp-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            # allow_nan=False is deliberately kept even though json_safe has
            # already run: it turns a hole in the sanitizer into a loud failure
            # here instead of an invalid file on disk.
            json.dump(data, f, ensure_ascii=False, indent=indent, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        # Clean up the orphan tmp on any failure
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def safe_write_text(path: str, text: str) -> None:
    """Atomic UTF-8 text-file write — same guarantees as safe_write_json."""
    safe_write_bytes(path, text.encode('utf-8'))


def safe_write_bytes(path: str | os.PathLike, data: bytes) -> None:
    """Atomically replace a file with the exact input bytes."""
    path = os.path.realpath(path)
    dirname = os.path.dirname(path) or '.'
    os.makedirs(dirname, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dirname, prefix='.tmp-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


# Process-local JSON read cache, keyed by file mtime (#557), bounded LRU.
# Same mtime + an atomic writer (every `safe_write_json`/`safe_write_text`
# caller) ⇒ same bytes, so a cached hit is current for those producers: the
# atomic replace bumps mtime and the next read re-parses. The guarantee does
# NOT extend to in-place writers that restore mtime or coarse-mtime
# filesystems (FAT / NFS / SMB) — see load_json_cached's docstring.
_JSON_READ_CACHE: dict[str, tuple[float, Any]] = {}
_MAX_JSON_CACHE_ENTRIES = 256


def load_json_cached(path: str | os.PathLike) -> Any:
    """Read + parse JSON once per mtime within this process.

    Portfolio.json alone is read by dozens of modules; a single preflight
    re-parses it several times. Callers that re-read the same file in one
    process should route through here. Raises FileNotFoundError /
    JSONDecodeError exactly like a plain read — only the parse count changes.

    Contract boundaries (do not extend them silently):
    - INDEPENDENT COPY return (#642): every caller receives a deep copy of the
      cached parse, never the shared instance — an in-place mutation (a
      `.setdefault()` / `.update()` / `list.append()`) can no longer poison
      another caller's read. The parse-count win is preserved: copying is far
      cheaper than re-parsing, and portfolio.json is read only a handful of
      times per process.
    - Freshness is guaranteed for atomic writers only. A producer that writes
      in place without bumping mtime (or restores it), or a filesystem with
      coarse mtime granularity, can hand back stale bytes — the price of the
      parse-count win.
    - Bounded: the oldest entry is evicted past _MAX_JSON_CACHE_ENTRIES;
      eviction costs one re-parse, nothing else.
    """
    path = os.path.abspath(os.fspath(path))
    mtime = os.path.getmtime(path)
    cached = _JSON_READ_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        return copy.deepcopy(cached[1])
    with open(path, encoding='utf-8') as f:
        value = json.load(f)
    _JSON_READ_CACHE[path] = (mtime, value)
    if len(_JSON_READ_CACHE) > _MAX_JSON_CACHE_ENTRIES:
        # dict preserves insertion order: the first key is the oldest entry.
        _JSON_READ_CACHE.pop(next(iter(_JSON_READ_CACHE)))
    return copy.deepcopy(value)


def clear_json_cache() -> None:
    """Drop every cached entry (tests; a long-lived process after a mass move)."""
    _JSON_READ_CACHE.clear()


if __name__ == '__main__':
    # Self-test
    import tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        target = os.path.join(td, 'a.json')
        safe_write_json(target, {'x': 1, 'arr': [1, 2, 3]})
        assert json.load(open(target)) == {'x': 1, 'arr': [1, 2, 3]}
        print('safe_write_json: OK')

        # Concurrency self-test: N processes each increment a distinct key under
        # the lock. Without locking, load-modify-write loses updates and some
        # keys go missing; with mutate_json all N must survive.
        import multiprocessing
        ctr = os.path.join(td, 'ctr.json')
        safe_write_json(ctr, {})

        def _bump(i):
            import time
            import random
            time.sleep(random.random() * 0.02)
            mutate_json(ctr, lambda d: {**(d or {}), f'k{i}': i})

        procs = [multiprocessing.Process(target=_bump, args=(i,)) for i in range(20)]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
        final = json.load(open(ctr))
        assert len(final) == 20, f'lost updates: only {len(final)}/20 keys survived'
        print('mutate_json concurrency (20 writers, no lost updates): OK')


def to_number(value):
    """`float(value)`, or `None` when it is not a number.

    Three modules across two packages carried this byte for byte
    (`decision.add_alpha`, `decision.early_trend`,
    `evaluation.add_alpha_walkforward`). It lives beside the other
    dependency-free coercions rather than in either package, because a helper
    owned by one of them would be an import edge between the two for the sake of
    five lines.
    """
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def carried_value(holding):
    """An active book row's market value as the book carries it.

    Its `current_value`, or its cost (`shares × cost_basis`) until a first
    quote prices it: the rule the quote writers and the guardrail total by.
    Counting such a row's cost while valuing it at 0 put a whole position's
    cost into the leg's P&L as a loss (#2967). It lives here, beside
    `to_number`, so every package that values a row (publish, portfolio,
    market_data, decision, instruments) reads one rule without an import edge
    into `portfolio`.
    """
    value = to_finite_number(holding.get("current_value"))
    if value is not None:
        return value
    return holding_cost_value(holding) or 0


def holding_cost_value(holding):
    """Return the finite carried cost, or None if it cannot be computed."""
    shares = to_finite_number(holding.get("shares"))
    cost = to_finite_number(holding.get("cost_basis"))
    if shares is None or cost is None:
        return None
    return to_finite_number(shares * cost)


def to_finite_number(value):
    """`to_number`, with `nan` and `inf` read as not-a-number too.

    A bool still counts (`True` is 1.0), as in `to_number`. `decision.shadow`
    and `market_data.factors` each carried this (#2625).
    """
    number = to_number(value)
    return number if number is not None and math.isfinite(number) else None


def to_strict_finite_number(value):
    """`to_finite_number` that also refuses a bool.

    The reading for values a gate judges: `True` in a price field is a defect
    to name, not a 1.0 to do arithmetic with. `evaluation.signal_panel` carried
    this; `market_data.integrity` keeps its own because it is stdlib only (#2625).
    """
    return None if isinstance(value, bool) else to_finite_number(value)


def parse_iso_utc(value, field, errors):
    """An ISO-8601 timestamp that carries a timezone, or `None` plus an error.

    `decision.earnings`, `decision.entry` and `decision.theses` validated
    their timestamps with byte-identical copies of this. The artifacts are
    consumed by the same review surfaces, so copies disagreeing about what
    counts as a valid timestamp would be a silent divergence between files that
    are meant to be read together.
    """
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        errors.append(f"{field} must be an ISO-8601 timestamp with timezone")
        return None


CLOCK_SKEW_HOURS = 2


def payload_age_hours(payload, now=None):
    """Hours since the payload's own `generated_at`; None when it has no readable one."""
    stamp = (payload or {}).get('generated_at')
    if not stamp:
        return None
    try:
        at = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - at).total_seconds() / 3600
