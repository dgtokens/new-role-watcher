"""Read and check config.yml. Every setting has a default, so a near-empty file works."""
import datetime as dt
import os

import yaml

from .classify import GROUPS, PRESETS, Track, phrase_pattern

DEFAULTS = {
    "tracks": [{"preset": "partnerships"}],
    "locations": {"home": {"label": "Home area", "match": []}, "include": ["home", "remote_us"]},
    "alerts": {"max_age_days": 14},
    "notify": {"github_issue": True, "mention_owner": True, "max_listed": 40},
    "discovery": {"max_new_companies_per_run": 10},
    "closing": {"max_per_company": 5, "max_fraction": 0.5},
    "storage": {"type": "files", "companies": "companies.csv", "roles": "data/roles.csv",
                "status": "data/status.json", "report": "OPEN_ROLES.md",
                "sheet_id_env": "JOB_WATCH_SHEET_ID"},
    "lookalikes": {"enabled": True, "per_run": 5, "watch": "verified", "model": "claude-sonnet-5-5",
                   "max_searches": 8, "focus": ""},
}

GROUP_LABELS = {"remote_us": "Remote US", "other_us": "Other US", "outside_us": "Outside US", "unknown": "Unknown"}


class ConfigError(ValueError):
    pass


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(base.get(k), dict) and isinstance(v, dict) else v
    return out


def _given(v, default):
    """The value unless it is missing or blank. 0 is a real setting, not "use the default"."""
    return default if v is None or (isinstance(v, str) and not v.strip()) else v


def _date(v, where):
    if v in (None, ""):
        return None
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError:
        raise ConfigError(f"{where}: '{v}' is not a date like 2026-10-01")


def _groups(v, where):
    v = [v] if isinstance(v, str) else list(v or [])
    bad = [g for g in v if g not in GROUPS]
    if bad:
        raise ConfigError(f"{where}: unknown location group(s) {bad}. Use any of: {', '.join(GROUPS)}")
    return v


class Config:
    def __init__(self, raw=None, path=None):
        self.path = path
        raw = raw or {}
        if not isinstance(raw, dict):
            raise ConfigError("config.yml must be a set of 'name: value' settings")
        c = _merge(DEFAULTS, raw)
        self.raw = c

        # locations
        home = c["locations"].get("home") or {}
        if isinstance(home, list):  # allow "home: [Boston, Cambridge, MA]"
            home = {"match": home}
        self.home_label = str(home.get("label") or "Home area")
        self.home = phrase_pattern(home.get("match") or [])
        self.include_groups = set(_groups(c["locations"].get("include"), "locations.include"))

        # tracks
        self.tracks = []
        seen = set()
        for i, t in enumerate(c.get("tracks") or []):
            where = f"tracks[{i + 1}]"
            if isinstance(t, str):
                t = {"preset": t}
            if not isinstance(t, dict):
                raise ConfigError(f"{where}: each track needs a name or a preset")
            preset = t.get("preset")
            if preset and preset not in PRESETS:
                raise ConfigError(f"{where}: unknown preset '{preset}'. Presets: {', '.join(PRESETS)}")
            name = str(t.get("name") or (PRESETS[preset]["name"] if preset else "")).strip()
            if not name:
                raise ConfigError(f"{where}: give the track a name")
            if name.lower() in seen:
                raise ConfigError(f"{where}: two tracks are called '{name}'")
            seen.add(name.lower())
            include = t.get("include") or []
            if not preset and not include:
                raise ConfigError(f"track '{name}': add some 'include' phrases, or use a preset")
            queries = t.get("search") or (PRESETS[preset]["queries"] if preset else
                                          [p for p in include if not str(p).lower().startswith("re:")])
            max_age = t.get("max_age_days")
            self.tracks.append(Track(
                name=name, preset=preset, include=include, exclude=t.get("exclude") or [], queries=queries,
                locations=_groups(t["locations"], f"track '{name}' locations") if t.get("locations") else None,
                posted_after=_date(t.get("posted_after"), f"track '{name}' posted_after"),
                max_age_days=int(max_age) if max_age not in (None, "") else None))
        if not self.tracks:
            raise ConfigError("add at least one track under 'tracks:'")

        num = lambda section, key, kind: kind(_given(c[section].get(key), DEFAULTS[section][key]))
        self.alert_max_age_days = num("alerts", "max_age_days", int)
        self.notify = c["notify"]
        self.max_new_companies = num("discovery", "max_new_companies_per_run", int)
        self.close_max_per_company = num("closing", "max_per_company", int)
        self.close_max_fraction = num("closing", "max_fraction", float)
        self.storage = c["storage"]
        if self.storage.get("type") not in ("files", "google_sheets"):
            raise ConfigError("storage.type must be 'files' or 'google_sheets'")
        self.lookalikes = c["lookalikes"]
        if str(self.lookalikes.get("watch")) not in ("verified", "likely", "none"):
            raise ConfigError("lookalikes.watch must be 'verified', 'likely' or 'none'")

    def group_label(self, g):
        return self.home_label if g == "home" else GROUP_LABELS.get(g, g)

    def allowed_groups(self, track):
        return track.locations if track.locations is not None else self.include_groups

    def search_queries(self):
        """Keywords for search boards (Workday and the like): every track's, deduplicated."""
        out = []
        for t in self.tracks:
            for q in t.queries:
                if q.lower() not in (x.lower() for x in out):
                    out.append(q)
        return out


def load(path="config.yml"):
    if not os.path.exists(path):
        raise ConfigError(f"{path} not found. Copy config.yml from the template and edit it.")
    with open(path, encoding="utf-8") as f:
        try:
            raw = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"{path} is not valid YAML. Check the indentation near: {e}")
    return Config(raw, path)
