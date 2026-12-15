"""Fetch open jobs from a company's own job board.

Every fetcher returns a list of dicts:
    {"id", "title", "location", "remote", "url", "posted"}
and raises on failure. Board ids are what ats_patterns.find_ats() produces.

Two kinds of board:
  * Full boards (Greenhouse, Ashby, Lever, ...) return every open job, so a job
    missing from a later poll really has closed.
  * Search boards (Workday, Oracle, Eightfold, ...) are too big to pull whole, so
    they are searched with keywords taken from your tracks. They are "partial":
    a missing job may just have dropped out of the search, so they never close roles.
"""
import json
import re
import time
import xml.etree.ElementTree as ET

import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}
S = requests.Session()
S.headers.update(HEADERS)

# Used for search boards when no queries are passed in.
DEFAULT_QUERIES = ["partner", "alliance", "channel", "business development", "account executive", "sales"]


def _get(url, **kw):
    timeout = kw.pop("timeout", 30)
    r = None
    for wait in (0, 5, 20, 60):
        if wait:
            time.sleep(wait)
        r = S.get(url, timeout=timeout, **kw)
        if r.status_code != 429:
            break
    r.raise_for_status()
    return r


def _ts(seconds):
    return time.strftime("%Y-%m-%d", time.gmtime(seconds)) if seconds else None


# ------------------------------------------------------------------ full boards

def greenhouse(bid):
    out = []
    for j in _get(f"https://boards-api.greenhouse.io/v1/boards/{bid}/jobs").json().get("jobs", []):
        out.append({"id": f"gh:{j['id']}", "title": (j.get("title") or "").strip(),
                    "location": (j.get("location") or {}).get("name", ""), "remote": None,
                    "url": j.get("absolute_url"), "posted": j.get("first_published") or j.get("updated_at")})
    return out


def ashby(bid):
    out = []
    for j in _get(f"https://api.ashbyhq.com/posting-api/job-board/{bid}").json().get("jobs", []):
        locs = [j.get("location") or ""] + [s.get("location", "") for s in (j.get("secondaryLocations") or [])]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        loc = "; ".join(x for x in locs if x)
        if country and country.lower() not in loc.lower():
            loc += f" ({country})"
        wt = j.get("workplaceType")
        # Ashby sets isRemote=True on hybrid jobs too, so trust workplaceType when it is there.
        out.append({"id": f"ab:{j.get('id')}", "title": (j.get("title") or "").strip(), "location": loc,
                    "remote": (wt == "Remote") if wt else (bool(j.get("isRemote")) or None),
                    "url": j.get("jobUrl"), "posted": j.get("publishedAt")})
    return out


def lever(bid):
    r = S.get(f"https://api.lever.co/v0/postings/{bid}?mode=json", timeout=30)
    if r.status_code == 404:
        r = _get(f"https://api.eu.lever.co/v0/postings/{bid}?mode=json")
    r.raise_for_status()
    out = []
    for j in r.json():
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location", "")]
        out.append({"id": f"lv:{j.get('id')}", "title": (j.get("text") or "").strip(),
                    "location": "; ".join(x for x in locs if x),
                    "remote": j.get("workplaceType") == "remote", "url": j.get("hostedUrl"),
                    "posted": _ts(j["createdAt"] / 1000) if j.get("createdAt") else None})
    return out


def gem(bid):
    out = []
    for j in _get(f"https://api.gem.com/job_board/v0/{bid}/job_posts/").json():
        loc = j.get("location")
        loc = (loc or {}).get("name", "") if isinstance(loc, dict) else (loc or "")
        out.append({"id": f"gem:{j.get('id') or j.get('absolute_url')}", "title": (j.get("title") or "").strip(),
                    "location": loc, "remote": None, "url": j.get("absolute_url"),
                    "posted": j.get("first_published_at") or j.get("updated_at")})
    return out


def smartrecruiters(bid):
    out, off = [], 0
    while True:
        d = _get(f"https://api.smartrecruiters.com/v1/companies/{bid}/postings?limit=100&offset={off}").json()
        for j in d.get("content", []):
            loc = j.get("location") or {}
            out.append({"id": f"sr:{j.get('id')}", "title": (j.get("name") or "").strip(),
                        "location": ", ".join(x for x in [loc.get("city"), loc.get("region"),
                                                          (loc.get("country") or "").upper()] if x),
                        "remote": bool(loc.get("remote")),
                        "url": f"https://jobs.smartrecruiters.com/{bid}/{j.get('id')}",
                        "posted": j.get("releasedDate")})
        off += 100
        if off >= d.get("totalFound", 0) or off > 3000:
            break
    return out


def workable(bid):
    out = []
    for j in _get(f"https://apply.workable.com/api/v1/widget/accounts/{bid}").json().get("jobs", []):
        locs = j.get("locations") or [{"city": j.get("city"), "region": j.get("state"), "country": j.get("country")}]
        loc = "; ".join(", ".join(x for x in [l.get("city"), l.get("region"), l.get("country")] if x) for l in locs)
        out.append({"id": f"wk:{j.get('shortcode')}", "title": (j.get("title") or "").strip(), "location": loc,
                    "remote": bool(j.get("telecommuting")), "url": j.get("url") or j.get("application_url"),
                    "posted": j.get("published_on")})
    return out


def atlassian(bid="atlassian"):
    out = []
    for j in _get("https://www.atlassian.com/endpoint/careers/listings").json():
        locs = j.get("locations") or []
        out.append({"id": f"atl:{j['id']}", "title": (j.get("title") or "").strip(), "location": "; ".join(locs),
                    "remote": any(l.lower().startswith("remote") for l in locs) or None,
                    "url": f"https://www.atlassian.com/company/careers/details/{j['id']}",
                    "posted": (j.get("portalJobPost") or {}).get("updatedDate")})
    return out


def comeet(bid):
    """bid = "company_uid|token". The token is public, embedded in the company's careers page."""
    path, tok = bid.split("|")
    uid = path.split("/")[-1]
    out = []
    for j in _get(f"https://www.comeet.co/careers-api/2.0/company/{uid}/positions?token={tok}&details=false").json():
        loc = j.get("location") or {}
        remote = bool(loc.get("is_remote") or j.get("workplace_type") == "Remote")
        parts = [loc.get("city"), loc.get("state"), loc.get("name")]
        out.append({"id": f"cm:{uid}:{j['uid']}", "title": (j.get("name") or "").strip(),
                    "location": ", ".join(dict.fromkeys(p for p in parts if p)) + (" (Remote)" if remote else ""),
                    "remote": remote or None,
                    "url": j.get("url_active_page") or j.get("url_comeet_hosted_page"),
                    "posted": (j.get("time_updated") or "")[:10]})
    return out


def rippling(bid):
    """Rippling posts one row per job per location; they are merged by uuid."""
    by = {}
    for j in _get(f"https://api.rippling.com/platform/api/ats/v1/board/{bid}/jobs").json():
        u = j["uuid"]
        loc = (j.get("workLocation") or {}).get("label", "")
        if u in by:
            if loc and loc not in by[u]["location"]:
                by[u]["location"] += "; " + loc
            continue
        by[u] = {"id": f"rp:{u}", "title": (j.get("name") or "").strip(), "location": loc,
                 "remote": ("remote" in loc.lower()) or None, "url": j.get("url"), "posted": None}
    return list(by.values())


def teamtailor(bid):
    """bid = the Teamtailor host, e.g. acme.teamtailor.com. Reads the public RSS feed."""
    root = ET.fromstring(_get(f"https://{bid}/jobs.rss").content)
    out = []
    for it in root.iter("item"):
        locs = []
        for el in it.iter():
            if el.tag.endswith("}location"):
                city = next((c.text for c in el if c.tag.endswith("}city")), None)
                country = next((c.text for c in el if c.tag.endswith("}country")), None)
                locs.append(", ".join(x for x in [city, country] if x))
        remote = (it.findtext("remoteStatus") or "").lower() in ("fully", "remote")
        out.append({"id": f"tt:{it.findtext('guid')}", "title": (it.findtext("title") or "").strip(),
                    "location": "; ".join(x for x in locs if x) + (" (Remote)" if remote else ""),
                    "remote": remote or None, "url": it.findtext("link"), "posted": it.findtext("pubDate")})
    return out


# ------------------------------------------------------------------ search boards

def workday(bid, queries=None):
    """bid = "tenant|wdN|site"."""
    tenant, wd, site = bid.split("|")
    host = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{host}/wday/cxs/{tenant}/{site}/jobs"
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        off = 0
        while True:
            r = None
            for wait in (0, 5, 20, 60):
                if wait:
                    time.sleep(wait)
                r = S.post(api, json={"appliedFacets": {}, "limit": 20, "offset": off, "searchText": q},
                           timeout=30, headers={"Content-Type": "application/json"})
                if r.status_code != 429:
                    break
            if r.status_code == 429 and out:
                return out  # still throttled: keep what was found rather than fail the board
            r.raise_for_status()
            time.sleep(0.5)  # pace requests so Workday tenants don't throttle
            d = r.json()
            posts = d.get("jobPostings", [])
            for j in posts:
                path = j.get("externalPath", "")
                if path in seen:
                    continue
                seen.add(path)
                out.append({"id": f"wd:{tenant}:{path.split('_')[-1] if '_' in path else path}",
                            "title": (j.get("title") or "").strip(), "location": j.get("locationsText", ""),
                            "remote": None, "url": f"{host}/en-US/{site}{path}", "posted": j.get("postedOn")})
            off += 20
            if not posts or off >= min(d.get("total", 0) or 0, 400):
                break
    return out


def workday_detail(job):
    """Resolve vague Workday locations such as '3 Locations'."""
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/en-US/([\w-]+)(/.*)", job.get("url") or "")
    if not m:
        return job
    t, wd, site, path = m.groups()
    try:
        d = S.get(f"https://{t}.{wd}.myworkdayjobs.com/wday/cxs/{t}/{site}{path}", timeout=20).json()
        d = d.get("jobPostingInfo", {})
        locs = [d.get("location", "")] + (d.get("additionalLocations") or [])
        job["location"] = "; ".join(x for x in locs if x)
        if (d.get("remoteType") or "").lower().startswith("remote"):
            job["remote"] = True
        country = (d.get("country") or {}).get("descriptor", "")
        if country and country not in job["location"]:
            job["location"] += f" ({country})"
    except Exception:
        pass
    return job


def eightfold(bid, queries=None):
    """bid = "host|domain", e.g. "acme.eightfold.ai|acme.com"."""
    host, domain = bid.split("|")
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        start = 0
        while True:
            d = _get(f"https://{host}/api/apply/v2/jobs?domain={domain}&start={start}&num=50"
                     f"&query={requests.utils.quote(q)}&sort_by=relevance").json()
            ps = d.get("positions", [])
            for j in ps:
                if j["id"] in seen:
                    continue
                seen.add(j["id"])
                out.append({"id": f"ef:{j['id']}", "title": (j.get("name") or "").strip(),
                            "location": "; ".join(j.get("locations") or [j.get("location", "")]),
                            "remote": (j.get("work_location_option") == "remote") or None,
                            "url": j.get("canonicalPositionUrl") or f"https://{host}/careers?pid={j['id']}",
                            "posted": _ts(j.get("t_create"))})
            start += 50
            if not ps or start >= min(d.get("count", 0), 300):
                break
    return out


def oracle(bid, queries=None):
    """bid = "host|siteNumber" for Oracle Recruiting Cloud."""
    host, site = bid.split("|")
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
               f"&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=100,"
               f"keyword=%22{requests.utils.quote(q)}%22")
        for blk in _get(url).json().get("items", []):
            for j in blk.get("requisitionList", []):
                if j["Id"] in seen:
                    continue
                seen.add(j["Id"])
                out.append({"id": f"or:{j['Id']}", "title": (j.get("Title") or "").strip(),
                            "location": j.get("PrimaryLocation", ""),
                            "remote": j.get("WorkplaceType") == "Remote" or None,
                            "url": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j['Id']}",
                            "posted": j.get("PostedDate")})
    return out


def pcsx(bid, queries=None, pages=8):
    """Eightfold PCS (for example Microsoft). bid = "host|domain". US results only."""
    host, domain = bid.split("|")
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        for p in range(pages):
            d = _get(f"https://{host}/api/pcsx/search?domain={domain}&query={requests.utils.quote(q)}"
                     f"&location=United%20States&start={p * 10}&sort_by=timestamp").json().get("data", {})
            ps = d.get("positions", [])
            for j in ps:
                if j["id"] in seen:
                    continue
                seen.add(j["id"])
                out.append({"id": f"pc:{j['id']}", "title": (j.get("name") or "").strip(),
                            "location": "; ".join(j.get("locations") or []),
                            "remote": (j.get("workLocationOption") == "remote") or None,
                            "url": f"https://{host}{j.get('positionUrl') or '/careers/job/' + str(j['id'])}",
                            "posted": _ts(j.get("postedTs"))})
            if len(ps) < 10:
                break
    return out


def google(bid="google", queries=None, pages=5):
    """Google Careers. US results only. Reads the data embedded in the results page."""
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        for p in range(1, pages + 1):
            h = _get(f"https://www.google.com/about/careers/applications/jobs/results?q={requests.utils.quote(q)}"
                     f"&location=United%20States&sort_by=date&page={p}").text
            m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel", h, re.S)
            rows = (json.loads(m.group(1))[0] or []) if m else []
            for j in rows:
                if j[0] in seen:
                    continue
                seen.add(j[0])
                slug = re.sub(r"[^a-z0-9]+", "-", j[1].lower()).strip("-")
                out.append({"id": f"goog:{j[0]}", "title": j[1], "location": "; ".join(l[0] for l in (j[9] or [])),
                            "remote": None,
                            "url": f"https://www.google.com/about/careers/applications/jobs/results/{j[0]}-{slug}",
                            "posted": _ts(j[12][0]) if j[12] else None})
            if len(rows) < 20:
                break
    return out


def jibe(bid, queries=None):
    """iCIMS / Google Jibe careers sites with an /api/jobs endpoint. bid = careers host."""
    seen, out = set(), []
    for q in (queries or DEFAULT_QUERIES):
        page = 1
        while True:
            d = _get(f"https://{bid}/api/jobs?keywords={requests.utils.quote(q)}&limit=100&page={page}").json()
            js = d.get("jobs", [])
            for w in js:
                j = w.get("data", w)
                if j["req_id"] in seen:
                    continue
                seen.add(j["req_id"])
                loc = j.get("full_location") or ", ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)
                out.append({"id": f"jb:{bid}:{j['req_id']}", "title": (j.get("title") or "").strip(), "location": loc,
                            "remote": ("remote" in (j.get("location_type") or "").lower()) or None,
                            "url": f"https://{bid}/careers-home/jobs/{j['slug']}",
                            "posted": (j.get("posted_date") or "")[:10]})
            page += 1
            if not js or (page - 1) * 100 >= min(d.get("totalCount", 0) or 0, 400):
                break
    return out


# ------------------------------------------------------------------ registry

def _split(bid, i):
    return bid.split("|")[i]


# name: (fetcher, takes search queries, board page URL, API URL)
BOARDS = {
    "greenhouse": (greenhouse, False, lambda b: f"https://job-boards.greenhouse.io/{b}",
                   lambda b: f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs"),
    "ashby": (ashby, False, lambda b: f"https://jobs.ashbyhq.com/{b}",
              lambda b: f"https://api.ashbyhq.com/posting-api/job-board/{b}"),
    "lever": (lever, False, lambda b: f"https://jobs.lever.co/{b}",
              lambda b: f"https://api.lever.co/v0/postings/{b}?mode=json"),
    "gem": (gem, False, lambda b: f"https://jobs.gem.com/{b}",
            lambda b: f"https://api.gem.com/job_board/v0/{b}/job_posts/"),
    "smartrecruiters": (smartrecruiters, False, lambda b: f"https://jobs.smartrecruiters.com/{b}",
                        lambda b: f"https://api.smartrecruiters.com/v1/companies/{b}/postings"),
    "workable": (workable, False, lambda b: f"https://apply.workable.com/{b}",
                 lambda b: f"https://apply.workable.com/api/v1/widget/accounts/{b}"),
    "atlassian": (atlassian, False, lambda b: "https://www.atlassian.com/company/careers/all-jobs",
                  lambda b: "https://www.atlassian.com/endpoint/careers/listings"),
    "comeet": (comeet, False, lambda b: f"https://www.comeet.com/jobs/{_split(b, 0)}",
               lambda b: f"https://www.comeet.co/careers-api/2.0/company/{_split(b, 0).split('/')[-1]}/positions"),
    "rippling": (rippling, False, lambda b: f"https://ats.rippling.com/{b}/jobs",
                 lambda b: f"https://api.rippling.com/platform/api/ats/v1/board/{b}/jobs"),
    "teamtailor": (teamtailor, False, lambda b: f"https://{b}/jobs", lambda b: f"https://{b}/jobs.rss"),
    "workday": (workday, True,
                lambda b: "https://{0}.{1}.myworkdayjobs.com/{2}".format(*b.split("|")),
                lambda b: "https://{0}.{1}.myworkdayjobs.com/wday/cxs/{0}/{2}/jobs (POST)".format(*b.split("|"))),
    "eightfold": (eightfold, True, lambda b: f"https://{_split(b, 0)}/careers",
                  lambda b: f"https://{_split(b, 0)}/api/apply/v2/jobs?domain={_split(b, 1)}"),
    "oracle": (oracle, True, lambda b: f"https://{_split(b, 0)}/hcmUI/CandidateExperience/en/sites/{_split(b, 1)}",
               lambda b: f"https://{_split(b, 0)}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"),
    "pcsx": (pcsx, True, lambda b: f"https://{_split(b, 0)}/careers",
             lambda b: f"https://{_split(b, 0)}/api/pcsx/search?domain={_split(b, 1)}"),
    "google": (google, True, lambda b: "https://www.google.com/about/careers/applications/jobs/results",
               lambda b: "https://www.google.com/about/careers/applications/jobs/results"),
    "jibe": (jibe, True, lambda b: f"https://{b}/careers-home/jobs", lambda b: f"https://{b}/api/jobs"),
}

FETCHERS = {name: v[0] for name, v in BOARDS.items()}
# Boards searched by keyword: a job missing from one poll does not mean it closed.
PARTIAL = {name for name, v in BOARDS.items() if v[1]}


def fetch(ats, bid, queries=None):
    if ats not in FETCHERS:
        raise ValueError(f"no fetcher for {ats}")
    if ats in PARTIAL:
        return FETCHERS[ats](bid, queries=queries)
    return FETCHERS[ats](bid)


def board_url(ats, bid):
    try:
        return BOARDS[ats][2](bid) if ats in BOARDS else ""
    except (IndexError, ValueError):
        return ""


def api_url(ats, bid):
    try:
        return BOARDS[ats][3](bid) if ats in BOARDS else ""
    except (IndexError, ValueError):
        return ""
