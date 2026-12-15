"""Find and verify the job board for a company, from its name and website."""
import re
from urllib.parse import urljoin, urlparse
import requests
from .ats_patterns import find_ats
from . import fetchers
from .verify import verify, root

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/128.0 Safari/537.36"}
RANK = {"Verified": 0, "Likely": 1, "Unverified": 2, "Wrong company": 9}


def _get(u):
    try:
        r = requests.get(u, headers=UA, timeout=20, allow_redirects=True)
        return r.url, (r.text if r.status_code < 400 else "")
    except Exception:
        return u, ""


def slugs(name):
    base = re.sub(r"\(.*?\)", "", name).strip().lower()
    a = re.sub(r"[^a-z0-9]", "", base)
    b = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    c = re.sub(r"\b(ai|inc|labs|hq|technologies|software)\b", "", base).strip()
    c = re.sub(r"[^a-z0-9]", "", c)
    return [s for s in dict.fromkeys([a, b, c, a + "ai", a + "hq", a + "inc"]) if s]


def _exists(ats, bid):
    try:
        return len(fetchers.FETCHERS[ats](bid)) >= 0
    except Exception:
        return False


def _site_domain(website):
    """'https://www.americanexpress.com/' -> 'americanexpress.com'."""
    h = urlparse(website if "//" in (website or "") else "https://" + (website or "")).netloc.lower().split(":")[0]
    return re.sub(r"^www\.", "", h)


def _eightfold_bid(sub, website):
    """ats_patterns finds only the Eightfold subdomain ('aexp'). The fetcher needs
    'host|domain' ('aexp.eightfold.ai|americanexpress.com'). Returns None when the
    board cannot be confirmed, so the company is flagged for a manual check rather
    than watched with an id that silently returns nothing."""
    if "|" in sub:
        return sub
    dom = _site_domain(website)
    if not dom:
        return None
    bid = f"{sub}.eightfold.ai|{dom}"
    try:
        # Empty query lists every open job; a real board for this domain has some.
        return bid if fetchers.FETCHERS["eightfold"](bid, queries=[""]) else None
    except Exception:
        return None


def discover(name, website="", careers=""):
    website = website if not website or website.startswith("http") else "https://" + website
    pages = [careers] if careers else []
    if website:
        pages += [website.rstrip("/") + p for p in ("/careers", "/jobs", "/company/careers", "")]
    cands, hosts = [], []
    for p in pages:
        if not p:
            continue
        final, html = _get(p)
        if not html:
            continue
        hosts.append(urlparse(final).netloc)
        for ats, bid in find_ats(final + " " + html):
            cands.append((ats, bid, ["link"]))
        # one level down: links that look like a jobs page
        for href in re.findall(r'href="([^"]+)"', html)[:400]:
            if re.search(r"open-?(roles|positions)|/jobs|careers", href, re.I) and not href.startswith("#"):
                u = urljoin(final, href)
                if root(u) == root(final) and u != final:
                    f2, h2 = _get(u)
                    for ats, bid in find_ats(f2 + " " + h2):
                        cands.append((ats, bid, ["link"]))
                    break
        if cands:
            break
    for s in slugs(name):
        for ats in ("greenhouse", "ashby", "lever"):
            cands.append((ats, s, ["guess"]))
    seen, best, unconfirmed_eightfold = set(), None, None
    for ats, bid, src in cands:
        k = (ats, bid.lower())
        if k in seen or ats not in fetchers.FETCHERS:
            continue
        seen.add(k)
        if ats == "eightfold":
            full = _eightfold_bid(bid, website)
            if not full:
                unconfirmed_eightfold = bid
                continue
            bid = full
        if "guess" in src and not _exists(ats, bid):
            continue
        lvl, ev = verify(name, website, ats, bid, src, hosts)
        if best is None or RANK[lvl] < RANK[best["level"]]:
            best = {"ats": ats, "id": bid, "level": lvl, "evidence": ev}
        if lvl == "Verified":
            break
    if not best or best["level"] == "Wrong company":
        if unconfirmed_eightfold:
            return {"level": "Not found",
                    "evidence": f"Eightfold board {unconfirmed_eightfold}.eightfold.ai found but its domain could not be confirmed"}
        unsupported = sorted({a for a, b, s in cands if a not in fetchers.FETCHERS})
        return {"level": "Not found", "evidence": ("careers site uses " + ", ".join(unsupported)) if unsupported else "no supported job board found"}
    return best
