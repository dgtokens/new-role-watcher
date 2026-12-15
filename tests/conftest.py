import csv
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobwatch import config as config_mod, fetchers, watch  # noqa: E402
from jobwatch.store import COMPANY_COLUMNS, ROLE_COLUMNS, FileStore  # noqa: E402

TODAY = dt.date(2026, 12, 15)

BASE_CONFIG = {
    "tracks": [{"preset": "partnerships"}, {"preset": "sales", "locations": ["home", "remote_us", "other_us"]}],
    "locations": {"home": {"label": "Boston area", "match": ["Boston", ", MA", "Massachusetts"]},
                  "include": ["home", "remote_us"]},
}


def make_config(**over):
    raw = {k: v for k, v in BASE_CONFIG.items()}
    raw.update(over)
    return config_mod.Config(raw)


def job(jid, title="Partner Manager", posted="2026-12-10", loc="Boston, MA"):
    return {"id": jid, "title": title, "location": loc, "remote": None,
            "url": f"https://example.com/{jid}", "posted": posted}


def role(jid="gh:1", title="Partner Manager", status="Open", alerted="Y", company="Acme",
         first_seen="2026-10-01", url=None):
    return {"Job ID": jid, "Company": company, "Title": title, "Track": "Partnerships", "Location": "Boston, MA",
            "Location group": "Boston area", "URL": url if url is not None else f"https://example.com/{jid}",
            "First seen": first_seen, "Status": status, "Posted": "2026-10-01", "Alerted": alerted}


class Recorder:
    name = "Recorder"

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, title, markdown):
        if self.fail:
            raise RuntimeError("boom")
        self.sent.append((title, markdown))


class Env:
    """A temp repo folder with companies.csv, data/roles.csv and data/status.json."""

    def __init__(self, tmp_path, monkeypatch):
        self.root = tmp_path
        self.mp = monkeypatch
        self.store = FileStore(root=str(tmp_path))

    def companies(self, rows):
        self._write("companies.csv", COMPANY_COLUMNS, rows)

    def roles(self, rows):
        self._write("data/roles.csv", ROLE_COLUMNS, rows)

    def _write(self, rel, cols, rows):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        extra = [k for r in rows for k in r if k not in cols]
        header = cols + list(dict.fromkeys(extra))
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=header)
            w.writeheader()
            for r in rows:
                w.writerow(r)

    def state(self, polled=("Acme",), **extra):
        import json
        p = self.root / "data/status.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict({"polled_companies": list(polled)}, **extra)))

    def read_roles(self):
        return self.store.load_roles().rows

    def read_companies(self):
        return self.store.load_companies().rows

    def run(self, boards, cfg=None, channels=None, dry_run=False, discover=None, partial=()):
        def fake_fetch(ats, bid, queries=None):
            v = boards.get(bid, [])
            if isinstance(v, Exception):
                raise v
            return [dict(j) for j in v]
        self.mp.setattr(fetchers, "fetch", fake_fetch)
        self.mp.setattr(fetchers, "FETCHERS", {"greenhouse": None, "ashby": None, "workday": None})
        self.mp.setattr(fetchers, "PARTIAL", set(partial))
        if channels is None:
            channels = [Recorder()]
        self.channels = channels
        return watch.run(cfg or make_config(), self.store, dry_run=dry_run, today=TODAY, channels=channels,
                         discover=discover or (lambda *a: {"level": "Not found", "evidence": "test"}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.companies([{"Company": "Acme", "Website": "acme.com", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"}])
    e.state()
    return e
