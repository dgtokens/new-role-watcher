"""End-to-end runs against a temp folder. No network."""
import pytest

from conftest import Recorder, TODAY, job, make_config, role


def test_new_role_is_added_and_alerted(env):
    res = env.run({"acme": [job("gh:1")]})
    rows = env.read_roles()
    assert len(rows) == 1
    r = rows[0]
    assert (r["Job ID"], r["Status"], r["Track"], r["Location group"], r["First seen"]) == \
           ("gh:1", "Open", "Partnerships", "Boston area", str(TODAY))
    assert r["Alerted"] == "Y"
    assert res["alerted"] == 1
    title, body = env.channels[0].sent[0]
    assert title.startswith("1 new role: Acme")
    assert "[Partner Manager](https://example.com/gh:1)" in body


def test_known_role_is_not_re_added_or_closed(env):
    env.roles([role("gh:1")])
    env.run({"acme": [job("gh:1")]})
    rows = env.read_roles()
    assert len(rows) == 1 and rows[0]["Status"] == "Open"
    assert env.channels[0].sent == []


def test_vanished_role_is_closed(env):
    env.roles([role("gh:1")])
    env.run({"acme": [job("gh:99", "Backend Engineer")]})
    assert env.read_roles()[0]["Status"] == "Closed"


def test_empty_board_closes_nothing(env):
    """A board answering with zero jobs is usually a broken board ID, not mass hiring freeze."""
    env.roles([role(f"gh:{i}", f"Partner Manager {i}") for i in range(1, 6)])
    env.run({"acme": []})
    assert {r["Status"] for r in env.read_roles()} == {"Open"}


def test_search_boards_never_close_roles(env):
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "workday", "Board ID": "acme"}])
    env.roles([role("gh:1")])
    env.run({"acme": [job("gh:99", "Backend Engineer")]}, partial={"workday"})
    assert env.read_roles()[0]["Status"] == "Open"


def test_mass_closure_is_capped(env):
    env.roles([role(f"gh:{i}", f"Partner Manager {i}") for i in range(1, 21)])
    res = env.run({"acme": [job("gh:99", "Backend Engineer")]})
    assert sum(r["Status"] == "Closed" for r in env.read_roles()) == 5
    assert res["capped"]


def test_same_title_across_cities_collapses_to_one_row(env):
    cfg = make_config(locations={"home": {"match": ["Boston"]}, "include": ["home", "remote_us", "other_us"]})
    env.run({"acme": [job("gh:1", loc="Boston, MA"), job("gh:2", loc="Chicago, IL"), job("gh:3", loc="Austin, TX")]},
            cfg=cfg)
    rows = env.read_roles()
    assert len(rows) == 1
    assert rows[0]["Job ID"] == "gh:1|gh:2|gh:3"
    assert "Boston, MA" in rows[0]["Location"] and "Austin, TX" in rows[0]["Location"]


def test_collapsed_row_closes_only_when_every_id_is_gone(env):
    env.roles([role("gh:1|gh:2|gh:3")])
    env.run({"acme": [job("gh:3")]})
    assert env.read_roles()[0]["Status"] == "Open"
    env.run({"acme": [job("gh:99", "Backend Engineer")]})
    assert env.read_roles()[0]["Status"] == "Closed"


def test_repeat_posting_merges_into_the_existing_row(env):
    env.roles([role("gh:1|gh:2")])
    env.run({"acme": [job("gh:1"), job("gh:2"), job("gh:7", loc="Remote - United States")]})
    rows = env.read_roles()
    assert len(rows) == 1 and rows[0]["Job ID"] == "gh:1|gh:2|gh:7"
    assert env.channels[0].sent == []


def test_similar_but_distinct_titles_stay_separate(env):
    env.run({"acme": [job("gh:1", "Senior Partner Manager - Northeast"),
                      job("gh:2", "Senior Partner Manager - Technology Partnerships")]})
    assert len(env.read_roles()) == 2


def test_unwatched_company_is_not_polled_or_closed(env):
    env.companies([{"Company": "Acme", "Watch": "FALSE", "ATS": "greenhouse", "Board ID": "acme"}])
    env.roles([role("gh:1")])
    res = env.run({"acme": []})
    assert res["boards"] == 0
    assert env.read_roles()[0]["Status"] == "Open"


def test_blank_watch_with_a_board_is_watched(env):
    env.companies([{"Company": "Acme", "Watch": "", "ATS": "greenhouse", "Board ID": "acme"}])
    assert env.run({"acme": [job("gh:1")]})["boards"] == 1


def test_dry_run_writes_and_sends_nothing(env):
    before = (env.root / "companies.csv").read_text()
    env.run({"acme": [job("gh:1")]}, dry_run=True)
    assert not (env.root / "data/roles.csv").exists()
    assert (env.root / "companies.csv").read_text() == before
    assert env.channels[0].sent == []


def test_quiet_run_changes_no_files(env):
    """No timestamps in saved files, so the Action only commits when something changed."""
    env.roles([role("gh:1")])
    env.run({"acme": [job("gh:1")]})
    snap = {p: (env.root / p).read_text() for p in ("companies.csv", "data/roles.csv", "data/status.json", "OPEN_ROLES.md")}
    env.run({"acme": [job("gh:1")]})
    assert snap == {p: (env.root / p).read_text() for p in snap}


def test_first_look_at_a_company_is_quiet(env):
    env.state(polled=())
    res = env.run({"acme": [job("gh:1"), job("gh:2", "Channel Manager")]})
    assert res["started"] == ["Acme"]
    rows = env.read_roles()
    assert {r["Alerted"] for r in rows} == {"Skipped"}
    title, body = env.channels[0].sent[0]
    assert "Now watching Acme" in body and "2 matching open roles" in body
    # Second run: a genuinely new role alerts.
    env.run({"acme": [job("gh:1"), job("gh:2", "Channel Manager"), job("gh:3", "Alliance Manager")]})
    assert [r["Title"] for r in env.read_roles() if r["Alerted"] == "Y"] == ["Alliance Manager"]


def test_old_postings_are_added_quietly(env):
    env.run({"acme": [job("gh:1", posted="2026-09-01")]})
    assert env.read_roles()[0]["Alerted"] == "Skipped"
    assert env.channels[0].sent == []


def test_failed_notification_keeps_roles_pending_and_fails_the_run(env):
    with pytest.raises(SystemExit):
        env.run({"acme": [job("gh:1")]}, channels=[Recorder(fail=True)])
    rows = env.read_roles()
    assert rows[0]["Alerted"] == "", "unsent roles stay pending for the next run"
    ok = Recorder()
    env.run({"acme": [job("gh:1")]}, channels=[ok])
    assert ok.sent and env.read_roles()[0]["Alerted"] == "Y"


def test_one_working_channel_is_enough(env):
    good = Recorder()
    res = env.run({"acme": [job("gh:1")]}, channels=[Recorder(fail=True), good])
    assert env.read_roles()[0]["Alerted"] == "Y"
    assert good.sent and [k for _, k, _ in res["issues"]] == ["notify-partial"]


def test_sales_track_sees_other_us_but_partnerships_does_not(env):
    env.run({"acme": [job("gh:1", "Account Executive, Mid-Market", loc="Austin, TX"),
                      job("gh:2", "Partner Manager", loc="Austin, TX")]})
    assert [r["Title"] for r in env.read_roles()] == ["Account Executive, Mid-Market"]


def test_excluded_sales_titles_are_skipped(env):
    env.run({"acme": [job(f"gh:{i}", t) for i, t in enumerate(
        ["Account Executive, SMB", "Federal Account Executive", "Director, Mid-Market Sales",
         "Solutions Engineer, Enterprise", "Sales Development Representative"])]})
    assert env.read_roles() == []


def test_posted_after_and_max_age_filters(env):
    cfg = make_config(tracks=[{"preset": "sales", "posted_after": "2026-12-01"},
                              {"name": "Product", "include": ["product manager"], "max_age_days": 7}])
    env.run({"acme": [job("gh:1", "Account Executive, Mid-Market", posted="2026-12-02"),
                      job("gh:2", "Account Executive, Enterprise", posted="2026-11-30"),
                      job("gh:3", "Account Executive, Commercial", posted=None),
                      job("gh:4", "Senior Product Manager", posted="2026-12-10"),
                      job("gh:5", "Product Manager, Growth", posted="2026-12-01")]}, cfg=cfg)
    assert sorted(r["Title"] for r in env.read_roles()) == [
        "Account Executive, Commercial", "Account Executive, Mid-Market", "Senior Product Manager"]


def test_custom_track(env):
    cfg = make_config(tracks=[{"name": "Product", "include": ["product manager"], "exclude": ["intern"]}])
    env.run({"acme": [job("gh:1", "Senior Product Manager"), job("gh:2", "Product Manager Intern"),
                      job("gh:3", "Partner Manager")]}, cfg=cfg)
    assert [(r["Title"], r["Track"]) for r in env.read_roles()] == [("Senior Product Manager", "Product")]


def test_board_error_does_not_stop_other_boards(env):
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Bad", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "bad"},
                   {"Company": "Good", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "good"}])
    env.state(polled=("Acme", "Bad", "Good"))
    res = env.run({"acme": [job("gh:1")], "bad": RuntimeError("down"), "good": [job("gh:2", "Alliance Manager")]})
    assert res["errors"] == 1 and len(env.read_roles()) == 2


def test_most_boards_failing_fails_the_run(env):
    env.companies([{"Company": c, "Watch": "TRUE", "ATS": "greenhouse", "Board ID": c} for c in "abc"])
    with pytest.raises(SystemExit):
        env.run({"a": RuntimeError("x"), "b": RuntimeError("x"), "c": []})


def test_new_company_is_discovered_and_polled_quietly(env):
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Newco", "Website": "newco.com"}])
    found = lambda name, site, careers: {"ats": "ashby", "id": "newco", "level": "Verified",
                                         "evidence": "linked from company careers page"}
    env.run({"acme": [], "newco": [job("ab:1", "Partner Manager")]}, discover=found)
    newco = [r for r in env.read_companies() if r["Company"] == "Newco"][0]
    assert (newco["ATS"], newco["Board ID"], newco["Watch"], newco["Added"]) == ("ashby", "newco", "TRUE", str(TODAY))
    assert newco["Status"].startswith("Watching (Verified")
    assert [r["Alerted"] for r in env.read_roles() if r["Company"] == "Newco"] == ["Skipped"]


def test_unverified_board_is_recorded_but_not_watched(env):
    env.companies([{"Company": "Newco", "Website": "newco.com"}])
    env.run({}, discover=lambda *a: {"ats": "greenhouse", "id": "newco", "level": "Unverified", "evidence": "slug guess"})
    r = env.read_companies()[0]
    assert r["Watch"] == "" and r["Status"].startswith("Found, not watched (Unverified")
    assert env.run({"newco": [job("gh:1")]})["boards"] == 0, "not polled until you set Watch to TRUE"
    env.companies([dict(r, Watch="TRUE")])
    assert env.run({"newco": [job("gh:1")]})["boards"] == 1


def test_one_bad_company_does_not_stop_the_run(env):
    def boom(*a):
        raise ValueError("not enough values to unpack")
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Bad Co", "Website": "bad.example"}])
    env.run({"acme": [job("gh:1")]}, discover=boom)
    assert len(env.read_roles()) == 1
    assert "not enough values" in env.read_companies()[1]["Status"]


def test_discovery_is_capped_per_run(env):
    env.companies([{"Company": f"Co{i}"} for i in range(15)])
    calls = []
    env.run({}, discover=lambda n, s, c: calls.append(n) or {"level": "Not found", "evidence": "none"})
    assert len(calls) == 10


def test_duplicate_company_rows_are_flagged(env):
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "acme"}])
    env.run({"acme": []})
    assert env.read_companies()[1]["Status"].startswith("Duplicate of Acme")


def test_user_columns_survive(env):
    env.roles([dict(role("gh:1"), **{"Applied": "yes", "Notes": "Talked to Sam"})])
    env.run({"acme": [job("gh:1"), job("gh:2", "Alliance Manager")]})
    rows = {r["Job ID"]: r for r in env.read_roles()}
    assert rows["gh:1"]["Applied"] == "yes" and rows["gh:1"]["Notes"] == "Talked to Sam"
    assert rows["gh:2"]["Applied"] == ""


def test_report_lists_open_roles_with_links(env):
    env.run({"acme": [job("gh:1")]})
    report = (env.root / "OPEN_ROLES.md").read_text()
    assert "## Partnerships (1)" in report
    assert "[Partner Manager](https://example.com/gh:1)" in report


def test_alert_lists_are_capped(env):
    cfg = make_config(notify={"max_listed": 3})
    env.run({"acme": [job(f"gh:{i}", f"Partner Manager {i}") for i in range(10)]}, cfg=cfg)
    _, body = env.channels[0].sent[0]
    assert body.count("- **Acme**") == 3 and "7 more" in body


def test_board_warning_is_reported_once(env):
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Gone", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "gone"}])
    env.state(polled=("Acme", "Gone"), boards_with_jobs=["Gone"], health={"board_streaks": {"Gone": 2}})
    env.run({"acme": [], "gone": []})
    title, body = env.channels[0].sent[0]
    assert title == "Job Watch needs a look" and "Gone returned no jobs 3 runs in a row" in body
    env.run({"acme": [], "gone": []})
    assert len(env.channels[0].sent) == 0, "the same warning is not repeated"


def test_pasted_board_link_is_understood(env):
    env.companies([{"Company": "Acme", "Board ID": "https://jobs.ashbyhq.com/acme/some-job-id"},
                   {"Company": "Beta", "Careers URL": "https://job-boards.greenhouse.io/beta"}])
    called = []
    env.run({}, discover=lambda *a: called.append(a) or {"level": "Not found"})
    a, b = env.read_companies()
    assert (a["ATS"], a["Board ID"], a["Watch"]) == ("ashby", "acme", "TRUE")
    assert (b["ATS"], b["Board ID"]) == ("greenhouse", "beta")
    assert called == [], "no lookup needed"


def test_ats_missing_but_board_id_given_is_looked_up(env):
    env.companies([{"Company": "Acme", "Website": "acme.com", "Board ID": "acme"}])
    called = []
    env.run({}, discover=lambda *a: called.append(a) or {"ats": "greenhouse", "id": "acme", "level": "Verified"})
    assert called and env.read_companies()[0]["ATS"] == "greenhouse"


def test_board_that_never_had_jobs_is_quiet(env):
    """A company with no openings yet is not a broken board, and its first posting alerts."""
    env.companies([{"Company": "Tiny", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "tiny"}])
    env.state(polled=())
    env.run({"tiny": []})
    snap = (env.root / "data/status.json").read_text()
    for _ in range(3):
        env.run({"tiny": []})
    assert (env.root / "data/status.json").read_text() == snap, "no churn, so no commit every run"
    env.run({"tiny": [job("gh:1")]})
    assert env.read_roles()[0]["Alerted"] == "Y", "first real posting is alerted, not swallowed as a first look"


def test_closed_role_that_comes_back_reopens(env):
    env.roles([role("gh:1", status="Closed")])
    res = env.run({"acme": [job("gh:1")]})
    assert env.read_roles()[0]["Status"] == "Open" and res["reopened"] == 1
    assert env.channels[0].sent == [], "already alerted once"


def test_report_only_shows_watched_companies(env):
    env.roles([role("gh:1"), role("gh:2", "Alliance Manager", company="Oldco")])
    env.run({"acme": [job("gh:1")]})
    report = (env.root / "OPEN_ROLES.md").read_text()
    assert "Acme" in report and "Oldco" not in report


def test_nothing_is_sent_if_saving_fails(env):
    def broken(**kw):
        raise OSError("disk full")
    env.mp.setattr(env.store, "save", broken)
    with pytest.raises(OSError):
        env.run({"acme": [job("gh:1")]})
    assert env.channels[0].sent == []


def test_redo_marks_already_sent_roles_and_sends_nothing(env, tmp_path):
    sent_file = tmp_path / "sent.txt"
    from jobwatch import watch
    from conftest import make_config
    env.run({"acme": [job("gh:1"), job("gh:2", "Alliance Manager")]})
    # Pretend the save collided: start again from the old data and redo without sending.
    env.roles([])
    env.state()
    first = Recorder()
    watch.run(make_config(), env.store, today=TODAY, channels=[first], sent_file=str(sent_file),
              discover=lambda *a: {"level": "Not found"})
    assert sorted(sent_file.read_text().split()) == ["gh:1", "gh:2"]
    env.roles([])
    env.state()
    redo = Recorder()
    watch.run(make_config(), env.store, today=TODAY, channels=[redo], send=False,
              already_sent=sent_file.read_text().split(), discover=lambda *a: {"level": "Not found"})
    assert redo.sent == []
    assert {r["Alerted"] for r in env.read_roles()} == {"Y"}


def test_pasting_a_link_fixes_a_not_found_company_without_clearing_status(env):
    env.companies([{"Company": "Acme", "Status": "No board found - check manually (none)",
                    "Board ID": "https://job-boards.greenhouse.io/acme/jobs/123"},
                   {"Company": "Odd", "Status": "No board found", "Board ID": "https://careers.odd.com/jobs"}])
    res = env.run({"acme": [job("gh:1")]})
    a, b = env.read_companies()
    assert (a["ATS"], a["Board ID"], a["Watch"]) == ("greenhouse", "acme", "TRUE") and res["boards"] == 1
    assert b["Status"].startswith("The link in Board ID isn't a job board")
