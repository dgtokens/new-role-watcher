"""One Job Watch run: find boards for new companies, poll every watched board,
update the roles table, send alerts, and record health.

Everything here works on in-memory tables; the store reads them at the start and
writes them once at the end, so a run that crashes leaves your data as it was.
"""
import concurrent.futures as cf
import datetime as dt
import re
import sys

from . import fetchers, health
from .classify import classify, location_group
from .store import watch_value

DONE_ALERTED = "Y"
SKIPPED = "Skipped"
GROUP_ORDER = ["home", "remote_us", "other_us", "outside_us", "unknown"]


def log(*a):
    print(*a, file=sys.stderr)


# ------------------------------------------------------------------ helpers

def posted_date(p, today):
    p = str(p or "")
    m = re.match(r"(\d{4}-\d{2}-\d{2})", p)
    if m:
        return dt.datetime.strptime(m.group(1), "%Y-%m-%d").date()
    m = re.search(r"Posted (\d+)\+? Days? Ago", p, re.I)
    if m:
        return today - dt.timedelta(days=int(m.group(1)))
    if re.search(r"Posted (Today|Yesterday)", p, re.I):
        return today - dt.timedelta(days=0 if "today" in p.lower() else 1)
    try:
        return dt.datetime.strptime(p[:25].strip(), "%a, %d %b %Y %H:%M:%S").date()
    except ValueError:
        return None


def clean(s):
    return re.sub(r"\s+", " ", str(s or "").replace("—", "-").replace("–", "-").replace("\xa0", " ")).strip()


def safe(s):
    """Text from a job board, made safe to open in Excel or Sheets: no leading = + - @,
    which spreadsheets would read as a formula."""
    return clean(s).lstrip("=+-@ \t")


def norm_title(t):
    """Title reduced for duplicate matching: punctuation and spacing only, so
    'Partner Manager - Commercial' and 'Partner Manager, Commercial' match while
    'Director - GSI Partners' and 'Director - GSI Partners (Security)' stay distinct."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(t or "").lower())).strip()


def ids_of(row):
    return [x for x in str(row.get("Job ID", "")).lstrip("'").split("|") if x]


# ------------------------------------------------------------------ discovery

def discover_row(row, today, discover):
    """Find the board for one company row and fill in ATS, Board ID, Watch and Status."""
    name = row["Company"]
    try:
        res = discover(name, row.get("Website", ""), row.get("Careers URL", ""))
    except Exception as e:
        res = {"level": "Not found", "evidence": f"error: {str(e)[:80]}"}
    explicit = watch_value(row.get("Watch"))
    if not row.get("Added"):
        row["Added"] = str(today)
    if res.get("ats"):
        # A board is watched when it is confirmed (Verified or Likely) or you set Watch to TRUE.
        # Otherwise Watch is left as you had it and Status says why it isn't watched.
        watch = explicit if explicit is not None else res["level"] in ("Verified", "Likely")
        row["ATS"], row["Board ID"] = res["ats"], res["id"]
        if watch and explicit is None:
            row["Watch"] = "TRUE"
        row["Status"] = clean(f"{'Watching' if watch else 'Found, not watched'} ({res['level']}: {res.get('evidence', '')})")[:200]
        return bool(watch)
    row["Status"] = clean(f"No board found - check manually ({res.get('evidence', 'no board found')})")[:200]
    return False


LINK = re.compile(r"\s*(https?://|www\.)", re.I)


def board_from_link(row, today):
    """A job board link pasted into Board ID, or a board link in Careers URL on a row with
    no ATS yet, becomes a proper ATS and Board ID. Returns True if the row was handled."""
    from .ats_patterns import find_ats
    for field in ("Board ID", "Careers URL"):
        link = str(row.get(field) or "").strip()
        if field == "Board ID" and not LINK.match(link):
            continue
        if field == "Careers URL" and (row.get("ATS") or row.get("Board ID")):
            continue
        hits = [(a, b) for a, b in find_ats(link) if a in fetchers.FETCHERS]
        if hits:
            row["ATS"], row["Board ID"] = hits[0]
            row["Watch"] = "TRUE"  # pasting a board link is a clear "watch this"
            row["Status"] = "Watching (from the board link you entered)"
            row["Added"] = row.get("Added") or str(today)
            return True
        if field == "Board ID":
            row["ATS"] = ""
            row["Status"] = "The link in Board ID isn't a job board Job Watch can read (see README)"
            return True
    return False


def run_discovery(cfg, companies, today, discover):
    """Companies missing an ATS or Board ID, and with no Status yet, get looked up.
    Returns notes for the ones that need a person to look (no board found, or an error)."""
    notes = []
    seen = {}
    todo = []
    for r in companies.rows:
        name = clean(r.get("Company"))
        if not name:
            continue
        r["Company"] = name
        if (LINK.match(str(r.get("Board ID", ""))) or (not r.get("Status") and not r.get("ATS"))) \
                and board_from_link(r, today):
            continue
        key = name.lower()
        if key in seen and not (r.get("ATS") and r.get("Board ID")) and not r.get("Status"):
            r["Status"] = f"Duplicate of {seen[key]}, ignored"
            continue
        seen.setdefault(key, name)
        if not (r.get("ATS") and r.get("Board ID")) and not r.get("Status"):
            todo.append(r)
    for r in todo[:cfg.max_new_companies]:
        try:
            if not discover_row(r, today, discover):
                notes.append(f"{r['Company']}: {r['Status']}")
        except Exception as e:  # one company must never stop the run
            log(f"Discovery for {r['Company']} failed: {type(e).__name__} {str(e)[:120]}")
            r["Status"] = f"Error ({type(e).__name__}) - clear this cell to retry"
            notes.append(f"{r['Company']}: error, check manually")
    if len(todo) > cfg.max_new_companies:
        notes.append(f"{len(todo) - cfg.max_new_companies} more companies will be looked up on the next runs.")
    return notes


def is_watched(row):
    """Watch TRUE: yes. FALSE: no. Blank: yes if it has a board and Job Watch hasn't
    said otherwise (Status empty, as when you type the ATS and Board ID yourself, or
    starting with "Watching")."""
    ats, bid = str(row.get("ATS", "")).strip().lower(), str(row.get("Board ID", "")).strip()
    if not (row.get("Company") and bid and ats in fetchers.FETCHERS):
        return False
    w = watch_value(row.get("Watch"))
    if w is not None:
        return w
    status = str(row.get("Status", "")).strip()
    return not status or status.startswith("Watching")


def watched_boards(companies):
    return [(str(r["ATS"]).strip().lower(), str(r["Board ID"]).strip(), r["Company"])
            for r in companies.rows if is_watched(r)]


# ------------------------------------------------------------------ polling

def poll_board(cfg, ats, bid, company, queries):
    jobs = fetchers.fetch(ats, bid, queries)
    all_ids = {j["id"] for j in jobs}
    out = []
    for j in jobs:
        track = classify(j.get("title"), cfg.tracks)
        if not track:
            continue
        if ats == "workday" and (not j.get("location") or re.match(r"\d+ Locations", j.get("location") or "")):
            j = fetchers.workday_detail(j)
        j = dict(j, track=track, company=company,
                 group=location_group(j.get("location"), j.get("title"), j.get("remote"), cfg.home))
        out.append(j)
    return all_ids, out


def run(cfg, store, *, dry_run=False, today=None, channels=(), discover=None, report_url="", send=True,
        already_sent=(), sent_file=None):
    """Returns a result dict. Raises SystemExit for a run that should be marked failed.

    send=False with already_sent is the redo used when saving collided with an edit you
    made during the run: the roles that run already sent are marked, and nothing is sent."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    if discover is None:
        from .discover import discover as discover_fn
        discover = discover_fn

    companies = store.load_companies()
    roles = store.load_roles()
    state = store.load_state()
    hstate = health.load_state(state.get("health"))
    polled_before = set(state.get("polled_companies") or [])
    had_jobs = set(state.get("boards_with_jobs") or [])
    roles_at_start = [dict(r) for r in roles.rows]

    # 1. Discovery for newly added companies.
    discovery_notes = run_discovery(cfg, companies, today, discover)

    # 2. What is already tracked. A row's Job ID holds one id, or several joined by "|"
    #    when the same requisition is posted in more than one location.
    seen = set()
    row_of_title = {}
    for i, r in enumerate(roles.rows):
        ids = ids_of(r)
        seen.update(ids)
        if (r.get("Status") or "Open") in ("Open", "Excluded") and ids:
            # Excluded rows too, so a role you hid stays hidden when it is reposted in a new city.
            row_of_title.setdefault((str(r.get("Company", "")).lower(), norm_title(r.get("Title"))), i)

    # 3. Poll.
    boards = watched_boards(companies)
    queries = cfg.search_queries()
    live, errors, error_boards, empty_boards, full_polled, polled_ok = set(), [], [], [], set(), set()
    found = {}
    with cf.ThreadPoolExecutor(12) as ex:
        futs = {ex.submit(poll_board, cfg, ats, bid, name, queries): (ats, bid, name) for ats, bid, name in boards}
        for f in cf.as_completed(futs):
            ats, bid, name = futs[f]
            try:
                all_ids, jobs = f.result()
            except Exception as e:
                errors.append(f"{name} ({ats}): {type(e).__name__} {str(e)[:80]}")
                error_boards.append(name)
                continue
            polled_ok.add(name)
            # A board that used to list jobs and now answers with none is almost always a
            # renamed board ID or a rate limiter replying with an empty list. Treating that
            # as "every role closed" would wipe out a whole company in one run, so an empty
            # board closes nothing. A board that has never had jobs is just a quiet company.
            if all_ids:
                had_jobs.add(name)
                if ats not in fetchers.PARTIAL:
                    full_polled.add(name)
            elif name in had_jobs:
                empty_boards.append(name)
            live |= all_ids
            first_load = name not in polled_before
            for j in jobs:
                if j["id"] in seen or j["group"] not in cfg.allowed_groups(j["track"]):
                    continue
                pd = posted_date(j.get("posted"), today)
                t = j["track"]
                if pd and t.posted_after and pd < t.posted_after:
                    continue
                if pd and t.max_age_days is not None and (today - pd).days > t.max_age_days:
                    continue
                j["_alert"] = not first_load and (pd is None or (today - pd).days <= cfg.alert_max_age_days)
                found.setdefault(j["id"], j)

    # 4. Collapse one requisition posted in several cities into one row.
    ordered = sorted(found.values(), key=lambda j: ([t.name for t in cfg.tracks].index(j["track"].name),
                                                    GROUP_ORDER.index(j["group"]), j["company"].lower(), j["title"]))
    dupe_groups = {}
    for j in ordered:
        dupe_groups.setdefault((j["company"].lower(), norm_title(j["title"])), []).append(j)
    new_rows, merges = [], 0
    for key, js in dupe_groups.items():
        ids = [j["id"] for j in js]
        existing = row_of_title.get(key)
        if existing is not None:
            # Already tracked under another location: attach the new ids to that row.
            row = roles.rows[existing]
            row["Job ID"] = "|".join(ids_of(row) + [i for i in ids if i not in ids_of(row)])
            merges += 1
            continue
        rep = js[0]
        locs = []
        for j in js:
            loc = safe(j.get("location"))
            if loc and loc not in locs:
                locs.append(loc)
        loc = "; ".join(locs)
        loc = loc[:150] + ("..." if len(loc) > 150 else "")
        pd = posted_date(rep.get("posted"), today)
        row = {h: "" for h in roles.header}
        row.update({"Job ID": "|".join(ids), "Company": clean(rep["company"]), "Title": safe(rep["title"]),
                    "Track": rep["track"].name, "Location": loc, "Location group": cfg.group_label(rep["group"]),
                    "URL": rep.get("url") or "", "First seen": str(today), "Status": "Open",
                    "Posted": str(pd) if pd else safe(rep.get("posted")),
                    "Alerted": "" if any(j["_alert"] for j in js) else SKIPPED})
        new_rows.append(row)

    # 5. Closures. A row closes only when every id on it is gone from a full board that
    #    returned jobs this run. The cap limits damage from a board answering with a
    #    partial list; a genuine mass closure still completes over the next few runs.
    candidates, open_count = {}, {}
    for i, r in enumerate(roles.rows):
        if (r.get("Status") or "Open") != "Open":
            continue
        comp = r.get("Company", "")
        open_count[comp] = open_count.get(comp, 0) + 1
        ids = ids_of(r)
        if ids and comp in full_polled and all(x not in live for x in ids):
            candidates.setdefault(comp, []).append(i)
    closed, capped = [], []
    for comp, idxs in candidates.items():
        limit = max(1, min(cfg.close_max_per_company, int(open_count[comp] * cfg.close_max_fraction)))
        if len(idxs) > limit:
            capped.append(f"{comp} ({len(idxs)} of {open_count[comp]} vanished at once, closing {limit})")
        closed.extend(sorted(idxs)[:limit])
    for i in closed:
        roles.rows[i]["Status"] = "Closed"
    # A closed role whose posting is back (taken down for a day, or a board hiccup) reopens.
    reopened = 0
    for r in roles.rows:
        if r.get("Status") == "Closed" and any(x in live for x in ids_of(r)):
            r["Status"] = "Open"
            reopened += 1

    # 6. Add and sort newest first.
    roles.rows.extend(new_rows)
    roles.rows.sort(key=lambda r: (str(r.get("First seen", "")), str(r.get("Posted", ""))), reverse=True)

    # 7. Health, then alerts. Pending = open roles not yet sent, including any a
    #    failed earlier run left behind.
    for e in errors:
        log(f"Board failed: {e}")
    already_sent = set(already_sent or ())
    for r in roles.rows:
        if not str(r.get("Alerted", "")).strip() and already_sent.intersection(ids_of(r)):
            r["Alerted"] = DONE_ALERTED
    pending = [r for r in roles.rows if r.get("Status") == "Open" and not str(r.get("Alerted", "")).strip()]
    issues, new_h = health.check(hstate, boards=len(boards), error_boards=error_boards, empty_boards=empty_boards,
                                 closed=len(closed), roles=roles_at_start,
                                 company_statuses=[r.get("Status", "") for r in companies.rows])
    report_issues = [i for i in health.to_report(issues, hstate["last_issues"]) if i["report"]]
    notes = list(discovery_notes)
    started = sorted(polled_ok - polled_before)
    if started:
        quiet = sum(1 for r in new_rows if r["Company"] in started)
        names = ", ".join(started[:8]) + (f" and {len(started) - 8} more" if len(started) > 8 else "")
        notes.append(f"Now watching {names}. {quiet} matching open role{'s' if quiet != 1 else ''} found there "
                     "on this first look; they are in your roles list rather than alerted one by one.")
    title, message = build_alert(cfg, pending, report_issues, notes, report_url)

    def state_now():
        return {"health": new_h, "polled_companies": sorted(polled_before | polled_ok),
                "boards_with_jobs": sorted(had_jobs),
                "issues": [{"level": lv, "message": m} for lv, _, m in issues]}

    # Save before sending: if saving fails, nothing has been sent, so nothing is sent twice.
    if not dry_run:
        store.save(companies=companies, roles=roles, state=state_now(), report=build_report(cfg, roles, companies))

    sent, failed = [], []
    if message:
        if dry_run:
            log("DRY RUN: would send:\n" + title + "\n" + message)
        elif send and channels:
            sent, failed = _send(channels, title, message)
    marked = 0
    if not dry_run and send and (sent or not channels):
        for r in pending:
            r["Alerted"] = DONE_ALERTED
        marked = len(pending)
        if sent_file and pending:
            with open(sent_file, "a", encoding="utf-8") as f:
                f.write("".join(x + "\n" for r in pending for x in ids_of(r)))
    if failed and not sent:
        issues.append(("FAIL", "notify-failed", "Could not send the notification: " + "; ".join(failed)))
    elif failed:
        issues.append(("WARN", "notify-partial", "Some notification channels failed: " + "; ".join(failed)))
    new_h["last_issues"] = [k for _, k, _ in issues]

    if not dry_run and (marked or failed):
        store.save(roles=roles, state=state_now(), report=build_report(cfg, roles, companies))

    result = {"boards": len(boards), "errors": len(errors), "error_list": errors, "reopened": reopened, "new_roles": len(new_rows), "merged": merges,
              "closed": len(closed), "alerted": marked,
              "discovered": len(discovery_notes), "started": started, "empty_boards": len(empty_boards), "capped": capped,
              "sent_via": sent, "failed_channels": failed, "issues": issues, "dry_run": dry_run,
              "title": title, "message": message}

    if boards and len(errors) > len(boards) // 2:
        raise SystemExit(f"{len(errors)} of {len(boards)} boards failed; failing the run. First: {errors[0]}")
    if health.has_failure(issues):
        raise SystemExit("Health check failed: " + "; ".join(m for lv, _, m in issues if lv == "FAIL"))
    return result


def _send(channels, title, message):
    from .notify import send_all
    return send_all(channels, title, message)


# ------------------------------------------------------------------ messages

GROUP_SHORT = {"remote_us": "Remote US", "other_us": "Other US", "outside_us": "Outside US", "unknown": "Location unclear"}


def build_alert(cfg, pending, issues, notes, report_url="", max_listed=None):
    """(title, markdown). Empty markdown means there is nothing to say."""
    max_listed = max_listed or int(cfg.notify.get("max_listed") or 40)
    lines = []
    for i in issues:
        lines.append(f"**{'Problem' if i['level'] == 'FAIL' else 'Heads up'}:** {i['message']}")
    if lines:
        lines.append("")
    track_order = {t.name: n for n, t in enumerate(cfg.tracks)}
    label_order = {cfg.group_label(g): n for n, g in enumerate(GROUP_ORDER)}
    roles = sorted(pending, key=lambda r: (track_order.get(r.get("Track"), 99),
                                           label_order.get(r.get("Location group"), 99),
                                           str(r.get("Company", "")).lower(), str(r.get("Title", ""))))
    if roles:
        n = len(roles)
        lines.append(f"**{n} new role{'s' if n != 1 else ''}**")
        current = None
        for r in roles[:max_listed]:
            if len(cfg.tracks) > 1 and r.get("Track") != current:
                current = r.get("Track")
                lines += ["", f"__{current}__"]
            loc = clean(r.get("Location"))[:60]
            where = r.get("Location group", "")
            lines.append(f"- **{r.get('Company')}**: [{r.get('Title')}]({r.get('URL')}) ({where}{'; ' + loc if loc and loc != where else ''})")
        if n > max_listed:
            more = f"{n - max_listed} more"
            lines += ["", f"**{more}:** [all open roles]({report_url})" if report_url else f"**{more}** in your roles list."]
        elif report_url:
            lines += ["", f"[All open roles]({report_url})"]
    if notes:
        lines += [""] + [f"- {n}" for n in notes] if roles or issues else [f"- {n}" for n in notes]
    if not roles and not issues and not notes:
        return "", ""
    companies = list(dict.fromkeys(str(r.get("Company")) for r in roles))
    if roles:
        title = f"{len(roles)} new role{'s' if len(roles) != 1 else ''}: " + ", ".join(companies[:4])
        if len(companies) > 4:
            title += f" and {len(companies) - 4} more"
    elif issues:
        title = "Job Watch needs a look"
    else:
        title = "Job Watch: watch list updated"
    return title, "\n".join(lines).strip()


def build_report(cfg, roles, companies):
    """OPEN_ROLES.md: every open role, by track, newest first, with working links."""
    watched = {name for _, _, name in watched_boards(companies)}
    open_rows = [r for r in roles.rows if r.get("Status") == "Open" and r.get("Company") in watched]
    watching = len(watched)
    latest = max((str(r.get("First seen", "")) for r in roles.rows), default="")
    out = ["# Open roles", "",
           f"{len(open_rows)} open roles across {watching} watched companies."
           + (f" Last new role found {latest}." if latest else ""),
           "", "This file is rewritten by Job Watch. Edit `companies.csv` and `config.yml`, not this file.", ""]
    esc = lambda s: str(s or "").replace("|", "/").replace("\n", " ")
    for t in cfg.tracks:
        rows = [r for r in open_rows if r.get("Track") == t.name]
        if not rows:
            continue
        out += [f"## {t.name} ({len(rows)})", "", "| Company | Role | Where | Posted | Found |", "|---|---|---|---|---|"]
        for r in rows[:1000]:
            where = esc(r.get("Location group"))
            loc = esc(r.get("Location"))[:70]
            out.append(f"| {esc(r.get('Company'))} | [{esc(r.get('Title'))}]({r.get('URL')}) | {where}"
                       f"{'<br><sub>' + loc + '</sub>' if loc else ''} | {esc(r.get('Posted'))[:10]} | {esc(r.get('First seen'))} |")
        if len(rows) > 1000:
            out.append(f"\n{len(rows) - 1000} more in `data/roles.csv`.")
        out.append("")
    other = [r for r in open_rows if r.get("Track") not in {t.name for t in cfg.tracks}]
    if other:
        out += [f"_{len(other)} open roles belong to tracks no longer in config.yml; they stay in data/roles.csv._", ""]
    return "\n".join(out)
