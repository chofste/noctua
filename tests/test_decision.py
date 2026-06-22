from datetime import datetime, timezone

from noctua.config import (Config, RunWindow, WindowCfg, WeeklyCfg, Limits,
                           Defaults, ClaudeCfg, NotionCfg, ProjectsCfg, Paths,
                           MetricsCfg, NotifyCfg)
from noctua.decision import evaluate, in_run_window
from noctua.usage import WindowState, WeeklyState

UTC = timezone.utc


def make_cfg(**overrides):
    cfg = Config(
        run_window=RunWindow(start="23:00", end="07:00"),
        window=WindowCfg(budget_usd=35.0, lead_minutes=90, max_fill_before_run=0.85,
                         require_active=True),
        weekly=WeeklyCfg(budget_usd=250.0, reserve_fraction=0.80),
        limits=Limits(max_usd_per_window=6.0),
        defaults=Defaults(),
        claude=ClaudeCfg(),
        notion=NotionCfg(projects_db="a", runs_db="b", control_db="c"),
        projects=ProjectsCfg(),
        paths=Paths(),
        metrics=MetricsCfg(),
        notify=NotifyCfg(),
    )
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return cfg


def win(active=True, fill=0.3, reset_in=60, cost=10.0):
    return WindowState(active=active, start=None, reset_at=None,
                       reset_in_minutes=reset_in, cost_usd=cost, fill=fill)


def week(fill=0.3, cost=75.0):
    return WeeklyState(cost_usd=cost, fill=fill)


NIGHT = datetime(2026, 6, 21, 3, 0, tzinfo=UTC)   # Samstag 03:00
DAY = datetime(2026, 6, 21, 14, 0, tzinfo=UTC)


def test_in_run_window_overnight():
    cfg = make_cfg()
    assert in_run_window(cfg, NIGHT)
    assert not in_run_window(cfg, DAY)


def test_master_pause_blocks():
    d = evaluate(make_cfg(), NIGHT, win(), week(), master_pause=True)
    assert not d.go and "Master-Pause" in d.reason


def test_outside_window_blocks():
    d = evaluate(make_cfg(), DAY, win(), week(), master_pause=False)
    assert not d.go and "Zeitfenster" in d.reason


def test_weekly_reserve_blocks():
    d = evaluate(make_cfg(), NIGHT, win(), week(cost=200.0), master_pause=False)
    assert not d.go and "Wochenreserve" in d.reason


def test_no_active_window_blocks_when_required():
    d = evaluate(make_cfg(), NIGHT, win(active=False), week(), master_pause=False)
    assert not d.go and "aktives" in d.reason


def test_reset_too_far_blocks():
    d = evaluate(make_cfg(), NIGHT, win(reset_in=200), week(), master_pause=False)
    assert not d.go and "Reset" in d.reason


def test_window_too_full_blocks():
    d = evaluate(make_cfg(), NIGHT, win(fill=0.9), week(), master_pause=False)
    assert not d.go and "voll" in d.reason


def test_go_when_all_gates_pass():
    d = evaluate(make_cfg(), NIGHT, win(fill=0.5, reset_in=60, cost=17.5),
                 week(cost=75.0), master_pause=False)
    assert d.go
    # Fenster-Spielraum: min(35*0.85 - 17.5, 6.0) = min(12.25, 6.0) = 6.0
    assert abs(d.window_room_usd - 6.0) < 1e-9
    # Wochen-Spielraum: 250*0.8 - 75 = 125
    assert abs(d.weekly_room_usd - 125.0) < 1e-9
