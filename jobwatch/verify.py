"""Confirm that a job board really belongs to the company.

Returns (level, evidence). Levels:
  "Verified"      : company site links to/loads the board, or the board's own profile names the company AND its website/job links match the company domain
  "Likely"        : board profile name matches the company name, but no domain evidence
  "Unverified"    : found by guessing the slug only
  "Wrong company" : board profile clearly belongs to someone else
"""
import re
from urllib.parse import urlparse
import requests

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/128.0 Safari/537.36"}
STOP = {"inc", "ai", "labs", "lab", "technologies", "technology", "hq", "the", "co", "io", "app", "systems", "security",
        "health", "software", "data", "cloud", "networks", "network", "corp", "corporation", "group", "formerly", "computing"}


def root(u):
    h = urlparse(u if "//" in (u or "") else "https://" + (u or "")).netloc.lower().split(":")[0]
    h = re.sub(r"^(www|careers|jobs|about|pos)\.", "", h)
    parts = h.split(".")
    return parts[-2] if len(parts) >= 2 else h


def toks(name):
    name = re.sub(r"\(.*?\)", " ", name or "").lower()
    return {t for t in re.split(r"[^a-z0-9]+", name) if t and t not in STOP and len(t) > 1}


def name_match(a, b):
    ta, tb = toks(a), toks(b)
    if not ta or not tb:
        return False
    if ta & tb:
        return True
    ja, jb = "".join(sorted(ta)), "".join(sorted(tb))
    return ja in jb or jb in ja or re.sub(r"[^a-z0-9]", "", a.lower()) in re.sub(r"[^a-z0-9]", "", b.lower())


def profile(ats, bid):
    """Return (board_name, board_website, sample_job_hosts)."""
    try:
        if ats == "greenhouse":
            n = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{bid}", headers=UA, timeout=20).json().get("name", "")
            jobs = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{bid}/jobs", headers=UA, timeout=30).json().get("jobs", [])
            return n, "", {urlparse(j.get("absolute_url", "")).netloc for j in jobs[:30]}
        if ats == "ashby":
            q = {"operationName": "ApiOrganizationFromHostedJobsPageName", "variables": {"organizationHostedJobsPageName": bid},
                 "query": "query ApiOrganizationFromHostedJobsPageName($organizationHostedJobsPageName: String!) { organization: organizationFromHostedJobsPageName(organizationHostedJobsPageName: $organizationHostedJobsPageName) { name publicWebsite customJobsPageUrl } }"}
            o = (requests.post("https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiOrganizationFromHostedJobsPageName", json=q, headers=UA, timeout=20).json().get("data") or {}).get("organization") or {}
            return o.get("name", ""), f"{o.get('publicWebsite') or ''} {o.get('customJobsPageUrl') or ''}", set()
        if ats == "lever":
            h = requests.get(f"https://jobs.lever.co/{bid}", headers=UA, timeout=20).text
            t = re.search(r"<title>([^<]*)</title>", h)
            w = re.search(r'class="main-header-logo"[^>]*>\s*<a href="([^"]*)"', h) or re.search(r'<a class="main-header-logo" href="([^"]*)"', h)
            return (t.group(1) if t else ""), (w.group(1) if w else ""), set()
        if ats == "gem":
            jobs = requests.get(f"https://api.gem.com/job_board/v0/{bid}/job_posts/", headers=UA, timeout=20).json()
            return "", "", {urlparse(j.get("absolute_url", "")).netloc for j in jobs[:10]}
        if ats == "smartrecruiters":
            d = requests.get(f"https://api.smartrecruiters.com/v1/companies/{bid}/postings?limit=5", headers=UA, timeout=20).json()
            c = d.get("content", [])
            return (c[0].get("company", {}).get("name", "") if c else ""), "", set()
    except Exception:
        pass
    return "", "", set()


def verify(company, website, ats, bid, sources, visited_hosts, alt_roots=()):
    """sources: how detect found it ({'request','link','html'} or {'hint'})."""
    croot = root(website) if website else ""
    found_on_site = bool(set(sources) & {"request", "link"}) and any(croot and croot in h for h in visited_hosts)
    bname, bsite, hosts = profile(ats, bid)
    site_ok = bool(croot) and (croot in (bsite or "").lower() or any(croot in h for h in hosts))
    nm = name_match(company, bname) if bname else None
    ev = []
    if found_on_site:
        ev.append("linked from company careers page")
    if bname:
        ev.append(f"board name '{bname}'")
    if site_ok:
        ev.append("board website/job links on company domain")
    if found_on_site or site_ok:
        return "Verified", "; ".join(ev)
    # job descriptions mention the company's domain
    if croot and ats in ("greenhouse", "ashby"):
        try:
            if ats == "greenhouse":
                js = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{bid}/jobs?content=true", headers=UA, timeout=30).json().get("jobs", [])[:20]
                txt = " ".join(j.get("content", "") for j in js)
            else:
                js = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{bid}", headers=UA, timeout=30).json().get("jobs", [])[:20]
                txt = " ".join(j.get("descriptionPlain", "") for j in js)
            if re.search(rf"\b{re.escape(croot)}\.(com|ai|io|co|dev|tech|net|org)\b", txt.replace("&#46;", "."), re.I):
                return "Verified", "; ".join(ev + ["job descriptions reference company domain"])
        except Exception:
            pass
    # board's own website matches a site found in independent research
    broots = {root(u) for u in (bsite or "").split()} | {root(h) for h in hosts}
    hit = broots & set(alt_roots)
    if hit and nm is not False:
        return "Verified", "; ".join(ev + [f"board website {sorted(hit)[0]} matches researched company site"])
    # job links on a different domain that still matches the company name (rebrand / new domain)
    if any(h and name_match(company, root(h)) for h in hosts if not re.search(r"greenhouse|gem\.com|lever\.co|ashbyhq", h)):
        return "Verified", "; ".join(ev + ["job links on a company-named domain"])
    foreign = {h for h in hosts if h and not re.search(r"greenhouse\.io|gem\.com|lever\.co|ashbyhq", h) and croot and croot not in h}
    if foreign and not site_ok:
        return "Wrong company", f"job links point to {sorted(foreign)[0]}" + (f"; board name '{bname}'" if bname else "")
    if bname and nm is False and not site_ok:
        return "Wrong company", "; ".join(ev) or "board name does not match"
    if nm:
        return "Likely", "; ".join(ev)
    return "Unverified", "; ".join(ev) or "slug guess only"
