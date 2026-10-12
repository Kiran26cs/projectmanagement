# Design decisions

- Django 5.2 LTS (supported to Apr 2028); move to 6.2 LTS when released.
- Python 3.12 for local dev and production.
- Settings split: base / dev / prod / test (`config.settings.*`).
- Flat repo root (no `delivery-tool/` wrapper); design doc lives in `docs/`.
- HTMX and Bootstrap load from pinned CDN versions for now; vendor them before production.
- Local Postgres container maps to host port 5433 because 5432 is taken by another Postgres on the dev machine.
- No git repo yet; run `git init` and connect GitHub before Phase 1 (design says PRs per phase).
- Custom User (`accounts.User`): email is the identity, no username, no passwords. Admin password login is off (ModelBackend removed); staff use Google too.
- Invite-only enforced in `SocialAccountAdapter`: a new Google user is admitted only with an open, unexpired invitation for a *verified* email whose organization allows the domain. Existing users (e.g. from `createfirstowner`) are connected by verified email.
- Roles: viewer < member < lead < owner. Lead can invite member/viewer; only owner invites owners, changes roles, removes members. A team always keeps at least one owner.
- `request.team` comes from the session but is only trusted if the user has a membership there. Every tenant model must extend `TeamOwnedModel` and be queried with `.for_team(request.team)`.
- 422 responses are swapped by HTMX so validation errors show inline.
- Phase 2 write access (projects, people, allocations, leave, holidays, milestones) needs the lead role; viewers and members read only.
- Modal CRUD pattern: `tenancy.crud.modal_form` renders a form into the shared `#modal-content`; success returns `204 + HX-Refresh` so the page reloads with fresh data. `TeamModelForm` stamps the team and limits every foreign key to that team, so foreign ids fail validation.
- Capacity rules (`people/services/capacity.py`): working day = Mon-Fri minus team holidays; daily hours = weekly_hours/5; leave reduces net but not nominal hours; over-allocation = peak daily sum of active allocation percents above 100, and planned hours are scaled down proportionally so they never exceed net hours.
- Project owner is a User (team member); allocation targets a Person. Projects are archived, never deleted.
- Change history (simple-history) is on Project, Milestone and Allocation.
