"""Health checks run at the end of every poll. Pure functions: no network, no storage.

Each check yields an issue (level, key, message):
  FAIL  something is broken now. Reported in every notification, and the GitHub run
        is marked failed, so GitHub's own failure email is a backup.
  WARN  worth a look. Reported only the first time it appears.

The key identifies an issue across runs, so a WARN that persists is not repeated.
"""
from collections import Counter

STATUSES = {"Open", "Closed", "Excluded"}
ALERTED = {"", "Y", "Skipped"}
ERROR_RATE_WARN = 0.05        # share of boards failing in one run...
ERROR_COUNT_MIN = 3           # ...and at least this many, so one blip on a short list is not news
BOARD_STREAK_WARN = 3         # runs in a row a board errored or returned nothing
CLOSURE_SPIKE_MIN = 10        # closures in one run before the share is checked
CLOSURE_SPIKE_FRACTION = 0.10
MAX_LISTED = 15


def load_state(s):
    s = s if isinstance(s, dict) else {}
    return {
        "board_streaks": {str(k): int(v) for k, v in (s.get("board_streaks") or {}).items()},
        "last_issues": [str(k) for k in (s.get("last_issues") or [])],
    }


def check(state, *, boards, error_boards, empty_boards, closed, roles, company_statuses):
    """`roles` are the role rows as read at the start of the run, before this run's
    changes, so roles added a minute ago never count as late. Returns (issues, new_state)."""
    issues = []
    new_state = {"board_streaks": {}, "last_issues": []}
    g = lambda r, k: str(r.get(k, "") if r.get(k) is not None else "").strip()

    # 1. (Notification failures are added by the run itself, which knows whether sending worked.)

    # 2. Boards that keep failing or keep coming back empty (usually a changed board ID).
    problem = set(error_boards) | set(empty_boards)
    for name in sorted(problem):
        n = state["board_streaks"].get(name, 0) + 1
        new_state["board_streaks"][name] = n
        if n >= BOARD_STREAK_WARN:
            what = "failed" if name in error_boards else "returned no jobs"
            issues.append(("WARN", f"board:{name}",
                           f"{name} {what} {n} runs in a row. Check its ATS and Board ID in your companies list."))

    # 3. Too many boards failing in one run.
    if boards and len(error_boards) >= ERROR_COUNT_MIN and len(error_boards) / boards > ERROR_RATE_WARN:
        issues.append(("WARN", "error-rate", f"{len(error_boards)} of {boards} boards failed this run."))

    # 4. A burst of closures is more often a broken board response than real news.
    open_total = sum(1 for r in roles if g(r, "Status") == "Open")
    if closed >= CLOSURE_SPIKE_MIN and closed > open_total * CLOSURE_SPIKE_FRACTION:
        issues.append(("WARN", "closure-spike",
                       f"{closed} roles marked Closed in one run (of {open_total} open). Spot-check a few."))

    # 5. Data integrity.
    ids = Counter(x for r in roles for x in g(r, "Job ID").lstrip("'").split("|") if x)
    dupes = [k for k, c in ids.items() if c > 1]
    if dupes:
        issues.append(("WARN", "dupe-ids", f"{len(dupes)} job ID(s) appear on more than one role row (first: {dupes[0]})."))
    bad = sum(1 for r in roles if g(r, "Status") not in STATUSES)
    if bad:
        issues.append(("WARN", "bad-status",
                       f"{bad} role row(s) have a Status other than Open, Closed, or Excluded. "
                       "Track your own progress in a column of your own instead."))
    no_url = sum(1 for r in roles if g(r, "Status") == "Open" and not g(r, "URL"))
    if no_url:
        issues.append(("WARN", "no-url", f"{no_url} open role(s) have no URL."))
    odd = sum(1 for r in roles if g(r, "Alerted") not in ALERTED)
    if odd:
        issues.append(("WARN", "bad-alerted", f"{odd} role row(s) have an Alerted value other than blank, Y, or Skipped."))

    # 6. Companies discovery could not handle.
    errs = sum(1 for s in company_statuses if str(s).startswith("Error"))
    if errs:
        issues.append(("WARN", "add-errors", f"{errs} company row(s) hit an error while looking for a job board. "
                                             "Check them by hand."))

    new_state["last_issues"] = [k for _, k, _ in issues]
    return issues, new_state


def to_report(issues, previous_keys):
    """Issues worth telling the user about now: every FAIL, and WARNs not seen last run."""
    prev = set(previous_keys)
    out = []
    for level, key, msg in issues[:MAX_LISTED]:
        new = key not in prev
        out.append({"level": level, "key": key, "message": msg, "new": new,
                    "report": level == "FAIL" or new})
    return out


def has_failure(issues):
    return any(level == "FAIL" for level, _, _ in issues)
