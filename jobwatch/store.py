"""Where Job Watch keeps its data.

files          (default) companies.csv and data/roles.csv in your repo. The GitHub
               Action commits them back after each run.
google_sheets  the same two tables as tabs in a Google Sheet, through a service account.

Both stores keep any extra columns you add (for example "Applied" or "Notes"),
so you can track your own progress next to each role.
"""
import csv
import io
import json
import os

COMPANY_COLUMNS = ["Company", "Website", "Careers URL", "Watch", "ATS", "Board ID", "Status", "Source", "Added"]
ROLE_COLUMNS = ["Job ID", "Company", "Title", "Track", "Location", "Location group", "URL",
                "First seen", "Status", "Posted", "Alerted"]

TRUE_WORDS = {"true", "yes", "y", "1", "x"}
FALSE_WORDS = {"false", "no", "n", "0"}


def watch_value(v):
    """True, False, or None when blank (blank means "yes, once a board is found")."""
    s = str(v if v is not None else "").strip().lower()
    if s in TRUE_WORDS:
        return True
    if s in FALSE_WORDS:
        return False
    return None


class Table:
    """Rows as dicts keyed by column name. Standard columns are matched without
    regard to case and always present; extra columns are carried through untouched."""

    def __init__(self, header, rows, standard):
        canon = {c.lower(): c for c in standard}
        self.header = []
        for h in header:
            h = str(h if h is not None else "").strip()
            name = canon.get(h.lower(), h)
            if name and name not in self.header:
                self.header.append(name)
        for c in standard:
            if c not in self.header:
                self.header.append(c)
        self.rows = []
        for r in rows:
            d = {}
            for i, h in enumerate(header):
                h = str(h if h is not None else "").strip()
                name = canon.get(h.lower(), h)
                if not name:
                    continue
                v = r[i] if i < len(r) else ""
                d[name] = "" if v is None else (v if isinstance(v, bool) else str(v).strip())
            for c in self.header:
                d.setdefault(c, "")
            if any(str(v).strip() for v in d.values()):
                self.rows.append(d)

    @classmethod
    def empty(cls, standard):
        return cls(list(standard), [], standard)

    def matrix(self):
        out = [list(self.header)]
        for r in self.rows:
            out.append([_out(r.get(h, "")) for h in self.header])
        return out


def _out(v):
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return "" if v is None else str(v)


# ------------------------------------------------------------------ files

class FileStore:
    def __init__(self, companies="companies.csv", roles="data/roles.csv", status="data/status.json",
                 report="OPEN_ROLES.md", root="."):
        self.root = root
        self.paths = {"companies": companies, "roles": roles, "status": status, "report": report}

    def _p(self, key):
        return os.path.join(self.root, self.paths[key])

    def _read_csv(self, key, standard):
        p = self._p(key)
        if not os.path.exists(p):
            return Table.empty(standard)
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        if not rows:
            return Table.empty(standard)
        return Table(rows[0], rows[1:], standard)

    def _write(self, key, text):
        p = self._p(key)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, p)

    def load_companies(self):
        return self._read_csv("companies", COMPANY_COLUMNS)

    def load_roles(self):
        return self._read_csv("roles", ROLE_COLUMNS)

    def load_state(self):
        p = self._p("status")
        if not os.path.exists(p):
            return {}
        try:
            with open(p, encoding="utf-8") as f:
                s = json.load(f)
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, companies=None, roles=None, state=None, report=None):
        if companies is not None:
            self._write("companies", _csv(companies.matrix()))
        if roles is not None:
            self._write("roles", _csv(roles.matrix()))
        if state is not None:
            self._write("status", json.dumps(state, indent=2, sort_keys=True) + "\n")
        if report is not None and self.paths.get("report"):
            self._write("report", report)

    def describe(self):
        return f"{self.paths['companies']} and {self.paths['roles']}"


def _csv(matrix):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerows(matrix)
    return buf.getvalue()


# ------------------------------------------------------------------ Google Sheets

TAB_COMPANIES, TAB_ROLES, TAB_STATUS = "Companies", "Roles", "Status"


class SheetStore:
    """Tabs: Companies, Roles, Status. Missing tabs are created with their headers,
    so an empty Google Sheet shared with the service account is enough to start."""

    def __init__(self, sheet_id, svc=None):
        self.id = sheet_id
        if svc is None:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build
            raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
            if not raw:
                raise SystemExit("GOOGLE_SERVICE_ACCOUNT_JSON is not set. Add it as a repository secret.")
            try:
                info = json.loads(raw)
            except ValueError as e:
                raise SystemExit(f"GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON: {e}")
            creds = service_account.Credentials.from_service_account_info(
                info, scopes=["https://www.googleapis.com/auth/spreadsheets"])
            svc = build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
        self.svc = svc
        self._ensure_tabs()

    def _ensure_tabs(self):
        meta = self.svc.get(spreadsheetId=self.id, fields="sheets.properties.title").execute()
        have = {s["properties"]["title"] for s in meta.get("sheets", [])}
        add = [t for t in (TAB_COMPANIES, TAB_ROLES, TAB_STATUS) if t not in have]
        if add:
            self.svc.batchUpdate(spreadsheetId=self.id, body={"requests": [
                {"addSheet": {"properties": {"title": t}}} for t in add]}).execute()
            for t, cols in ((TAB_COMPANIES, COMPANY_COLUMNS), (TAB_ROLES, ROLE_COLUMNS)):
                if t in add:
                    self._put(t, [cols])

    def _get(self, tab):
        r = self.svc.values().get(spreadsheetId=self.id, range=f"'{tab}'",
                                  valueRenderOption="UNFORMATTED_VALUE").execute()
        return r.get("values", [])

    def _put(self, tab, matrix):
        """Overwrite the tab in one write. Leftover rows and columns from the old content
        are blanked in the same write rather than cleared first, so a failed write can
        never leave the tab empty."""
        old = self._get(tab)
        width = max([len(r) for r in matrix] + [len(r) for r in old] + [1])
        height = max(len(matrix), len(old))
        padded = [list(r) + [""] * (width - len(r)) for r in matrix]
        padded += [[""] * width for _ in range(height - len(matrix))]
        if padded:
            self.svc.values().update(spreadsheetId=self.id, range=f"'{tab}'!A1", valueInputOption="RAW",
                                     body={"values": padded}).execute()

    def _table(self, tab, standard):
        vals = self._get(tab)
        return Table(vals[0], vals[1:], standard) if vals else Table.empty(standard)

    def load_companies(self):
        return self._table(TAB_COMPANIES, COMPANY_COLUMNS)

    def load_roles(self):
        return self._table(TAB_ROLES, ROLE_COLUMNS)

    def load_state(self):
        vals = self._get(TAB_STATUS)
        for row in vals:
            if len(row) >= 2 and str(row[0]) == "State (written by Job Watch, do not edit)":
                try:
                    s = json.loads(row[1])
                    return s if isinstance(s, dict) else {}
                except ValueError:
                    return {}
        return {}

    def save(self, companies=None, roles=None, state=None, report=None):
        if companies is not None:
            self._put(TAB_COMPANIES, companies.matrix())
        if roles is not None:
            self._put(TAB_ROLES, roles.matrix())
        if state is not None:
            rows = [["Health", "OK" if not state.get("issues") else f"{len(state['issues'])} issue(s)"]]
            rows += [[i.get("level", ""), i.get("message", "")] for i in state.get("issues", [])]
            rows += [[""], ["State (written by Job Watch, do not edit)", json.dumps(state, sort_keys=True)]]
            self._put(TAB_STATUS, rows)

    def describe(self):
        return "the Companies and Roles tabs of your Google Sheet"


def open_store(cfg, root="."):
    s = cfg.storage
    if s.get("type") == "google_sheets":
        env = s.get("sheet_id_env") or "JOB_WATCH_SHEET_ID"
        sheet_id = os.environ.get(env, "").strip() or str(s.get("sheet_id") or "").strip()
        if not sheet_id:
            raise SystemExit(f"storage.type is google_sheets but ${env} is not set.")
        return SheetStore(sheet_id)
    return FileStore(s.get("companies", "companies.csv"), s.get("roles", "data/roles.csv"),
                     s.get("status", "data/status.json"), s.get("report", "OPEN_ROLES.md"), root=root)
