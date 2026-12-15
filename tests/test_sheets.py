"""SheetStore against a fake Sheets API, so the google_sheets option is covered without Google."""
from jobwatch.store import COMPANY_COLUMNS, ROLE_COLUMNS, SheetStore
from conftest import TODAY, job, make_config
from jobwatch import fetchers, watch


class _Exec:
    def __init__(self, v):
        self.v = v

    def execute(self):
        return self.v


class FakeValues:
    def __init__(self, tabs):
        self.tabs = tabs

    @staticmethod
    def _tab(rng):
        return rng.split("!")[0].strip("'")

    def get(self, spreadsheetId, range, valueRenderOption=None):
        return _Exec({"values": [list(r) for r in self.tabs.get(self._tab(range), [])]})

    def clear(self, spreadsheetId, range, body):
        self.tabs[self._tab(range)] = []
        return _Exec({})

    def update(self, spreadsheetId, range, valueInputOption, body):
        assert valueInputOption == "RAW", "RAW keeps text like '=cmd' from becoming a formula"
        self.tabs[self._tab(range)] = [list(r) for r in body["values"]]
        return _Exec({})


class FakeSheets:
    def __init__(self, tabs):
        self.tabs = tabs
        self._values = FakeValues(tabs)

    def values(self):
        return self._values

    def get(self, spreadsheetId, fields=None):
        return _Exec({"sheets": [{"properties": {"title": t}} for t in self.tabs]})

    def batchUpdate(self, spreadsheetId, body):
        for r in body["requests"]:
            self.tabs.setdefault(r["addSheet"]["properties"]["title"], [])
        return _Exec({})


def test_empty_sheet_gets_its_tabs():
    tabs = {"Sheet1": []}
    SheetStore("id", svc=FakeSheets(tabs))
    assert tabs["Companies"] == [COMPANY_COLUMNS] and tabs["Roles"] == [ROLE_COLUMNS] and "Status" in tabs


def test_full_run_through_a_sheet(monkeypatch):
    tabs = {"Companies": [COMPANY_COLUMNS, ["Acme", "acme.com", "", True, "greenhouse", "acme"]],
            "Roles": [ROLE_COLUMNS + ["Applied"]], "Status": []}
    store = SheetStore("id", svc=FakeSheets(tabs))
    store.save(state={"polled_companies": ["Acme"]})
    monkeypatch.setattr(fetchers, "fetch", lambda ats, bid, q=None: [job("gh:1"), job("gh:2", "=HYPERLINK(1)")])
    monkeypatch.setattr(fetchers, "FETCHERS", {"greenhouse": None})
    monkeypatch.setattr(fetchers, "PARTIAL", set())
    watch.run(make_config(tracks=[{"name": "Any", "include": ["re:."]}]), store, today=TODAY, channels=[])
    header, *rows = tabs["Roles"]
    assert header[-1] == "Applied" and len(rows) == 2
    assert {r[header.index("Title")] for r in rows} == {"Partner Manager", "HYPERLINK(1)"}
    assert store.load_state()["polled_companies"] == ["Acme"]
    assert tabs["Status"][0] == ["Health", "OK"]


def test_saving_a_shorter_table_blanks_leftovers_without_clearing_first():
    tabs = {"Companies": [], "Roles": [ROLE_COLUMNS + ["Notes"]] + [["x"] * 12 for _ in range(5)], "Status": []}
    fake = FakeSheets(tabs)
    fake._values.clear = None  # must not be needed
    store = SheetStore("id", svc=fake)
    t = store.load_roles()
    t.rows = t.rows[:2]
    store.save(roles=t)
    assert len(tabs["Roles"]) == 6 and all(c == "" for r in tabs["Roles"][3:] for c in r)
    assert len(store.load_roles().rows) == 2
