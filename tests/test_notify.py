from jobwatch import notify
from conftest import make_config


class FakeResp:
    status_code = 201
    text = ""


def capture(monkeypatch):
    calls = []
    monkeypatch.setattr(notify.requests, "post", lambda url, **kw: calls.append((url, kw)) or FakeResp())
    return calls


def test_channels_turn_on_from_secrets():
    cfg = make_config()
    env = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "me/jobs", "SLACK_WEBHOOK_URL": "https://hooks.slack/x",
           "NTFY_TOPIC": "my-jobs"}
    assert [c.name for c in notify.from_env(cfg, env)] == ["GitHub issue", "Slack", "ntfy"]
    assert notify.from_env(cfg, {}) == []
    off = make_config(notify={"github_issue": False})
    assert notify.from_env(off, {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "me/jobs"}) == []


def test_github_issue_mentions_owner(monkeypatch):
    calls = capture(monkeypatch)
    notify.GitHubIssue("tok", "me/jobs", "me").send("2 new roles", "body")
    url, kw = calls[0]
    assert url == "https://api.github.com/repos/me/jobs/issues"
    assert kw["json"]["title"] == "2 new roles" and "@me" in kw["json"]["body"]
    assert kw["headers"]["Authorization"] == "Bearer tok"


def test_slack_converts_markdown(monkeypatch):
    calls = capture(monkeypatch)
    notify.Slack("https://hook").send("T", "- **Acme**: [Partner Manager](https://x.com/1)")
    text = calls[0][1]["json"]["text"]
    assert "*Acme*" in text and "<https://x.com/1|Partner Manager>" in text


def test_discord_splits_long_messages(monkeypatch):
    calls = capture(monkeypatch)
    notify.Discord("https://hook").send("T", "\n".join(f"- line {i} " + "x" * 80 for i in range(100)))
    assert len(calls) > 1 and all(len(c[1]["json"]["content"]) <= 2000 for c in calls)


def test_ntfy_sends_plain_text_json(monkeypatch):
    calls = capture(monkeypatch)
    notify.Ntfy("topic", click="https://github.com/me/jobs").send("Título", "**Acme**: [PM](https://x)")
    url, kw = calls[0]
    assert url == "https://ntfy.sh" and kw["json"]["topic"] == "topic"
    assert kw["json"]["message"] == "Acme: PM" and kw["json"]["title"] == "Título"


def test_send_all_survives_a_broken_channel():
    class Bad:
        name = "Bad"
        def send(self, t, m):
            raise RuntimeError("nope")
    class Good:
        name = "Good"
        def send(self, t, m):
            pass
    sent, failed = notify.send_all([Bad(), Good()], "t", "m")
    assert sent == ["Good"] and failed[0].startswith("Bad: RuntimeError")


def test_report_url():
    env = {"GITHUB_REPOSITORY": "me/jobs", "GITHUB_REF_NAME": "main"}
    assert notify.repo_file_url("OPEN_ROLES.md", env) == "https://github.com/me/jobs/blob/main/OPEN_ROLES.md"
    assert notify.repo_file_url("OPEN_ROLES.md", {}) == ""


def test_failure_text_never_contains_webhook_urls():
    class Leaky:
        name = "Slack"
        def send(self, t, m):
            raise RuntimeError("HTTPSConnectionPool(host='hooks.slack.com', port=443): Max retries exceeded "
                               "with url: /services/T000/B000/SECRET (Caused by https://hooks.slack.com/services/T0/B0/SECRET)")
    _, failed = notify.send_all([Leaky()], "t", "m")
    assert "SECRET" not in failed[0] and "Slack: RuntimeError" in failed[0]
