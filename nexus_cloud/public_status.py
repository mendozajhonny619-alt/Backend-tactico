"""Small allowlisted public projection. Never returns a raw dashboard."""
from datetime import datetime, timezone

BRAINS = ('GOLES', 'FT', 'CORNERS')


def when(value):
    if not isinstance(value, str) or len(value) > 50:
        return None
    try:
        t = datetime.fromisoformat(value)
    except ValueError:
        return None
    return t.astimezone(timezone.utc) if t.tzinfo else None


def recent(t, now, threshold):
    return t is not None and 0 <= (now - t).total_seconds() <= threshold


def name(value):
    return ' '.join(value.split())[:100] if isinstance(value, str) else ''


def read_status(engine, allow_matches: bool, *, now=None):
    now = now or datetime.now(timezone.utc)
    tick = when(engine.last_scan)
    threshold = max(120, engine.settings.tick_sec * 3)
    live = engine.settings.live_ready
    source_at = when(engine.discovery_observed_at) if live else None
    running = bool(engine.active and recent(tick, now, threshold))
    fresh = bool(running and recent(source_at, now, threshold)) if live else False
    result = {
        'status': ('DEMO' if engine.settings.mode == 'demo' and running else
                   'WAITING' if not running or not live or source_at is None else
                   'LIVE' if fresh else 'STALE'),
        'last_cycle_at': tick.isoformat() if tick else None,
        'last_source_at': source_at.isoformat() if source_at else None,
        'evaluated_fixtures': None, 'candidates': None, 'matches': [],
        'official_signals': False, 'matches_enabled': bool(allow_matches)
    }
    if not fresh:
        return result
    candidates = {key: 0 for key in BRAINS}
    eligible = 0
    for item in engine.analyses.values():
        f = item.get('fixture') or {}
        period = f.get('period')
        if (not (item.get('coverage') or {}).get('eligible') or f.get('demo')
                or period not in ('1H', '2H', 'HT') or not recent(when(f.get('seen_at')), now, threshold)):
            continue
        eligible += 1
        for key in BRAINS:
            candidates[key] += int(((item.get('brains') or {}).get(key) or {}).get('state') == 'CANDIDATE')
        if not allow_matches or len(result['matches']) >= 24:
            continue
        h, v, league = name(f.get('home')), name(f.get('away')), name(f.get('league'))
        score = f.get('score') or {}
        home, away = score.get('home'), score.get('away')
        minute = f.get('minute')
        if (not h or not v or not all(type(x) is int and 0 <= x <= 40 for x in (home, away))):
            continue
        result['matches'].append({'home': h,'away': v,'league': league,'home_score':home,'away_score':away,
                                  'period':period, 'minute':minute if type(minute) is int and 0<=minute<=130 else None})
    result['evaluated_fixtures'], result['candidates'] = eligible, candidates
    return result
