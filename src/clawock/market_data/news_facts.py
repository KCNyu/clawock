"""Explicit metadata for new feed rows. No headline or body is an input."""
from urllib.parse import urlsplit

VERSION = 1
FIELD = 'news_facts_version'
DIRECTIONS = frozenset(('positive', 'negative', 'neutral', 'conflicting', 'unknown'))
EVENTS = frozenset((
    'regulatory', 'financing', 'contract', 'product', 'analyst_rating', 'ownership',
    'index_inclusion', 'price_move', 'sector_flow', 'other', 'earnings_schedule',
    'macro_schedule', 'filing_10k', 'filing_10q', 'filing_8k',
))
_FEEDS = {
    'sec_filing': 'sec_filing',
    'issuer': 'issuer_announcement',
    'issuer_announcement': 'issuer_announcement',
    'official_macro_schedule': 'official_macro_schedule',
    'finnhub': 'finnhub_syndication',
    'eastmoney-search': 'eastmoney_company',
    'eastmoney-724': 'market_fast_news',
    'gnews-rss': 'google_news_rss',
    'ark-funds': 'ark_daily_trade',
}


def source_type(origin, source, url):
    """Use the adapter, exact publisher or a DNS label boundary. Never URL paths."""
    try:
        parsed = urlsplit(url or '')
        host = (parsed.hostname or '').lower().rstrip('.') if parsed.scheme in ('https', 'http') else ''
    except ValueError:
        host = ''

    def within(domain):
        return host == domain or host.endswith('.' + domain)

    if origin in ('sec_filing', 'official_macro_schedule', 'issuer', 'issuer_announcement', 'ark-funds'):
        return _FEEDS[origin]
    if within('sec.gov'):
        return 'sec_filing'
    if within('hkexnews.hk'):
        return 'exchange_announcement'
    if (within('reuters.com') or within('bloomberg.com')
            or str(source).strip().casefold() in ('reuters', 'bloomberg')):
        return 'reuters_bloomberg_wire'
    return _FEEDS.get(origin, 'llm_digest_legacy')


def facts(origin, source='', url='', *, event_type='other', impact_direction='unknown'):
    if (not isinstance(event_type, str) or event_type not in EVENTS
            or not isinstance(impact_direction, str) or impact_direction not in DIRECTIONS):
        raise ValueError('invalid news event or impact')
    return dict(source_type=source_type(origin, source, url),
                event_type=event_type, impact_direction=impact_direction)


def attach(row, origin, *, event_type=None):
    """Trust only explicit upstream enum fields. Missing evidence stays unknown."""
    direction = row.get('impact_direction')
    event = event_type or row.get('event_type')
    return {**row, 'news_facts': facts(
        origin, row.get('source'), row.get('url'),
        event_type=event if isinstance(event, str) and event in EVENTS else 'other',
        impact_direction=direction if isinstance(direction, str) and direction in DIRECTIONS else 'unknown',
    )}


DIGEST = ('finnhub', 'gnews-rss')
INFLUENCER = ('truthsocial', 'gnews-rss', 'substack', 'ark-funds')


def validate_version(payload):
    if FIELD in payload and (type(payload[FIELD]) is not int or payload[FIELD] != VERSION):
        raise ValueError('invalid news facts version')


def read(payload, row, origin, *, event_type=None):
    """Only unversioned archives may use the original classifiers."""
    if FIELD not in payload and 'news_facts' not in row:
        return None
    validate_version(payload)
    if FIELD not in payload:
        raise ValueError('missing news facts version')
    if isinstance(origin, tuple):
        if row.get('origin') not in origin:
            raise ValueError('invalid feed origin')
        origin = row['origin']
    data = row.get('news_facts')
    if not isinstance(data, dict) or set(data) != {'source_type', 'event_type', 'impact_direction'}:
        raise ValueError('missing or invalid news facts')
    expected = facts(origin, row.get('source'), row.get('url'),
                     event_type=event_type or data['event_type'], impact_direction=data['impact_direction'])
    if data != expected:
        raise ValueError('news facts do not match feed')
    return expected


def company_news(rows):
    """Finnhub company-news is often unlabelled. Do not impute a zero score."""
    result = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        score = item.get('sentiment_score')
        result.append({**item, FIELD: VERSION,
                       'sentiment_score': score if type(score) is int and -100 <= score <= 100 else None})
    return result


def sentiment(rows, threshold):
    """None selects read-only compatibility for a wholly unversioned archive."""
    if not any(FIELD in item or 'sentiment_score' in item for item in rows):
        return None
    scores = []
    for row in rows:
        if type(row.get(FIELD)) is not int or row[FIELD] != VERSION or 'sentiment_score' not in row:
            raise ValueError('invalid company news facts')
        score = row['sentiment_score']
        if score is not None:
            if type(score) is not int or abs(score) > 100:
                raise ValueError('invalid company news sentiment_score')
            scores.append(score)
    if not scores:
        return 0, 'unknown'
    score = sum(scores)
    return score, 'positive' if score >= threshold else 'negative' if score <= -threshold else 'neutral'
