# Job-search system for Claude Code

A job-search workflow that runs inside Claude Code: CV → skill profile → resume / roadmap → preferences →
job search and ranking → tailored applications and referral outreach → tracking. Claude Code is the
interface; there is no web app. Rules and the file map are in [CLAUDE.md](CLAUDE.md).

## Setup (fresh clone, Windows)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
```

Then open the folder in Claude Code. The guard hooks in `.claude/settings.json` run with
`.venv\Scripts\python.exe`, so create the venv first. On macOS/Linux, change that path to `.venv/bin/python`.

## Commands

| Command | Phase | Status |
|---|---|---|
| `/profile` | 1. CV, GitHub, DSA, courses → `data/profile/skills.yaml` (0–4 ratings with evidence) | built (`/profile --sample` to try) |
| `/resume` | 2A. Master resume, general PDF/DOCX, ATS check | planned |
| `/roadmap` | 2B. Domain fit, live market research, gap analysis, 30/60/90-day plan | planned |
| `/preferences` | 3. CTC, location, dealbreakers | planned |
| `/review` | 4. `data/REVIEW.md`, wait for `APPROVED` | planned |
| `/connect` | 5. Gmail, Sheets, Calendar, GitHub, LinkedIn export, portals | planned |
| `/search` | 6. Find, verify, dedupe, score, rank jobs → tracker | planned |
| `/apply <ids>` | 7. Tailored resume and cover letter, contacts, drafts, approved sends | planned |
| `/followups` | 8. Replies, follow-ups due, timeline | planned |

Add `--dry-run` to any command to run it without sending anything (or set `dry_run: true` in `config.yaml`).

## Deterministic tools (`python -m jobsys ...`)

```
score <jobs.json> [--table] [--today YYYY-MM-DD]   dedupe + score + sort
tracker upsert|show|set                            local data/tracker.xlsx (Jobs, Rejected tabs)
check <draft_id> / send <draft_id> [--dry-run]     outreach limits; send goes through the guard hook
log manual_sent|reply|declined|applied <draft_id>
followups [--today]                                follow-ups due
dnc <email or profile>                             do-not-contact
state show|get|set, dryrun on|off|status
```

Use `--data samples/data` to run against the fictional sample profile.

## Scoring (weights in `config.yaml`)

- Freshness `F = max(5, 100 × 0.5^(age/7))`. 30 days or older = 5. Unknown date = 25, and the job is flagged.
- Match `M = 100 × Σ(w × min(1, mine/needed)) / Σw`: required skills weigh 3, preferred skills weigh 1, and the needed level is 2 unless the post asks for more. Synonyms count as one skill (`jobsys/skills_synonyms.yaml`). If a post lists no skills, M is unknown and the job is flagged REVIEW.
- Priority `P = ceil(0.65 M + 0.35 F)`. Tiers: P1 ≥ 75, P2 ≥ 55, P3 ≥ 35, else P4. Any job with M ≤ 20 is P4.
- Referral `R = 35·connection + 25·contact + 20·common_ground + 20·hiring_signal`, using the job's best contact. Kept separate from P.

## Safety guards (hooks)

- `guard_send.py`
  - `jobsys send` is blocked in dry run, and blocked if the draft breaks a limit: unverified email, 10 cold emails a day, follow-up spacing or count, a reply received, do-not-contact, or the same text already sent to someone else.
  - Otherwise it opens a permission prompt showing the exact recipient and text. Each approval covers that one item.
  - Direct mail-API calls from the shell are blocked.
  - MCP tools that send are blocked in dry run and need approval otherwise.
- `guard_secrets.py`: blocks committing `data/` or `.env`, reading or printing secret files, and asks before `git push`.
