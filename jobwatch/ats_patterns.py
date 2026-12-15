"""Patterns that recognise applicant tracking systems (ATS) from any URL.

Each pattern yields (ats_type, board_id). board_id is what the fetcher needs.
"""
import re
from urllib.parse import unquote

PATTERNS = [
    # Greenhouse
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([\w.-]+)", re.I)),
    ("greenhouse", re.compile(r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/embed/job_board(?:/js)?\?for=([\w.-]+)", re.I)),
    ("greenhouse", re.compile(r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?!embed)([\w.-]+)", re.I)),
    # Ashby
    ("ashby", re.compile(r"api\.ashbyhq\.com/posting-api/job-board/([^/?#\"']+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#\"' ]+)", re.I)),
    # Lever
    ("lever", re.compile(r"api(?:\.eu)?\.lever\.co/v0/postings/([\w.-]+)", re.I)),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([\w.-]+)", re.I)),
    # Workday: tenant.wdN.myworkdayjobs.com/[locale/]site
    ("workday", re.compile(r"([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/wday/cxs/[\w-]+/([\w-]+)", re.I)),
    ("workday", re.compile(r"([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)", re.I)),
    # SmartRecruiters
    ("smartrecruiters", re.compile(r"api\.smartrecruiters\.com/v1/companies/([\w-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)", re.I)),
    # Workable
    ("workable", re.compile(r"apply\.workable\.com/(?:api/v\d/accounts/)?([\w-]+)", re.I)),
    # Gem
    ("gem", re.compile(r"jobs\.gem\.com/([\w-]+)", re.I)),
    # Eightfold (hosted or white-labelled)
    ("eightfold", re.compile(r"([\w-]+)\.eightfold\.ai", re.I)),
    # Others we can at least identify
    ("icims", re.compile(r"([\w-]+)\.icims\.com", re.I)),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/([\w-]+)", re.I)),
    ("oracle", re.compile(r"([\w-]+\.fa\.[\w-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[\w-]+/sites/([\w-]+)", re.I)),
    ("successfactors", re.compile(r"([\w-]+)\.(?:jobs2web|successfactors)\.com", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com/([\w-]+)", re.I)),
    ("dover", re.compile(r"app\.dover\.com/(?:jobs|apply)/([\w-]+)", re.I)),
    ("teamtailor", re.compile(r"([\w-]+)\.teamtailor\.com", re.I)),
    ("recruitee", re.compile(r"([\w-]+)\.recruitee\.com", re.I)),
    ("pinpoint", re.compile(r"([\w-]+)\.pinpointhq\.com", re.I)),
    ("bamboohr", re.compile(r"([\w-]+)\.bamboohr\.com/(?:careers|jobs)", re.I)),
    ("breezy", re.compile(r"([\w-]+)\.breezy\.hr", re.I)),
    ("personio", re.compile(r"([\w-]+)\.jobs\.personio\.(?:de|com)", re.I)),
    ("phenom", re.compile(r"(cdn\.phenompeople\.com|phenom-feeds)", re.I)),
]

BAD_IDS = {"embed", "api", "v1", "jobs", "js", "static", "assets", "www", "careers", "job_board", "job-boards",
           "boards", "favicon.ico", "cdn", "images", "css", "auth", "login", "en", "en-us", "en-US", "search"}


def find_ats(url: str):
    """Return list of (type, board_id) found in one URL or text blob."""
    out = []
    for kind, pat in PATTERNS:
        for m in pat.finditer(url):
            g = [unquote(x) for x in m.groups()]
            if kind == "workday":
                tenant, wd, site = g
                if site.lower() in BAD_IDS or site.lower() in ("wday",):
                    continue
                bid = f"{tenant}|{wd}|{site}"
            elif kind == "oracle":
                bid = f"{g[0]}|{g[1]}"
            else:
                bid = g[0].strip().rstrip(".")
                if bid.lower() in BAD_IDS or len(bid) < 2:
                    continue
            out.append((kind, bid))
    return out
