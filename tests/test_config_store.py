import os

import pytest

from jobwatch import config as config_mod
from jobwatch.store import COMPANY_COLUMNS, FileStore, Table, watch_value

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_shipped_config_loads():
    """Only that it loads: people edit it in their copies, and that must not break the tests."""
    cfg = config_mod.load(os.path.join(ROOT, "config.yml"))
    assert cfg.tracks


def test_shipped_companies_load():
    FileStore(root=ROOT).load_companies()


def test_zero_is_a_real_setting():
    cfg = config_mod.Config({"alerts": {"max_age_days": 0}, "closing": {"max_per_company": 0}})
    assert cfg.alert_max_age_days == 0 and cfg.close_max_per_company == 0
    assert config_mod.Config({"alerts": {"max_age_days": None}}).alert_max_age_days == 14


def test_defaults_work_with_empty_config():
    cfg = config_mod.Config({})
    assert [t.name for t in cfg.tracks] == ["Partnerships"] and cfg.home is None


@pytest.mark.parametrize("raw,msg", [
    ({"tracks": [{"preset": "engineering"}]}, "unknown preset"),
    ({"tracks": [{"name": "X"}]}, "include"),
    ({"tracks": []}, "at least one track"),
    ({"tracks": ["sales", "sales"]}, "two tracks"),
    ({"locations": {"include": ["boston"]}}, "unknown location group"),
    ({"tracks": [{"preset": "sales", "posted_after": "last week"}]}, "not a date"),
    ({"storage": {"type": "s3"}}, "storage.type"),
    ({"lookalikes": {"watch": "all"}}, "lookalikes.watch"),
])
def test_config_errors_are_plain(raw, msg):
    with pytest.raises(config_mod.ConfigError, match=msg):
        config_mod.Config(raw)


def test_bad_yaml_is_explained(tmp_path):
    p = tmp_path / "config.yml"
    p.write_text("tracks:\n  - preset: sales\n bad indent: [\n")
    with pytest.raises(config_mod.ConfigError, match="not valid YAML"):
        config_mod.load(str(p))


def test_home_as_plain_list():
    cfg = config_mod.Config({"locations": {"home": ["Austin", ", TX"]}})
    assert cfg.home.search("Austin, TX") and cfg.home_label == "Home area"


def test_table_matches_headers_loosely_and_keeps_extras():
    t = Table(["company", "WEBSITE", "My notes"], [["Acme", "acme.com", "great"]], COMPANY_COLUMNS)
    assert t.rows[0]["Company"] == "Acme" and t.rows[0]["Website"] == "acme.com"
    assert t.rows[0]["My notes"] == "great" and t.rows[0]["Board ID"] == ""
    assert t.header[:3] == ["Company", "Website", "My notes"]


def test_short_rows_and_blank_rows():
    t = Table(COMPANY_COLUMNS, [["Figma", "figma.com"], ["", ""], []], COMPANY_COLUMNS)
    assert len(t.rows) == 1 and t.rows[0]["Watch"] == ""


@pytest.mark.parametrize("v,expected", [("TRUE", True), (True, True), ("yes", True), ("x", True),
                                        ("FALSE", False), (False, False), ("no", False), ("", None), (None, None)])
def test_watch_value(v, expected):
    assert watch_value(v) is expected


def test_csv_round_trip_with_commas_and_quotes(tmp_path):
    s = FileStore(root=str(tmp_path))
    t = Table.empty(COMPANY_COLUMNS)
    t.rows.append(dict({c: "" for c in COMPANY_COLUMNS}, Company='Acme, "The" Co', Watch=True))
    s.save(companies=t)
    back = s.load_companies().rows[0]
    assert back["Company"] == 'Acme, "The" Co' and back["Watch"] == "TRUE"


def test_excel_bom_is_handled(tmp_path):
    (tmp_path / "companies.csv").write_bytes("﻿Company,Website\nAcme,acme.com\n".encode("utf-8"))
    assert FileStore(root=str(tmp_path)).load_companies().rows[0]["Company"] == "Acme"


def test_template_repo_never_runs():
    from jobwatch.cli import is_template_repo
    env = {"GITHUB_REPOSITORY": "Owner/Job-Watch", "JOB_WATCH_TEMPLATE_REPO": "owner/job-watch"}
    assert is_template_repo(env)
    assert not is_template_repo(dict(env, GITHUB_REPOSITORY="someone/my-jobs"))
    assert not is_template_repo(dict(env, JOB_WATCH_FORCE="1"))
    assert not is_template_repo({})
