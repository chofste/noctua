from datetime import datetime, timedelta, timezone

from noctua.usage import Entry, active_window, weekly_usage, entry_cost


def _e(ts, cost=1.0, model="claude-sonnet-4"):
    return Entry(ts=ts, model=model, input=0, output=0, cache_write=0,
                 cache_read=0, cost_usd=cost)


UTC = timezone.utc


def test_no_entries_inactive():
    now = datetime(2026, 6, 21, 3, 0, tzinfo=UTC)
    w = active_window([], now, 5, 35.0)
    assert not w.active and w.cost_usd == 0.0


def test_active_window_reset_timing():
    # erster Eintrag 01:10 → Block-Start 01:00, Reset 06:00
    start = datetime(2026, 6, 21, 1, 10, tzinfo=UTC)
    entries = [_e(start, 5.0), _e(start + timedelta(hours=1), 5.0)]
    now = start + timedelta(hours=1, minutes=5)  # 02:15, letzter Eintrag vor 70 min? nein 5 min
    w = active_window(entries, now, 5, 35.0)
    assert w.active
    assert w.reset_at == datetime(2026, 6, 21, 6, 0, tzinfo=UTC)
    assert abs(w.cost_usd - 10.0) < 1e-9
    assert abs(w.fill - 10.0 / 35.0) < 1e-9
    # reset in ~ 225 min
    assert 224 < w.reset_in_minutes < 226


def test_window_inactive_after_reset():
    start = datetime(2026, 6, 21, 1, 0, tzinfo=UTC)
    entries = [_e(start, 5.0)]
    now = datetime(2026, 6, 21, 7, 0, tzinfo=UTC)  # nach Reset (06:00) + Lücke
    w = active_window(entries, now, 5, 35.0)
    assert not w.active


def test_new_block_after_gap():
    a = datetime(2026, 6, 21, 1, 0, tzinfo=UTC)
    b = a + timedelta(hours=8)  # Lücke > 5h → neuer Block
    entries = [_e(a, 5.0), _e(b, 2.0)]
    now = b + timedelta(minutes=10)
    w = active_window(entries, now, 5, 35.0)
    assert w.active
    assert abs(w.cost_usd - 2.0) < 1e-9  # nur der zweite Block zählt
    assert w.start == b.replace(minute=0)


def test_weekly_rolling():
    now = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    entries = [
        _e(now - timedelta(days=1), 10.0),
        _e(now - timedelta(days=6), 10.0),
        _e(now - timedelta(days=8), 99.0),  # außerhalb 7 Tage
    ]
    wk = weekly_usage(entries, now, 250.0)
    assert abs(wk.cost_usd - 20.0) < 1e-9


def test_pricing_models_differ():
    u = {"input_tokens": 1_000_000, "output_tokens": 0}
    assert entry_cost("claude-opus-4", u) > entry_cost("claude-haiku-4", u)
