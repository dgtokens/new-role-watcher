"""Command line. In GitHub Actions the workflows call these for you.

  python -m jobwatch run [--dry-run]           poll every watched board and send alerts
  python -m jobwatch lookalikes [--dry-run]    add companies similar to your watch list
  python -m jobwatch find-board "Name" site    look up one company's job board
  python -m jobwatch check-title "Title" ...   which track (if any) a job title falls in
  python -m jobwatch check-location "Place"    which location group a location falls in
"""
import argparse
import json
import os
import sys

from . import config as config_mod
from . import notify, store as store_mod, watch


def _summary(md):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(md + "\n")


def is_template_repo(env=None):
    """True inside the published template repo itself, so it never polls or opens issues.
    Copies made with "Use this template" are not templates, so they run normally."""
    env = os.environ if env is None else env
    repo, token = env.get("GITHUB_REPOSITORY"), env.get("GITHUB_TOKEN")
    if env.get("JOB_WATCH_FORCE"):
        return False
    template = env.get("JOB_WATCH_TEMPLATE_REPO", "").strip().lower()
    if repo and template and repo.lower() == template:
        return True
    if not (repo and token):
        return False
    try:
        import requests
        r = requests.get(f"{env.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repo}", timeout=20,
                         headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        return bool(r.ok and r.json().get("is_template"))
    except Exception:
        return False


TEMPLATE_MSG = ("This is the Job Watch template repository, so nothing runs here. "
                "Click 'Use this template' to make your own copy.")


def cmd_run(cfg, a):
    if is_template_repo():
        print(TEMPLATE_MSG)
        _summary(TEMPLATE_MSG)
        return
    st = store_mod.open_store(cfg)
    channels = [] if a.dry_run else notify.from_env(cfg)
    report_url = notify.repo_file_url(cfg.storage.get("report") or "") if cfg.storage.get("type") == "files" else ""
    print(f"Storage: {st.describe()}. Notifications: {', '.join(c.name for c in channels) or 'none'}.")
    already = []
    if a.mark_sent and os.path.exists(a.mark_sent):
        with open(a.mark_sent, encoding="utf-8") as f:
            already = f.read().split()
    try:
        res = watch.run(cfg, st, dry_run=a.dry_run, channels=channels, report_url=report_url,
                        send=not a.no_send, already_sent=already,
                        sent_file=os.environ.get("JOB_WATCH_SENT_FILE") or None)
    except SystemExit as e:
        _summary(f"### Job Watch failed\n\n{e}")
        raise
    lines = [f"Polled {res['boards']} boards ({res['errors']} errors). {res['new_roles']} new roles, "
             f"{res['merged']} repeat postings folded in, {res['closed']} closed, {res['reopened']} reopened, "
             f"{res['alerted']} alerted"
             + (f" via {', '.join(res['sent_via'])}" if res['sent_via'] else "") + "."]
    if res["started"]:
        lines.append(f"Started watching: {', '.join(res['started'])}.")
    for e in res["error_list"][:10]:
        lines.append(f"Board failed: {e}")
    if res["capped"]:
        lines.append("Closures capped for: " + "; ".join(res["capped"]) + ".")
    for lv, _, m in res["issues"]:
        lines.append(f"{lv}: {m}")
    print("\n".join(lines))
    if res["message"]:
        print("\n--- alert ---\n" + res["title"] + "\n" + res["message"])
    _summary("### Job Watch\n\n" + "\n\n".join(lines) + (f"\n\n---\n\n{res['message']}" if res["message"] else ""))


def cmd_lookalikes(cfg, a):
    from . import lookalikes
    if is_template_repo():
        print(TEMPLATE_MSG)
        return
    st = store_mod.open_store(cfg)
    if a.reapply:
        print(lookalikes.reapply(st, a.reapply))
        return
    channels = [] if a.dry_run else notify.from_env(cfg)
    added, msg = lookalikes.run(cfg, st, dry_run=a.dry_run, count=a.count, channels=channels,
                                added_file=os.environ.get("JOB_WATCH_ADDED_FILE") or None)
    print(msg)
    _summary("### Job Watch lookalikes\n\n" + msg)


def cmd_find_board(cfg, a):
    from .discover import discover
    print(json.dumps(discover(a.name, a.website or "", a.careers or ""), indent=2))


def cmd_check_title(cfg, a):
    from .classify import classify
    for t in a.titles:
        track = classify(t, cfg.tracks)
        print(f"{track.name if track else '(not tracked)'}\t{t}")


def cmd_check_location(cfg, a):
    from .classify import location_group
    for loc in a.locations:
        g = location_group(loc, "", None, cfg.home)
        wanted = "kept" if g in cfg.include_groups else "skipped by default"
        print(f"{cfg.group_label(g)} ({wanted})\t{loc}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobwatch", description="Watch company job boards for the roles you want.")
    ap.add_argument("--config", default=os.environ.get("JOB_WATCH_CONFIG", "config.yml"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="poll boards, update roles, send alerts")
    p.add_argument("--dry-run", action="store_true", help="poll and print, but save and send nothing")
    p.add_argument("--no-send", action="store_true", help="save results but send no alerts")
    p.add_argument("--mark-sent", metavar="FILE", help="job IDs (one per line) already alerted; mark them, don't resend")
    p = sub.add_parser("lookalikes", help="add companies similar to your watch list (needs ANTHROPIC_API_KEY)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--count", type=int)
    p.add_argument("--reapply", metavar="FILE", help="re-add companies saved by an earlier run (used by the workflow)")
    p = sub.add_parser("find-board", help="find and verify one company's job board")
    p.add_argument("name")
    p.add_argument("website", nargs="?")
    p.add_argument("careers", nargs="?")
    p = sub.add_parser("check-title", help="show which track job titles fall in")
    p.add_argument("titles", nargs="+")
    p = sub.add_parser("check-location", help="show which location group a location falls in")
    p.add_argument("locations", nargs="+")
    a = ap.parse_args(argv)
    try:
        cfg = config_mod.load(a.config)
    except config_mod.ConfigError as e:
        sys.exit(f"config problem: {e}")
    {"run": cmd_run, "lookalikes": cmd_lookalikes, "find-board": cmd_find_board,
     "check-title": cmd_check_title, "check-location": cmd_check_location}[a.cmd](cfg, a)


if __name__ == "__main__":
    main()
