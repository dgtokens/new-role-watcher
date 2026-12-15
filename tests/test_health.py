from jobwatch import health
from conftest import role


def run_check(rows=(), state=None, **kw):
    args = dict(boards=100, error_boards=[], empty_boards=[], closed=0, roles=list(rows), company_statuses=[])
    args.update(kw)
    return health.check(state or health.load_state({}), **args)


def keys(issues):
    return [k for _, k, _ in issues]


def test_healthy_data_has_no_issues():
    issues, _ = run_check([role("gh:1"), role("gh:2", status="Closed"), role("gh:3", alerted="Skipped")])
    assert issues == []


def test_board_warns_on_third_bad_run_in_a_row_and_resets():
    s = health.load_state({})
    for _ in range(2):
        issues, s = run_check(empty_boards=["Union"], state=s)
        assert issues == []
    issues, s = run_check(empty_boards=["Union"], state=s)
    assert keys(issues) == ["board:Union"]
    issues, s = run_check(state=s)
    assert issues == [] and s["board_streaks"] == {}


def test_error_rate_warns_above_five_percent():
    assert "error-rate" in keys(run_check(error_boards=[f"b{i}" for i in range(6)])[0])
    assert "error-rate" not in keys(run_check(error_boards=["b1"])[0])


def test_closure_spike():
    rows = [role(f"gh:{i}") for i in range(50)]
    assert "closure-spike" in keys(run_check(rows, closed=12)[0])
    assert "closure-spike" not in keys(run_check(rows, closed=3)[0])


def test_integrity_checks():
    rows = [role("gh:1"), role("gh:1|gh:2"), role("gh:3", status="Applied"), role("gh:4", url=""),
            role("gh:5", alerted="maybe")]
    assert set(keys(run_check(rows)[0])) == {"dupe-ids", "bad-status", "no-url", "bad-alerted"}


def test_company_errors():
    assert keys(run_check(company_statuses=["Error (ValueError) - clear this cell to retry", "Watching"])[0]) == ["add-errors"]


def test_report_shows_fails_always_and_warns_once():
    issues = [("FAIL", "notify-failed", "x"), ("WARN", "board:A", "y")]
    first = health.to_report(issues, [])
    assert [i["report"] for i in first] == [True, True]
    again = health.to_report(issues, ["notify-failed", "board:A"])
    assert [i["report"] for i in again] == [True, False]


def test_old_state_is_tolerated():
    s = health.load_state({"pending_streak": 3, "board_streaks": {"A": "2"}, "last_issues": ["x"]})
    assert s == {"board_streaks": {"A": 2}, "last_issues": ["x"]}
    assert health.load_state(None) == {"board_streaks": {}, "last_issues": []}
