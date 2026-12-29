from telemetry_gateway.services.alarms import evaluate, outside_deadband


def test_raises_high():
    d = evaluate(90, low=None, high=80, hysteresis=2, active_kinds=set())
    assert d.raise_kind == "high" and d.limit == 80


def test_no_duplicate_raise_while_active():
    d = evaluate(95, low=None, high=80, hysteresis=2, active_kinds={"high"})
    assert d.raise_kind is None and d.clear_kinds == ()


def test_hysteresis_holds_alarm_near_limit():
    d = evaluate(79, low=None, high=80, hysteresis=2, active_kinds={"high"})
    assert d.clear_kinds == ()


def test_clears_after_hysteresis():
    d = evaluate(77.5, low=None, high=80, hysteresis=2, active_kinds={"high"})
    assert d.clear_kinds == ("high",)


def test_low_alarm():
    assert evaluate(1, low=5, high=None, hysteresis=0, active_kinds=set()).raise_kind == "low"


def test_no_limits_configured():
    d = evaluate(1000, low=None, high=None, hysteresis=0, active_kinds=set())
    assert d.raise_kind is None


def test_deadband():
    assert outside_deadband(None, 1.0, 0.5)
    assert not outside_deadband(10.0, 10.3, 0.5)
    assert outside_deadband(10.0, 10.5, 0.5)
    assert outside_deadband(10.0, 10.01, 0.0)


def test_alarm_ends_when_its_limit_is_removed():
    assert evaluate(95, None, None, 2, {"high", "low"}).clear_kinds == ("high", "low")
