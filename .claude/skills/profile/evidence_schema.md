# Profile file formats

## data/profile/evidence.yaml — facts, each traceable to a source

```yaml
evidence:
  - id: E01                     # E01, E02, ... never reuse
    type: internship            # see types below
    title: "Backend intern, ExampleCorp"
    source: "CV p.1"            # or a URL, or "user, 2026-12-10" when the user told you
    verified: true              # true = backed by a document or link (CV, repo, certificate URL, screenshot)
    own_work: true              # false for forks / tutorial follow-alongs
    production: false           # used in production by real users?
    metrics: []                 # ONLY results stated in the source, verbatim; never estimate
    dates: "2025-06 to 2025-08" # or unknown
    skills: [Python, Django, PostgreSQL]
    details: "Built REST endpoints for ..."   # short, from the source
    stats: {}                   # dsa_platform / competition only: {platform, solved, rating, max_rating, by_difficulty, top_topics}
```

Types:

| type | counts as | max level on its own |
|---|---|---|
| `coursework`, `certificate`, `online_course` | learning | 1 |
| `own_project`, `team_project`, `hackathon`, `open_source`, `competition` | project | 2 (two or more projects → 3) |
| `internship`, `job` | work | 3 (4 with `production: true` and a stated metric) |
| `dsa_platform` | DSA practice | DSA skill only, by thresholds in config.yaml; other skills ≤ 1 |
| `fork`, `tutorial` | ignored | 0 |

## data/profile/skills.yaml — ratings (internal only)

```yaml
skills:
  - name: Python
    field: Languages
    proposed_level: 3       # Claude's proposal from the evidence
    evidence: [E01, E04]
    user_override: null     # {level: 2, reason: "...", date: 2026-12-10}
    check: null             # {date, questions: [...], answers_summary: "...", result: pass|partial|fail}
    notes: ""
    # written by `python -m jobsys profile validate` (do not hand-edit):
    level: 3
    ceiling: 3
    ceiling_reason: "2 projects, internship/job"
    confidence: high        # high: 2+ verified items support the level; medium: 1; low: rests on the user's word
    needs_check: false
```
