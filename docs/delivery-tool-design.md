# Delivery Forecasting and Risk Tool: Design and Implementation Plan

Status: design only. No code has been written yet.

Stack: Django, PostgreSQL, pandas/NumPy, HTMX, Bootstrap 5, Celery + Redis, Docker, Azure.

Decisions locked in:

- Server-rendered Django UI with HTMX (no separate SPA for now)
- Google login only (django-allauth), invite-only signup
- Multi-tenant (Organization, Team) with a shared database and a team foreign key on every model
- Full status history (transition tables, not just current status)
- CSV import first; Jira and Azure DevOps sync later
- Bootstrap 5 for the UI

---

## 1. Purpose

A tool for a team lead to manage one or many projects with a team of resources, forecast delivery dates, and flag hurdles early. It also includes to-dos and reminders.

## 2. Hurdle categories

| Category | Examples |
|---|---|
| Resource | Planned leave and holidays, attrition risk, key-person dependency, over-allocation across projects, context switching, onboarding ramp-up, skill gaps |
| Scope | Scope creep, requirement churn after sign-off, unclear acceptance criteria |
| Dependencies | Another team's deliverable, vendor or third-party API, environment or infra availability, pending access or approvals |
| Quality | Rising bug rate, reopened tickets, tech debt, flaky tests, UAT failures |
| Estimation | Chronic under-estimation, unestimated work, stories that keep rolling over |
| Stakeholder | Slow decisions, unavailable product owner, shifting priorities |
| Release and ops | Deployment risk, compliance or security review, performance testing, production incidents eating sprint capacity |
| Cross-project | Two projects competing for the same person or the same deadline |
| Closure | Handover docs, knowledge transfer, support model, client sign-off, post-release warranty effort |
| People and health | Sustained overtime, low morale, a blocked person who stays silent |

## 3. Functional requirements

### A. Portfolio and project setup
- FR1: Manage one or many projects, each with scope, milestones, target date, priority and status.
- FR2: Define phases and milestones (design, build, UAT, release, closure).
- FR3: Handle project dependencies, within and across projects.

### B. Team and capacity
- FR4: Maintain a team roster with skills, role and allocation percentage per project.
- FR5: Track leave, holidays and part-time availability.
- FR6: Compute net capacity per person, per week and per project.
- FR7: Flag over-allocation and single-person dependencies.

### C. Work tracking (data ingestion)
- FR8: Import work items (stories, tasks, bugs) from CSV now; Jira or Azure DevOps API later.
- FR9: Track status, estimates, assignee, created, started and done dates, and blockers.
- FR10: Capture manual entries for things not in tickets (risks, decisions, vendor delays).

### D. Forecasting
- FR11: Burn-up and burn-down per project, with scope-change overlay.
- FR12: Throughput and velocity trends, plus cycle-time percentiles (P50, P85, P95).
- FR13: Monte Carlo delivery forecast with probabilistic dates (for example "70% by 12 Dec, 90% by 5 Jan").
- FR14: What-if scenarios: add or remove a person, add scope, shift the deadline.
- FR15: Forecast the combined impact when several projects share people.

### E. Risk and hurdle detection (early warning)
- FR16: Rule-based alerts, for example:
  - Forecast date later than target date
  - Scope grew more than X% in a sprint
  - Ticket aging beyond P85 cycle time
  - Person allocated over 100%
  - Milestone due in N days with low completion
  - Bug inflow greater than bug closure
  - Blocked items older than N days
- FR17: Risk register: add, score (probability x impact), assign owner and mitigation, track status.
- FR18: Project health score (on track, at risk, off track) with the reasons behind it.
- FR19: Trend-based early warnings (for example "slipping 3 sprints in a row").

### F. Reporting and communication
- FR20: Portfolio dashboard: all projects, health, forecast vs target, top risks.
- FR21: Project drill-down with team load, timeline and risk list.
- FR22: Weekly auto-generated status summary.
- FR23: Notifications via email, Teams or Slack when a risk threshold is crossed.
- FR24: Export to PDF, Excel or PowerPoint.

### G. Platform
- FR25: Google login, roles (owner, lead, member, viewer).
- FR26: Audit history, including how forecasts and risk scores changed over time.
- FR27: Scheduled data sync and alert evaluation.

### H. AI layer (later, optional)
- FR28: LLM summarises why a project is at risk and suggests mitigations.
- FR29: Natural-language queries ("which projects will miss December?").
- FR30: Scan standup notes or meeting minutes for hidden blockers.

### I. To-dos and reminders
- FR31: Create to-dos with title, description, due date, priority and status (open, in progress, done).
- FR32: Link a to-do to a project, milestone, risk, work item or person.
- FR33: Assign to-dos to yourself or a team member, with "my to-dos" and "delegated to others" views.
- FR34: Recurring to-dos (weekly 1:1 prep, Friday status report, monthly risk review).
- FR35: Optional reminders per to-do (at due time, 1 day before, custom), with snooze and dismiss.
- FR36: Reminder channels: in-app, email, Teams or Slack, configurable per user.
- FR37: Overdue handling: daily digest, optional escalation to the lead.
- FR38: Auto-suggested to-dos from alerts (for example "ticket blocked 5 days" suggests "Unblock ticket X").
- FR39: Daily or weekly digest of today's to-dos, overdue items and milestones due soon.
- FR40: To-do history (created, changed, completed).

### J. Multi-tenancy and access
- FR41: Organizations contain Teams; users belong to teams with a role.
- FR42: Invite-only onboarding by email; Google sign-in without a matching invite is rejected.
- FR43: Cross-team interaction through explicit sharing (project share, cross-team dependency, shared person).

## 4. Tech stack

| Layer | Choice |
|---|---|
| Framework | Django (current LTS; verify the exact version on djangoproject.com before installing) |
| Database | PostgreSQL 16 |
| ORM and migrations | Django ORM |
| Auth | django-allauth with Google provider (OIDC), local signup disabled |
| Forecasting | pandas, NumPy, SciPy in a pure-Python `services/` layer |
| Frontend | Django templates, HTMX, Bootstrap 5, Plotly (charts) |
| Background jobs | Celery + Redis (celery beat for schedules) |
| Audit | django-simple-history plus dedicated transition tables |
| Notifications | Django email backend, Teams and Slack webhooks |
| Config | django-environ locally, Azure Key Vault in production |
| Testing | pytest, pytest-django |
| Quality | Ruff (lint and format), pre-commit |
| Deployment | Docker, gunicorn, WhiteNoise, Azure Container Apps, Azure Database for PostgreSQL |
| CI | GitHub Actions |
| Errors | Sentry |
| Later | Django REST Framework (only if an API consumer appears), Anthropic or Azure OpenAI SDK |

### Server-rendered vs client-rendered

- Server-rendered (our approach): Django builds the full HTML for each page. HTMX swaps small HTML fragments for dynamic behaviour (for example marking a to-do done) without a full reload and without writing JavaScript.
- Client-rendered (SPA such as Angular): the server returns JSON and the browser builds the page.
- Plotly charts are drawn in the browser, but Django prepares and embeds the data.
- If a drag-and-drop timeline is needed later, add Django REST Framework and build only that screen in Angular. Nothing is thrown away.

## 5. Google login design

- Library: django-allauth, Google provider. Scopes: `openid`, `email`, `profile` only.
- Flow:
  1. User clicks "Sign in with Google".
  2. Django receives a verified email and a stable Google ID.
  3. If a pending `Invitation` exists for that email, the user joins that team with the invited role.
  4. If not, sign-in is rejected with a clear message. The first owner is created with the `createfirstowner` management command.
- Only verified emails are accepted. Optionally restrict to allowed email domains per Organization.
- Separate Google OAuth clients for dev and prod. Secrets in `.env` locally, Azure Key Vault in production.
- Dev redirect URI: `http://localhost:8000/accounts/google/login/callback/`
- A Microsoft provider can be added later without changing the user model.

## 6. Data model

All tenant-owned tables inherit `TeamOwnedModel` (a `team` foreign key and a `.for_team(team)` manager).

### Tenancy and access
| Model | Key fields |
|---|---|
| Organization | name, allowed_email_domains |
| Team | organization, name |
| Membership | user, team, role (owner, lead, member, viewer) |
| Invitation | team, email, role, token, expires_at, accepted_at |

### People and capacity
| Model | Key fields |
|---|---|
| Person | team, optional user link, name, email, title, weekly_hours, is_active |
| Skill / PersonSkill | person, skill, level |
| Allocation | person, project, percent, start, end |
| Leave | person, start, end, type |
| Holiday | team, date, name |

### Projects
| Model | Key fields |
|---|---|
| Project | team, name, key, status, priority, start, target_date, owner, archived |
| Milestone | project, name, due_date, status, completed_at |
| Dependency | from and to (project or milestone), type, status |
| ProjectShare | project, shared_with_team, access_level (read-only or edit) |

### Work tracking
| Model | Key fields |
|---|---|
| WorkItem | project, source, external_id, type, title, assignee, estimate, current_status, created_src, started_at, done_at, is_blocked, blocked_reason, milestone, parent |
| WorkItemTransition | work_item, from_status, to_status, changed_at, changed_by |
| ProjectTransition | project, from_status, to_status, changed_at, changed_by |
| Sprint | project, name, start, end |
| DailySnapshot | project, date, total_scope, done, open, blocked |
| ImportJob | source (csv, jira, ado), status, rows_ok, rows_failed, errors |
| IntegrationConnection | team, type, base_url, encrypted credentials, last_sync (later) |

### Forecasting
| Model | Key fields |
|---|---|
| ForecastRun | project, run_at, method, inputs (JSON), p50, p70, p85, p95 dates, probability_of_meeting_target |
| Scenario / ScenarioResult | project, name, adjustments (JSON), resulting dates |

Every forecast run is stored so you can show how the forecast moved over time.

### Risk and early warning
| Model | Key fields |
|---|---|
| RiskCategory | resource, technology, scope, dependency, quality, estimation, stakeholder, release, closure, people |
| RiskRule | team, code, category, parameters (JSON), severity, enabled |
| Alert | project, rule, triggered_at, severity, message, evidence (JSON), status (open, acknowledged, snoozed, resolved) |
| Risk (register) | project, title, category, probability, impact, score, owner, mitigation, status |
| HealthSnapshot | project, date, score, status, reasons (JSON) |

### To-dos, reminders, notifications
| Model | Key fields |
|---|---|
| Todo | team, title, description, due, priority, status, assignee, created_by, linked object, recurrence_rule, source_alert |
| Reminder | todo, remind_at, channel, status, snoozed_until, sent_at |
| NotificationPreference | user, channels, digest_time, quiet_hours |
| Notification | user, kind, payload, read_at |

Audit: `django-simple-history` on Project, Milestone, Allocation, Risk, Todo and RiskRule.

## 7. UI design

Layout: left sidebar, top bar (team switcher, search, notification bell), main content area. Server-rendered with HTMX and Bootstrap 5.

| Area | Screen contents |
|---|---|
| Login | Single "Sign in with Google" button |
| Portfolio dashboard | One card per project (status, forecast vs target, top 2 risks, next milestone); alerts feed; portfolio capacity strip |
| Project overview | Header with status and forecast date, burn-up chart, milestone timeline, open alerts, throughput, cycle time, blocked items |
| Forecast | Probability-by-date chart, P50 to P95 table, what-if panel, forecast history trend |
| Work | Filterable item list, aging and blocked items, import controls |
| Team load | Person-by-week heatmap of allocation vs capacity, leave overlay, single-person dependency warnings |
| Risks and alerts | Alert inbox (acknowledge, snooze, convert to to-do), risk register with probability-impact matrix |
| To-dos | My to-dos, delegated, overdue, recurring, reminder picker |
| Reports | Weekly status summary preview with copy and export |
| Settings | Members and invites, roles, rule thresholds, notification preferences |

Accessibility: status is always shown as a text label plus an icon, never colour alone.

## 8. Tooling and VS Code setup

| Item | Choice |
|---|---|
| Python | 3.12 or newer |
| Packages | `venv` + `pip` (or `uv`) |
| Containers | Docker Desktop with docker-compose |
| VCS | Git with a GitHub repo from day one |

VS Code extensions: Python, Pylance, Django (Baptiste Darthenay), Ruff, Docker, SQLTools with PostgreSQL driver, GitLens, EditorConfig, REST Client (optional).

## 9. Repository layout

```
delivery-tool/
├── .vscode/              # settings.json, launch.json (Django debug), extensions.json
├── config/
│   ├── settings/
│   │   ├── base.py
│   │   ├── dev.py
│   │   └── prod.py
│   ├── urls.py
│   └── celery.py
├── apps/
│   ├── accounts/         # custom User, Google login hooks, invitations
│   ├── tenancy/          # Organization, Team, Membership, scoping base classes
│   ├── people/           # Person, Skill, Allocation, Leave, Holiday
│   ├── projects/         # Project, Milestone, Dependency, ProjectShare
│   ├── work/             # WorkItem, transitions, snapshots, CSV import
│   ├── forecasting/      # services/ (pure Python), ForecastRun, Scenario
│   ├── risks/            # RiskRule, Alert, Risk, HealthSnapshot, rule engine
│   ├── todos/            # Todo, Reminder, recurrence
│   ├── notifications/    # Notification, preferences, channels, digests
│   └── reports/          # dashboards, weekly summary, exports
├── templates/            # base.html, partials/, one folder per app
├── static/
├── tests/
├── requirements/         # base.txt, dev.txt, prod.txt
├── docs/                 # this file, decisions.md
├── docker-compose.yml    # postgres, redis (later: web, worker)
├── Dockerfile
├── .env.example
├── pyproject.toml        # ruff + pytest config
└── README.md
```

## 10. Rules to follow before writing any model

1. Custom User model from day one (`AUTH_USER_MODEL`). Changing it later is very painful.
2. Tenant scoping base class: abstract `TeamOwnedModel` with a `team` foreign key and `.for_team(team)`. A test asserts no query leaks across teams.
3. Current team in the request: middleware sets `request.team` from the session; the team switcher changes it. Every view filters by it.
4. Business logic outside views, in `services/` as plain Python functions (easy to unit test and reuse from Celery).
5. Status transitions are written in one place: a single service function changes a work item's status and writes the `WorkItemTransition` row in the same database transaction. Nothing else updates status directly.
6. Timestamps in UTC (`USE_TZ=True`), displayed in the user's time zone.
7. Secrets in environment variables (`.env` locally, Azure Key Vault in prod). Nothing is committed.

## 11. Implementation phases

Each phase ends with working UI and tests, merged to `main` through a pull request.

### Phase 0: Environment and skeleton (1 to 2 days)
- Create repo, virtualenv, Django project, `config/settings` split.
- docker-compose with Postgres and Redis. `.env.example`.
- Ruff, pytest and pre-commit configured. VS Code debug config for Django.
- Base template with Bootstrap 5, sidebar and top-bar shell, HTMX loaded.
- Done when: `runserver` shows the empty layout, `pytest` passes, and a breakpoint in a view works from VS Code.

### Phase 1: Foundation (about 1 week)
- `accounts` and `tenancy` apps, custom User.
- Google login with django-allauth, local signup disabled.
- Invite-only logic and `createfirstowner` management command.
- Team switcher, membership roles, role-checking decorator or mixin.
- Settings screens for members and invites.
- Done when: you can sign in with Google, invite a second Google account, and that user sees only their own team. Tests prove tenant isolation.

### Phase 2: Projects and people (about 1 week)
- Models: Project, Milestone, Person, Skill, Allocation, Leave, Holiday, plus simple-history.
- CRUD screens with HTMX modals or inline editing and a filtered list.
- Capacity service: net weekly hours per person (allocation, leave, holidays).
- Done when: you can model your real team and projects, and a person over 100% is shown as over-allocated.

### Phase 3: Work tracking and CSV import (1 to 1.5 weeks)
- WorkItem, WorkItemTransition, Sprint, DailySnapshot, ImportJob.
- CSV import with column mapping, validation preview, row-level error report, idempotent re-import (match on `external_id`).
- Status-change service (rule 5), nightly snapshot job, project overview with burn-up chart (Plotly).
- Done when: you can import a Jira CSV export, see burn-up and aging items, and re-import without duplicates.

### Phase 4: Forecasting (about 1.5 weeks)
- Pure-Python `forecasting/services`: throughput series, cycle-time percentiles, Monte Carlo simulation (resample weekly throughput N times, find completion dates for P50, P70, P85, P95).
- `ForecastRun` stored on every run, forecast screen with probability-by-date chart, what-if panel, forecast history trend.
- Unit tests with fixed random seeds for reproducibility.
- Done when: the tool gives dates like "P85: 5 Jan" for a project, and the what-if "add one person" changes the result.

### Phase 5: Risk engine (about 1.5 weeks)
- RiskRule, Alert, Risk, HealthSnapshot.
- Rule engine: each rule is a small function `(project, params) -> list[Alert]`, registered in a dictionary. Start with seven rules: forecast later than target, scope growth, aging tickets, over-allocation, milestone at risk, bug inflow above closure, stale blocked items.
- Alert inbox (acknowledge, snooze, resolve), risk register with probability-impact matrix, project health score with reasons.
- Done when: a seeded test project triggers each rule exactly once, and the dashboard shows health with reasons.

### Phase 6: To-dos and reminders (about 1 week)
- Todo, Reminder, recurrence, "convert alert to to-do".
- Celery beat job every minute for due reminders, plus a daily digest.
- In-app notifications, then email, then Teams and Slack webhooks.
- Done when: a reminder set for two minutes from now arrives, snoozing works, and a recurring weekly to-do regenerates.

### Phase 7: Dashboards and reports (about 1 week)
- Portfolio dashboard, team-load heatmap, weekly status summary with copy and PDF export.
- Cross-team sharing through `ProjectShare` (read-only first).
- Done when: one screen shows all projects with forecast vs target, and a status email can be generated in one click.

### Phase 8: Production hardening and deployment (1 to 1.5 weeks)
- Production settings (`DEBUG=False`, secure cookies, HSTS, allowed hosts), gunicorn and WhiteNoise, Sentry.
- Dockerfile, GitHub Actions (lint, test, build), deploy to Azure Container Apps with Azure Database for PostgreSQL and Key Vault.
- Backups, health-check endpoint, structured logging.
- Done when: the app is live on a real domain, Google login works with prod credentials, and a deploy is a single merge to `main`.

### Later
- Jira and Azure DevOps API sync, LLM summary layer (FR28 to FR30), optional Angular screen for a drag-and-drop timeline.

## 12. Working habits

- Branching: short-lived feature branches (for example `feat/forecast-montecarlo`) merged by pull request.
- Test services first: forecasting and rules are the product, so they get the most tests. Views get lighter tests.
- Seed data: a `seed_demo` management command creates a fake team, projects, people and 6 months of ticket history, so dashboards and rules can be seen working during development.
- Migrations: commit them, and never edit one that has been applied.
- Docs: keep `README.md` and `docs/decisions.md` (one line per design decision) up to date.

## 13. Setup needed outside the code

1. A GitHub repository.
2. A Google Cloud project with an OAuth consent screen and OAuth client (dev and prod).
3. Docker Desktop installed.
4. Later: an Azure subscription, a domain name, and an email service (for example Azure Communication Services or SendGrid).

## 14. Open items

- Confirm the exact current Django LTS version before Phase 0.
- Decide the first email provider for reminders and digests.
- Decide the first set of default risk-rule thresholds (for example aging above P85, blocked for more than 3 days, scope growth above 10% per sprint).
