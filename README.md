# Job Watch

Job Watch checks the job boards of the companies you care about every two hours and tells you when a role you want opens up. It runs free on GitHub Actions, keeps everything in your own repo, and needs no server, no database, and no code.

You give it two things:

1. **A list of companies.** A name and website is enough. Job Watch finds each company's job board and confirms it really belongs to that company.
2. **The roles you want.** Partnerships and sales presets are built in. Any other kind of role takes a few keywords.

It gives you back:

- **An alert for each batch of new roles,** as a GitHub issue (which GitHub emails to you), and optionally in Slack, Discord, or as a phone push through ntfy.
- **`OPEN_ROLES.md`,** a page of every matching open role with links, newest first.
- **`data/roles.csv`,** the full history, including roles that have since closed. Add your own columns (Applied, Notes, Referral) and Job Watch keeps them.
- **A growing watch list, if you want one.** Once a week Claude can suggest companies similar to the ones you watch, and Job Watch adds the ones with a verified job board.

---

## Set it up (about 10 minutes, all in the browser)

**1. Make your own copy.** Click **Use this template** at the top of this page, then **Create a new repository**. Choose **Private** so your search stays yours: your company list and every role you track are saved in the repo, so in a public copy anyone could see them. (Use the template rather than Fork: a fork of a public repo can't be private, and its schedules start switched off.)

**2. Add your companies.** In your copy, open `companies.csv`, click the pencil icon, and replace the examples with your own. Each line only needs a name and a website:

```
Company,Website,Careers URL,Watch,ATS,Board ID,Status,Source,Added
Figma,figma.com
Datadog,datadoghq.com
```

Leave the other columns empty. Job Watch fills them in on its next run. Click **Commit changes** when you're done.

The `Watch` column works like this: `TRUE` means watch, `FALSE` means don't, and blank lets Job Watch decide. It watches a board it found itself only when it could confirm the board belongs to that company, and the `Status` column always says what it did and why.

**3. Say what you're looking for.** Open `config.yml` and edit two things:

- `tracks:` the kinds of roles you want (see [Tracks](#tracks-what-roles-you-want)).
- `locations:` your home area and whether you want remote, other US cities, or roles outside the US.

**4. Run it once.** Go to the **Actions** tab (if Actions are switched off for your account, GitHub shows a button to turn them on). Click **Job Watch** on the left, then **Run workflow**. After a minute or two you'll get a GitHub issue saying which companies it's now watching, and `OPEN_ROLES.md` will list every matching role it found.

From then on it runs every two hours by itself. The first look at any company is quiet: the roles it finds go in your list, and you're only alerted about roles that open after that.

> **Not getting emails?** GitHub sends issue alerts to the email in Settings > Notifications. Job Watch also @mentions you in each issue to make sure GitHub notifies you. The GitHub mobile app shows them as push notifications.

---

## Day to day

| To do this | Do this |
|---|---|
| Add a company | Add a line to `companies.csv` with its name and website. |
| Stop watching a company | Set its `Watch` column to `FALSE`. Its roles stay in your history. |
| Fix a company whose board wasn't found | Paste a link to its job board (for example `https://jobs.ashbyhq.com/acme`) into `Board ID`. Job Watch reads the link on the next run and starts watching. |
| Watch a board Job Watch wasn't sure about | Its Status says "Found, not watched". Set `Watch` to `TRUE`. |
| Track your applications | Add a column to `data/roles.csv` (for example `Applied`). Leave the `Status` column to Job Watch. |
| Hide a role you're not interested in | Set its `Status` to `Excluded`. |
| Test a title, location, or company | Actions > **Check a title, location, or company** > Run workflow. Results show on the run's summary page. |
| Look without changing anything | Actions > Job Watch > Run workflow, and tick **Look only**. |

---

## Tracks: what roles you want

A track is a kind of role. Each job title is checked against your tracks in order, and the first one that matches wins.

**Presets.** These are tuned on several thousand real job titles:

- `partnerships`: partner, alliance, channel, ecosystem, ISV, and business development roles. It leaves out partner marketing, partner engineering, partner operations, BDR and SDR roles, and the like.
- `sales`: individual-contributor account executive roles in any territory, including channel AE titles. It leaves out SDR, SMB, sales managers and other people managers, federal and public sector, and inside sales.

```yaml
tracks:
  - preset: partnerships
  - preset: sales
    locations: [home, remote_us, other_us]   # this track also takes any US city
```

**Your own track.** List phrases to include and exclude. Matching ignores case and works on whole words, so `ae` won't match "Israel".

```yaml
tracks:
  - name: Product
    include: ["product manager", "product lead", "head of product"]
    exclude: ["intern", "associate", "marketing"]
    max_age_days: 30
```

Optional settings for any track:

| Setting | What it does |
|---|---|
| `exclude` | Phrases that rule a title out. Works on presets too. |
| `locations` | Location groups for this track only, in place of the global setting. |
| `max_age_days` | Skip roles posted more than this many days ago. |
| `posted_after` | Skip roles posted before a date, like `2026-10-01`. |
| `search` | Keywords used on very large boards (Workday, Oracle, Eightfold). Defaults to the track's include phrases. |

Roles with no posting date are kept, since their age can't be checked. A phrase starting with `re:` is treated as a regular expression, if you need one.

---

## Locations

Every role lands in one location group:

| Group | Means |
|---|---|
| `home` | Matches one of your `home` phrases (for example "Boston" or "MA"). |
| `remote_us` | Remote in the US, or remote with no country named. |
| `other_us` | A US location outside your home area. |
| `outside_us` | Outside the US, including remote roles tied to another country. |
| `unknown` | No usable location. |

```yaml
locations:
  home:
    label: Austin area
    match: ["Austin", "Round Rock", "TX"]
  include: [home, remote_us]
```

A role posted in several places is kept if any of them is a group you want, and the same role posted once per city is folded into a single row. Location handling is built for US job seekers. Outside the US, set `include: [outside_us]` and use your city in `home`.

---

## Alerts

Alerts list new roles grouped by track, with your home area first and then remote. A role is alerted once. Roles posted more than `alerts.max_age_days` ago (14 by default) go into your list without an alert.

**GitHub issues** are on by default and need no setup. To add other channels, go to Settings > Secrets and variables > Actions > **New repository secret**:

| Channel | Secret name | Value |
|---|---|---|
| Slack | `SLACK_WEBHOOK_URL` | An [incoming webhook](https://api.slack.com/messaging/webhooks) URL |
| Discord | `DISCORD_WEBHOOK_URL` | A channel webhook URL (Channel settings > Integrations > Webhooks) |
| Phone push | `NTFY_TOPIC` | A hard-to-guess topic name, like `jobs-7f3k9q`. Install the [ntfy app](https://ntfy.sh) and subscribe to the same topic. |

Anyone who knows an ntfy topic name can read it, so pick a random one. If you run your own ntfy server, add its address as a repository variable named `NTFY_SERVER`, and an access token as a secret named `NTFY_TOKEN` if it needs one.

To turn off GitHub issues, set `notify.github_issue: false` in `config.yml`. If you turn off every channel, new roles still appear in `OPEN_ROLES.md` but nothing is sent.

If every channel fails, the run is marked failed (GitHub emails you about that too) and the roles are sent on the next run.

---

## Lookalike companies (optional)

Once a week, Job Watch can ask Claude for companies similar to the ones you watch. Claude uses web search to check each suggestion is current, and Job Watch then finds and verifies each company's job board before adding it to `companies.csv`, with a note on which of your companies it resembles. You get an alert listing what was added.

**Turn it on:**

1. Get an API key at [platform.claude.com](https://platform.claude.com) and add a little credit.
2. Add it as a repository secret named `ANTHROPIC_API_KEY`.
3. Optionally run it now: Actions > **Find lookalike companies** > Run workflow.

**Settings** (in `config.yml` under `lookalikes:`):

- `per_run`: companies to add each week (default 5).
- `watch`: `verified` watches only boards confirmed to belong to the company (default). `likely` also watches boards whose name matches. `none` adds suggestions with `Watch` set to `FALSE` so you can review them first.
- `focus`: a sentence that steers the picks, like `"AI infrastructure and developer tools, Series B or later"`.

Every suggestion stays in `companies.csv` even if it isn't watched, so it isn't suggested again. Set `Watch` to `TRUE` to take up a suggestion, or `FALSE` to drop one you're watching. A weekly run uses up to 8 web searches ($10 per 1,000 searches) plus tokens, which usually comes to well under a dollar.

Without the secret, the weekly run does nothing and finishes green.

---

## Supported job boards

Job Watch reads companies' public job board feeds, the same ones their careers pages use.

| ATS | Board ID looks like | Notes |
|---|---|---|
| Greenhouse | `figma` | from `job-boards.greenhouse.io/figma` |
| Ashby | `ramp` | from `jobs.ashbyhq.com/ramp` |
| Lever | `acme` | from `jobs.lever.co/acme` |
| Workday | `salesforce\|wd12\|External_Career_Site` | tenant, wd number, and site from `salesforce.wd12.myworkdayjobs.com/External_Career_Site` |
| SmartRecruiters | `Canva` | from `jobs.smartrecruiters.com/Canva` |
| Workable | `acme` | from `apply.workable.com/acme` |
| Gem | `acme` | from `jobs.gem.com/acme` |
| Rippling | `acme` | from `ats.rippling.com/acme` |
| Teamtailor | `acme.teamtailor.com` | the host name |
| Eightfold | `acme.eightfold.ai\|acme.com` | host and company domain |
| Oracle | `host\|siteNumber` | from an `oraclecloud.com/hcmUI/CandidateExperience` URL |
| Comeet | `company-path\|token` | token from the careers page |
| iCIMS careers sites | `careers.acme.com` | sites with an `/api/jobs` endpoint (`jibe`) |
| Google, Microsoft, Atlassian | `google`, `host\|domain`, `atlassian` | their own careers sites (`google`, `pcsx`, `atlassian`) |

Workday, Oracle, Eightfold, iCIMS, Google, and Microsoft boards are too large to read in full, so they're searched with your tracks' keywords. Because those results are partial, roles on them are never marked Closed.

Companies on boards that aren't supported (for example some iCIMS, Jobvite, or SuccessFactors sites) get the status "No board found - check manually", naming the system they use.

---

## How it stays reliable

- **Verified boards only.** A board found by guessing a URL is checked against the company's website and job links before it's watched, so "Notion" can't quietly turn into someone else's board.
- **Careful closing.** A role is marked Closed only when it disappears from a board that answered with a full list. A board that suddenly returns nothing closes nothing, and no more than 5 roles (or half a company's roles) close in one run. If a closed role's posting comes back, it reopens.
- **Health checks.** Each run checks for boards failing or going empty several runs in a row, bursts of closures, duplicate rows, and alerts that couldn't be sent. Problems appear at the top of your next alert. A new warning is shown once; a failure is shown every time.
- **No lost or doubled alerts.** Results are saved before anything is sent, and a role is marked as alerted only after a channel confirms delivery. If you edit `companies.csv` or `data/roles.csv` on GitHub while a run is going and git can't combine the two, your version is kept and the run is redone on top of it, without sending anything twice.
- **Quiet commits.** Results are saved back to the repo only when something changed.

---

## Using a Google Sheet instead

If you'd rather keep everything in a spreadsheet:

1. Create a Google Cloud service account, download its JSON key, and add the whole file's contents as a secret named `GOOGLE_SERVICE_ACCOUNT_JSON`.
2. Create an empty Google Sheet and share it with the service account's email address as an Editor.
3. Add the sheet's ID (the long part of its URL) as a repository **variable** named `JOB_WATCH_SHEET_ID`.
4. In `config.yml`, change the `type:` line under `storage:` to `type: google_sheets`.

On its first run Job Watch adds three tabs to the sheet: **Companies**, **Roles**, and **Status**. From then on, the Companies tab is your watch list (`companies.csv` is no longer used) and the Roles tab replaces `data/roles.csv` and `OPEN_ROLES.md`. Both work the same way as the CSV files, extra columns included. Settings still live in `config.yml`.

Each run rewrites the tabs, so an edit you make during the minute or so a run takes can be overwritten. Edit between runs.

---

## Costs and limits

- **GitHub Actions** is free for public repos. Private repos use your plan's included Actions allowance. GitHub rounds each run up to whole minutes, and a run takes one to two, so checking every two hours uses about 400 to 750 minutes a month. That fits inside what GitHub's free plan includes (about 2,000 minutes). To check less often, change the `cron` line in `.github/workflows/watch.yml` (for example `17 */4 * * *` for every four hours).
- **GitHub schedules can run late** at busy times, sometimes by 15 minutes or more.
- **Public repos only:** GitHub pauses schedules in a public repo with no activity for 60 days. If that happens, the Actions tab shows a button to turn the schedule back on. Private repos aren't affected.
- **Lookalikes** cost a small amount of Claude API usage, as above. Everything else is free.

---

## Troubleshooting

**A company says "No board found - check manually."** Open its careers page, click one job, and look at the link. If it goes to a supported board (see the table above), paste that link into `Board ID`. If the company lists jobs on a different domain, put that page in `Careers URL` and clear `Status` to retry.

**A role I want was missed.** Run **Check a title, location, or company** with the exact title and location. If the title isn't tracked, add a phrase to your track's `include`. If the location is skipped, add its group to `include` or add a phrase to `home`.

**I'm getting roles I don't want.** Add phrases to the track's `exclude`.

**"returned no jobs 3 runs in a row."** The board used to list jobs and now lists none, so the company has probably moved to a new job board. Clear its `ATS`, `Board ID`, and `Status` to have it looked up again, or paste the new board link into `Board ID`.

**The Action failed.** Open the run in the Actions tab. The summary at the top says what happened in plain words.

**`config problem: ...`** The message names the setting. YAML is fussy about indentation: use spaces, not tabs, and line things up like the examples.

---

## Running it on your own computer

You don't need to, but you can. With Python 3.11 or later:

```
pip install -r requirements.txt
```

```
python -m jobwatch run --dry-run
```

Other commands: `python -m jobwatch lookalikes`, `find-board "Name" website.com`, `check-title "Title"`, and `check-location "Place"`. Run the tests with `pip install pytest` and then `python -m pytest`.

---

## License

MIT. See [LICENSE](LICENSE).
