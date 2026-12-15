from jobwatch import lookalikes
from conftest import TODAY, Recorder, make_config


ANSWER = """I'll check a few of these.
```json
[{"name": "Acme Two", "website": "acmetwo.com", "similar_to": "Acme", "why": "same market"},
 {"name": "ACME, Inc.", "website": "acme.com", "similar_to": "Acme", "why": "dupe"},
 {"name": "Nobody", "website": "nobody.io", "similar_to": "Acme", "why": "no board"},
 {"name": "Maybe Co", "website": "maybe.co", "similar_to": "Acme", "why": "close"}]
```"""


def fake_discover(name, site, careers):
    return {"Acme Two": {"ats": "ashby", "id": "acmetwo", "level": "Verified", "evidence": "linked"},
            "Maybe Co": {"ats": "greenhouse", "id": "maybe", "level": "Likely", "evidence": "name"},
            }.get(name, {"level": "Not found", "evidence": "no supported job board found"})


def test_parse_suggestions():
    s = lookalikes.parse_suggestions(ANSWER)
    assert [x["name"] for x in s] == ["Acme Two", "ACME, Inc.", "Nobody", "Maybe Co"]
    assert lookalikes.parse_suggestions("no json here") == []
    bare = 'Here: [{"name": "X", "website": "x.com"}]'
    assert lookalikes.parse_suggestions(bare)[0]["name"] == "X"


def test_adds_new_companies_and_skips_known(env):
    rec = Recorder()
    added, msg = lookalikes.run(make_config(), env.store, today=TODAY, ask=lambda p: (ANSWER, {}),
                                discover=fake_discover, channels=[rec])
    rows = {r["Company"]: r for r in env.read_companies()}
    assert "ACME, Inc." not in rows, "same company as Acme by name and domain"
    assert rows["Acme Two"]["Watch"] == "TRUE" and rows["Acme Two"]["Board ID"] == "acmetwo"
    assert rows["Acme Two"]["Source"].startswith("Lookalike (like Acme")
    assert rows["Nobody"]["Status"].startswith("Suggested, no supported job board"), "kept so it is not suggested again"
    assert rows["Maybe Co"]["Status"].startswith("Suggested, not watched"), "Likely is not watched by default"
    from jobwatch.watch import is_watched
    assert not is_watched(rows["Maybe Co"]) and not is_watched(rows["Nobody"])
    assert is_watched(dict(rows["Maybe Co"], Watch="TRUE")), "set Watch to TRUE to take up a suggestion"
    assert rec.sent and "3 lookalike companies" in rec.sent[0][1]


def test_watch_policy_likely(env):
    cfg = make_config(lookalikes={"watch": "likely"})
    lookalikes.run(cfg, env.store, today=TODAY, ask=lambda p: (ANSWER, {}), discover=fake_discover)
    rows = {r["Company"]: r for r in env.read_companies()}
    assert rows["Maybe Co"]["Watch"] == "TRUE"


def test_count_limits_watched_additions(env):
    added, _ = lookalikes.run(make_config(), env.store, today=TODAY, count=1, ask=lambda p: (ANSWER, {}),
                              discover=fake_discover)
    assert [a["Company"] for a in added] == ["Acme Two"]


def test_prompt_lists_watched_and_removed(env):
    env.companies([{"Company": "Acme", "Website": "acme.com", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Dropped", "Watch": "FALSE"}])
    p = lookalikes.build_prompt(make_config(lookalikes={"focus": "developer tools"}), env.store.load_companies(), 5)
    watched, removed = p.split("Already on my list")
    assert "Acme (acme.com)" in watched and "Dropped" in removed
    assert "developer tools" in p and "Partnerships, Sales" in p


def test_no_api_key_is_a_quiet_no_op(env):
    added, msg = lookalikes.run(make_config(), env.store, env={})
    assert added == [] and "ANTHROPIC_API_KEY" in msg


def test_dry_run_saves_nothing(env):
    before = (env.root / "companies.csv").read_text()
    lookalikes.run(make_config(), env.store, dry_run=True, ask=lambda p: (ANSWER, {}), discover=fake_discover)
    assert (env.root / "companies.csv").read_text() == before


def test_api_call_shape_and_pause_turn():
    calls = []

    class R:
        def __init__(self, d):
            self.status_code, self._d, self.text = 200, d, ""

        def json(self):
            return self._d

    replies = [R({"stop_reason": "pause_turn", "content": [{"type": "text", "text": "searching"}]}),
               R({"stop_reason": "end_turn", "content": [{"type": "text", "text": '[{"name": "A"'},
                                                         {"type": "text", "text": ', "website": "a.com"}]'}],
                  "usage": {"input_tokens": 10}})]

    def post(url, headers, json, timeout):
        calls.append((url, headers, json))
        return replies[len(calls) - 1]

    text, usage = lookalikes.ask_claude("hi", "key", "claude-sonnet-5-5", 4, post=post)
    assert lookalikes.parse_suggestions(text)[0]["website"] == "a.com"
    url, headers, body = calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == "key" and headers["anthropic-version"] == lookalikes.API_VERSION
    assert body["tools"][0] == {"type": "web_search_20250305", "name": "web_search", "max_uses": 4}
    assert "temperature" not in body
    assert calls[1][2]["messages"][-1]["role"] == "assistant", "paused turn is sent back to continue"


def test_parse_picks_the_last_list_even_after_an_earlier_one():
    text = 'Your list had [1, 2] gaps. Final: [{"name": "Z", "website": "z.com"}]'
    assert [x["name"] for x in lookalikes.parse_suggestions(text)] == ["Z"]


def test_reapply_after_a_save_collision(env, tmp_path):
    f = tmp_path / "added.json"
    added, _ = lookalikes.run(make_config(), env.store, today=TODAY, ask=lambda p: (ANSWER, {}),
                              discover=fake_discover, added_file=str(f))
    env.companies([{"Company": "Acme", "Watch": "TRUE", "ATS": "greenhouse", "Board ID": "acme"},
                   {"Company": "Added by you meanwhile"}])
    assert lookalikes.reapply(env.store, str(f)) == f"Re-added {len(added)} companies."
    names = [r["Company"] for r in env.read_companies()]
    assert names[:2] == ["Acme", "Added by you meanwhile"] and "Acme Two" in names
    assert lookalikes.reapply(env.store, str(f)) == "Re-added 0 companies."


def test_max_tokens_stop_is_explained():
    class R:
        status_code, text = 200, ""
        def json(self):
            return {"stop_reason": "max_tokens", "content": []}
    import pytest
    with pytest.raises(RuntimeError, match="ran out of room"):
        lookalikes.ask_claude("hi", "k", "m", 2, post=lambda *a, **k: R())
