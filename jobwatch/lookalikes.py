"""Grow the watch list with companies that look like the ones you already watch.

Asks Claude (with web search, so suggestions are current) for companies similar to
your watch list, then finds and verifies each one's job board the same way a
company you typed in yourself would be. Needs an ANTHROPIC_API_KEY secret; without
one this step does nothing.

Every suggestion is written to companies.csv, watched or not, so it is never
suggested twice. Set Watch to FALSE on any you don't want, or TRUE on a suggestion
you do; delete the row and it may come back.
"""
import datetime as dt
import json
import os
import re

import requests

from .verify import root
from .watch import is_watched

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
STOP = {"inc", "ai", "labs", "lab", "hq", "the", "co", "corp", "corporation", "technologies", "technology",
        "software", "io", "app", "group", "company", "formerly"}


def norm_name(n):
    n = re.sub(r"\(.*?\)", " ", str(n or "").lower())
    return "".join(t for t in re.split(r"[^a-z0-9]+", n) if t and t not in STOP)


def build_prompt(cfg, companies, count):
    watched, others = [], []
    for r in companies.rows:
        name = r.get("Company")
        if not name:
            continue
        site = r.get("Website", "")
        entry = f"{name} ({site})" if site else name
        (watched if is_watched(r) else others).append(entry)
    focus = str(cfg.lookalikes.get("focus") or "").strip()
    tracks = ", ".join(t.name for t in cfg.tracks)
    return f"""I track job openings at a list of companies. Suggest {count} more companies I should add.

Companies I watch now:
{chr(10).join('- ' + w for w in watched[:250]) or '- (none yet)'}

Already on my list, do not suggest (I removed or could not track these):
{chr(10).join('- ' + o for o in others[:250]) or '- (none)'}

The kinds of roles I want: {tracks}.
{('What I care about: ' + focus) if focus else ''}

Pick companies that are closest to the ones I watch: same kind of product or market, similar customers, similar stage and momentum. Spread your picks across the different kinds of companies on my list rather than clustering on one. Only suggest companies that are independent and operating today (not acquired, merged or shut down), are hiring, and plausibly employ people in the roles above in the United States. Use web search to check anything you are unsure of, and to find each company's real website.

When you are done, reply with only a JSON array and nothing after it:
[{{"name": "Company name", "website": "company.com", "similar_to": "Company from my list", "why": "under 15 words"}}]"""


def ask_claude(prompt, api_key, model, max_searches, post=None):
    post = post or requests.post
    headers = {"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    messages = [{"role": "user", "content": prompt}]
    # Generous max_tokens: models may think before answering, and that counts too.
    body = {"model": model, "max_tokens": 16000, "messages": messages,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": int(max_searches)}]}
    data = None
    for _ in range(5):  # a long search turn can come back paused; send it back to continue
        r = post(API_URL, headers=headers, json=body, timeout=300)
        if r.status_code == 400 and "web search" in r.text.lower() and "tools" in body:
            # Web search is switched off for this API organization: ask without it.
            print("Web search is not available for this API key; asking without it.")
            body = {k: v for k, v in body.items() if k != "tools"}
            r = post(API_URL, headers=headers, json=body, timeout=300)
        if r.status_code >= 300:
            raise RuntimeError(f"Claude API HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        if data.get("stop_reason") != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": data["content"]}]
        body = dict(body, messages=messages)
    if (data or {}).get("stop_reason") == "max_tokens":
        raise RuntimeError("Claude ran out of room before finishing its list. Try a lower lookalikes.per_run.")
    if (data or {}).get("stop_reason") == "pause_turn":
        raise RuntimeError("Claude's search turn did not finish after several continuations. Try again later.")
    text = "".join(b.get("text", "") for b in (data or {}).get("content", []) if b.get("type") == "text")
    return text, (data or {}).get("usage", {})


def parse_suggestions(text):
    """The last JSON list of objects with a "name" anywhere in the text."""
    dec = json.JSONDecoder()
    best = None
    for i, ch in enumerate(text):
        if ch != "[":
            continue
        try:
            data, _ = dec.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(data, list) and any(isinstance(d, dict) and d.get("name") for d in data):
            best = data
    out = []
    for d in best or []:
        if isinstance(d, dict) and str(d.get("name", "")).strip():
            out.append({k: str(d.get(k) or "").strip() for k in ("name", "website", "similar_to", "why")})
    return out


def run(cfg, store, *, dry_run=False, today=None, count=None, env=None, ask=None, discover=None, channels=(),
        added_file=None):
    """Returns (added_rows, message). `ask` and `discover` are swappable for tests."""
    env = os.environ if env is None else env
    today = today or dt.datetime.now(dt.timezone.utc).date()
    lk = cfg.lookalikes
    if not lk.get("enabled", True):
        return [], "Lookalikes are turned off in config.yml (lookalikes.enabled)."
    api_key = env.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key and ask is None:
        return [], "No ANTHROPIC_API_KEY secret, so no lookalikes were looked up. See the README to turn this on."
    count = int(count or lk.get("per_run") or 5)
    if discover is None:
        from .discover import discover as discover_fn
        discover = discover_fn

    companies = store.load_companies()
    if not any(r.get("Company") for r in companies.rows):
        return [], "Add a few companies to companies.csv first; lookalikes are based on them."
    known_names = {norm_name(r.get("Company")) for r in companies.rows if r.get("Company")}
    known_sites = {root(r.get("Website")) for r in companies.rows if r.get("Website")}

    prompt = build_prompt(cfg, companies, count + 3)  # a few spare, since some will have no board
    if ask is None:
        text, usage = ask_claude(prompt, api_key, lk.get("model") or "claude-sonnet-5-5", lk.get("max_searches") or 8)
    else:
        text, usage = ask(prompt)
    suggestions = parse_suggestions(text)
    if not suggestions:
        raise RuntimeError("Claude's answer had no list of companies in it:\n" + text[:500])

    policy = str(lk.get("watch") or "verified")
    ok_levels = {"verified": {"Verified"}, "likely": {"Verified", "Likely"}, "none": set()}[policy]
    added = []
    for s in suggestions:
        goal = len(added) if policy == "none" else sum(1 for a in added if a["Watch"] == "TRUE")
        if goal >= count or len(added) >= count + 3:
            break
        key, site = norm_name(s["name"]), root(s["website"]) if s["website"] else ""
        if not key or key in known_names or (site and site in known_sites):
            continue
        known_names.add(key)
        if site:
            known_sites.add(site)
        try:
            res = discover(s["name"], s["website"], "")
        except Exception as e:
            res = {"level": "Not found", "evidence": f"error: {str(e)[:60]}"}
        why = "; ".join(x for x in [f"like {s['similar_to']}" if s["similar_to"] else "", s["why"]] if x)
        row = {h: "" for h in companies.header}
        row.update({"Company": s["name"], "Website": s["website"], "Added": str(today),
                    "Source": f"Lookalike ({why})"[:200]})
        # Watch is TRUE for boards that meet your lookalikes.watch setting and blank otherwise;
        # Status says why. Set Watch to TRUE to take up a suggestion.
        if res.get("ats"):
            watch = res["level"] in ok_levels
            row.update({"ATS": res["ats"], "Board ID": res["id"], "Watch": "TRUE" if watch else "",
                        "Status": f"{'Watching' if watch else 'Suggested, not watched'} ({res['level']}: "
                                  f"{res.get('evidence', '')})"[:200]})
        else:
            row.update({"Status": f"Suggested, no supported job board found ({res.get('evidence', '')})"[:200]})
        added.append(row)

    watched = [r for r in added if r["Watch"] == "TRUE"]
    lines = [f"**{len(added)} lookalike compan{'y' if len(added) == 1 else 'ies'} added to your list**"
             f" ({len(watched)} now watched)", ""]
    for r in added:
        lines.append(f"- **{r['Company']}**{' (watching)' if r['Watch'] == 'TRUE' else ' (not watched)'}: "
                     f"{r['Source'][len('Lookalike ('):-1] if r['Source'].startswith('Lookalike (') else r['Source']}")
    lines += ["", "Set Watch to FALSE in companies.csv for any you don't want, or TRUE to watch a suggestion."]
    message = "\n".join(lines) if added else "Claude's suggestions were all already on your list."
    if usage:
        searches = (usage.get("server_tool_use") or {}).get("web_search_requests", 0)
        print(f"Claude usage: {usage.get('input_tokens', 0)} input tokens, {usage.get('output_tokens', 0)} output "
              f"tokens, {searches} web searches")

    if not dry_run and added:
        companies.rows.extend(added)
        store.save(companies=companies)
        if added_file:
            with open(added_file, "w", encoding="utf-8") as f:
                json.dump(added, f)
        if channels:
            from .notify import send_all
            send_all(channels, f"Job Watch added {len(added)} lookalike companies", message)
    return added, message


def reapply(store, path):
    """Re-add companies an earlier run saved to `path`. Used when saving that run collided
    with an edit you made meanwhile: your version is kept and the new rows go on the end."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return "Nothing to re-add."
    companies = store.load_companies()
    have = {norm_name(r.get("Company")) for r in companies.rows}
    new = [r for r in rows if norm_name(r.get("Company")) not in have]
    for r in new:
        companies.rows.append({h: r.get(h, "") for h in companies.header})
    if new:
        store.save(companies=companies)
    return f"Re-added {len(new)} companies."
