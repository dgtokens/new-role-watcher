"""Send alerts. Every channel is optional and turns on when its secret is set.

  GitHub issue  on by default inside GitHub Actions. GitHub emails you and shows it
                in the GitHub mobile app. Nothing to set up.
  Slack         SLACK_WEBHOOK_URL    (an incoming webhook)
  Discord       DISCORD_WEBHOOK_URL  (a channel webhook)
  ntfy          NTFY_TOPIC           (free phone push from ntfy.sh; optional NTFY_SERVER, NTFY_TOKEN)

Messages are written once in Markdown and adapted per channel.
"""
import os
import re

import requests

LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
BOLD = re.compile(r"\*\*(.+?)\*\*")


def _chunks(text, limit):
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:  # one very long line
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def _post(url, **kw):
    r = requests.post(url, timeout=30, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r


class GitHubIssue:
    name = "GitHub issue"

    def __init__(self, token, repo, owner="", mention=True, api="https://api.github.com"):
        self.token, self.repo, self.owner, self.mention, self.api = token, repo, owner, mention, api

    def send(self, title, markdown):
        body = markdown
        if self.mention and self.owner:
            body += f"\n\n<sub>cc @{self.owner}</sub>"
        _post(f"{self.api}/repos/{self.repo}/issues",
              headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"},
              json={"title": title[:250], "body": body[:65000]})


class Slack:
    name = "Slack"

    def __init__(self, webhook):
        self.webhook = webhook

    def send(self, title, markdown):
        text = f"*{title}*\n" + BOLD.sub(r"*\1*", LINK.sub(r"<\2|\1>", markdown))
        for part in _chunks(text, 3500):
            _post(self.webhook, json={"text": part, "unfurl_links": False, "unfurl_media": False})


class Discord:
    name = "Discord"

    def __init__(self, webhook):
        self.webhook = webhook

    def send(self, title, markdown):
        for part in _chunks(f"**{title}**\n{markdown}", 1900):
            _post(self.webhook, json={"content": part, "flags": 4})  # 4 = no link previews


class Ntfy:
    name = "ntfy"

    def __init__(self, topic, server="https://ntfy.sh", token="", click=""):
        self.server, self.topic = server.rstrip("/"), topic
        self.token, self.click = token, click

    def send(self, title, markdown):
        # JSON publishing keeps non-ASCII titles intact.
        text = LINK.sub(r"\1", BOLD.sub(r"\1", markdown))
        msg = {"topic": self.topic, "title": title, "message": text[:3900], "tags": ["briefcase"]}
        if self.click:
            msg["click"] = self.click
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        _post(self.server, json=msg, headers=headers)


def from_env(cfg, env=None):
    """Channels that are switched on, built from environment variables (GitHub secrets)."""
    env = os.environ if env is None else env
    n = cfg.notify
    out = []
    token, repo = env.get("GITHUB_TOKEN", ""), env.get("GITHUB_REPOSITORY", "")
    if n.get("github_issue", True) and token and repo:
        out.append(GitHubIssue(token, repo, env.get("GITHUB_REPOSITORY_OWNER", ""), bool(n.get("mention_owner", True))))
    if env.get("SLACK_WEBHOOK_URL"):
        out.append(Slack(env["SLACK_WEBHOOK_URL"]))
    if env.get("DISCORD_WEBHOOK_URL"):
        out.append(Discord(env["DISCORD_WEBHOOK_URL"]))
    if env.get("NTFY_TOPIC"):
        report = cfg.storage.get("report") if cfg.storage.get("type", "files") == "files" else ""
        out.append(Ntfy(env["NTFY_TOPIC"], env.get("NTFY_SERVER") or "https://ntfy.sh", env.get("NTFY_TOKEN", ""),
                        click=repo_file_url(report or "", env)))
    return out


def repo_file_url(path, env=None):
    env = os.environ if env is None else env
    repo = env.get("GITHUB_REPOSITORY")
    if not (repo and path):
        return ""
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    branch = env.get("GITHUB_REF_NAME") or "main"
    return f"{server}/{repo}/blob/{branch}/{path}"


def scrub(text):
    """Remove URLs and URL paths from an error message. Webhook URLs are secrets, and
    connection errors quote them ("...Max retries exceeded with url: /services/T0/B0/xyz")."""
    text = re.sub(r"https?://\S+", "<url>", str(text))
    text = re.sub(r"(url:\s*)\S+", r"\1<hidden>", text, flags=re.I)
    return re.sub(r"/[\w.-]*(services|webhooks|hooks)/\S+", "/<hidden>", text, flags=re.I)


def send_all(channels, title, markdown):
    """Returns (sent, failures). Never raises, and failure text never contains a URL."""
    sent, failed = [], []
    for ch in channels:
        try:
            ch.send(title, markdown)
            sent.append(ch.name)
        except Exception as e:  # one bad channel must not stop the others
            failed.append(f"{ch.name}: {type(e).__name__} {scrub(e)[:150]}")
    return sent, failed
