from datetime import datetime, timezone

from noctua.models import Project
from noctua.selector import order, is_eligible

UTC = timezone.utc


def proj(name, auto=True, paused=False, prio="Mittel", status="Aktiv", last=None):
    return Project(page_id=name, name=name, url="", auto_run=auto, paused=paused,
                   priority=prio, autonomy="plan", status=status, repo_path="",
                   branch="", next_task="", max_usd=None, max_turns=None, model="",
                   last_run=last, runs_total=0, notion_doc=False)


def test_eligibility():
    assert is_eligible(proj("a"))
    assert not is_eligible(proj("b", auto=False))
    assert not is_eligible(proj("c", paused=True))
    assert not is_eligible(proj("d", status="Fertig"))


def test_priority_then_least_recent():
    p_high = proj("high", prio="Hoch", last=datetime(2026, 6, 20, tzinfo=UTC))
    p_mid_new = proj("mid_new", prio="Mittel", last=datetime(2026, 6, 20, tzinfo=UTC))
    p_mid_old = proj("mid_old", prio="Mittel", last=datetime(2026, 6, 1, tzinfo=UTC))
    p_mid_never = proj("mid_never", prio="Mittel", last=None)
    ordered = order([p_mid_new, p_high, p_mid_old, p_mid_never])
    assert [p.name for p in ordered] == ["high", "mid_never", "mid_old", "mid_new"]


def test_filters_ineligible():
    assert order([proj("x", auto=False), proj("y", paused=True)]) == []
