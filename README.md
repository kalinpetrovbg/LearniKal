# LearniKal API

[Question quality roadmap](ROADMAP.md) / [Pilot review results](docs/pilot-review.md)

LearniKal is a FastAPI service for learning sessions. It stores users, learning topics and subtopics, per-user topic subscriptions, typed instructions, and scored answers in PostgreSQL.

**Answer policy** Every learner task must be answerable in plain language.
Learners may read supplied examples and predict outcomes. Never require them
to produce, modify, run or submit code, commands, queries, tests or pseudocode.
A correct explanation can earn full credit without any programming syntax.

The production service runs on AWS EC2. Nginx terminates HTTPS and proxies the API to Uvicorn on `127.0.0.1:8000`; PostgreSQL runs locally on the same EC2 instance. A push to the `main` branch deploys the current code automatically through GitHub Actions.

## Browser portal (beta)

Open [LearniKal.com](https://learnikal.com/) for the public home page, registration and login. The personal dashboard lives at /app; /dashboard remains the existing trusted API route.

The browser uses separate same-origin /web/register, /web/login, /web/session and /web/logout routes. Passwords use the existing Argon2id hasher; registration requires at least 12 characters. Sessions are opaque random tokens stored only as SHA-256 digests in PostgreSQL, expire after 12 hours, are revoked on logout and invalidated by a profile update. HTTPS cookies are Secure, HttpOnly and SameSite=Strict. Browser mutations require an exact Origin and JSON body, and authentication attempts are rate-limited in PostgreSQL. No API key is sent to the browser. The browser dashboard uses only the authenticated user ID.

This beta supports account creation, sign-in, a personal dashboard, topic selection and recorded progress. GET /web/learning returns the authenticated user's active catalog, subscription state, all-time rating aggregates and 20 most recent rated answers. POST /web/topics/{topic_id} accepts only a boolean subscribed field and adds or removes the current user's subscription without deleting answer history. Browser learning sessions reuse QuestionSelectionService and the existing ratings table. Email ownership verification and password recovery require configured SMTP delivery; see Account email verification and password recovery below. Email addresses must not be trusted as verified identities. Public sign-up is rate-limited; review abuse protection and verification before promoting the service broadly.

Deployment runs the dedicated idempotent deploy/migrate-web-auth.py migration to create web_sessions and web_auth_limits. No new secret is required. LEARNIKAL_WEB_ORIGIN defaults to https://learnikal.com; for local HTTP development set it explicitly to http://localhost:8000 (use that exact URL). The dependency-free HTML/CSS/JavaScript frontend is served by FastAPI, so EC2 needs no Node.js build step.

Browser tests: python -m unittest discover -s tests -p test_web.py. The optional test_web_postgres.py suite uses LEARNIKAL_TEST_DATABASE_URL to exercise actual PostgreSQL storage in an isolated random schema. GitHub Actions supplies a disposable PostgreSQL 16 service.

### Browser learning and optional AI evaluation

The deployed portal selects only approved English revisions from subscribed
active topics. It pins the revision on each attempt. A newer approval changes
future practice and review. Retirement invalidates the retired question.
The machine API's legacy questions are separate from this pool. A fresh
installation requires the portal migration. No pilot data is seeded.

Learners can report a problem once per attempt using
`POST /web/lesson/{attempt_id}/report`. The server stores a reason category
and an attempt reference. The admin dashboard shows coverage, starter counts
and reports. Administrators may reject drafts or retire approved revisions
with a recorded reason. These controls cannot approve a draft.

Start Learning uses POST /web/lesson/start to resume or create a session-owned question attempt. POST /web/lesson/{attempt_id}/skip skips without scoring; POST /web/lesson/{attempt_id}/evaluate accepts only the answer text. Attempt ownership, active catalog membership and question fingerprints are checked server-side. Evaluation reserves a short lease before calling the provider, then saves numeric ratings and the completed attempt in one database transaction. A completed retry returns the saved ratings without another provider call. If a provider call times out, a later retry can issue another provider request; the database still prevents duplicate scores for the same attempt. No answer text or feedback is persisted by LearniKal. Provider retention policies apply separately.

Practice mode is available by default. To enable **billable** automatic evaluation, configure these in the existing protected EC2 environment file, never in GitHub or browser code:

- LEARNIKAL_AI_ENABLED=true
- LEARNIKAL_OPENAI_API_KEY (a dedicated restricted project key)
- LEARNIKAL_AI_MODEL (a Responses API model supporting strict structured outputs)

Restart learnikal after editing its environment. LearniKal imposes no daily or per-question AI request-count quotas. Provider rate limits, available credit and configured spending limits still apply. The previous quota table and tutor call counter are retained for migration compatibility but no longer used for enforcement. The integration uses the Responses API with store=false and validated structured ratings. AI scores are provisional; independence cannot establish whether a learner used outside assistance. Before enabling for public users, review privacy disclosure, provider retention, abuse prevention and model calibration. The current version sends only the question, difficulty and submitted text. Browser feedback is shown once and is not retained.

## API documentation

FastAPI provides interactive API documentation at:

- `/docs` — Swagger UI
- `/redoc` — ReDoc
- `/openapi.json` — OpenAPI schema

## Authentication and configuration

The existing machine API endpoints except `GET /health` require an `X-API-Key` request header. Public portal pages and the separate `/web/*` browser routes use the browser authentication model above.

The service reads these environment variables:

- `LEARNIKAL_API_KEY` — shared API key required by protected routes.
- `LEARNIKAL_DATABASE_URL` — PostgreSQL connection string.
- `LEARNIKAL_USERNAME` — default learning user used by `/start`, `/questions/next`, and answer reads; defaults to `kalin`.

Production values are stored in `/etc/learnikal/learnikal.env` on EC2 and must not be committed to the repository.

## Endpoints

### Health and learning context

- `GET /health` checks the PostgreSQL connection.
- `GET /start?username=kalin` returns the username and active topic subscriptions for that user. The query parameter is optional and falls back to `LEARNIKAL_USERNAME`. It does not choose a question; clients call `POST /questions/next?username=kalin` afterwards.
- `GET /dashboard?username=kalin` returns the user's ID and name, plus active subscribed topics with answer counts and average score, independence, clarity, and completeness. Topics without answers have count `0` and `null` averages. It excludes unsubscribed topics and does not return answer text.

The response has `username` and `subscriptions`; each subscription contains `topic_id` and `topic_name`. It does not include a subtopic count, topic progress, or the shared instruction and knowledge texts. Use `/instructions/list` when those texts are needed. The `knowledge` instruction currently contains historical notes about the original learner and must not be treated as Martin's profile.

If the supplied username does not exist, the endpoint returns `404` with `{"detail": "Username not found"}`.

### Answers

- `POST /answers` records an evaluated answer.
- `GET /answers/list` lists answers for the configured learning user. Results can be filtered by `topic_id` and `subtopic_id` and paginated with `limit` and `cursor`.
- `GET /answers/{answer_id}` returns one answer belonging to the configured learning user.

An answer records its topic and optional subtopic and question, plus score, difficulty, independence, clarity, and completeness values. Supplying an existing answer `id` with identical data is treated as an idempotent retry; different data returns `409 Conflict`.

### Topics and subtopics

- `POST /topics`
- `GET /topics/list`
- `PATCH /topics/{topic_id}`
- `DELETE /topics/{topic_id}`
- `POST /subtopics`
- `GET /subtopics/list`
- `PATCH /subtopics/{subtopic_id}`
- `DELETE /subtopics/{subtopic_id}`

Topic and subtopic slugs are normalized to lowercase. Topics that already have answers cannot be deleted and should be disabled with `is_active: false` instead.

The curated [subtopic catalog](docs/subtopics-catalog.md) contains 715 entries: 55 for each of the 13 topics, including the 21 existing subtopics. The canonical [CSV](docs/subtopics-catalog.csv) can be validated without a database:

```sh
python deploy/import-subtopics-catalog.py --validate
```

The importer previews changes by default and inserts missing entries only with `--apply`. It preserves existing IDs, names and active flags and stops on conflicting mappings. This catalog import is manual and is not part of the deployment workflow. See the catalog guide for EC2 commands.

The flow from `/start` through random question selection, generation and evaluation is documented in [Learning flow proposal](docs/learning-flow-proposal.md). The initial random topic/subtopic selection is implemented; question generation and evaluation remain future work.

### Questions

- `POST /questions`
- `POST /questions/next`
- `POST /questions/{question_id}/response`
- `GET /questions/list`
- `PATCH /questions/{question_id}`
- `DELETE /questions/{question_id}`

Each question belongs to a topic and one of that topic's subtopics, has a difficulty from 1 to 5, and can be enabled or disabled with `is_active`. The list endpoint can filter by `topic_id`, `subtopic_id`, and `is_active`. Question text must be unique within a subtopic, ignoring letter case.

`POST /questions/next?username=kalin` selects one of that user's subscribed active topics with an eligible active question uniformly, then one of its eligible subtopics uniformly. Until the user has rated 10 distinct active questions in a topic, eligible difficulty is `2`. After that, the latest rating for each distinct question contributes to that topic's average score. The allowed difficulty range is `max(1, floor(average_score - 1))` through `min(5, floor(average_score + 1))`; for example, `3.1` allows levels 2–4 and `4.5` allows 3–5. Historical ratings linked to inactive questions do not count toward this threshold. The endpoint chooses uniformly among available levels within the range. It considers only subtopics with unanswered eligible questions while any remain; after the bank is exhausted it picks the least recently answered question within the selected subtopic and difficulty. The username is optional and falls back to `LEARNIKAL_USERNAME`. It returns `question_id`, `text`, topic/subtopic IDs and names, and the selected difficulty. It returns `409 Conflict` when no eligible question exists at the allowed difficulty, or `404` when the username does not exist. It does not generate questions at request time.

The old bank and its generators have been removed. The [question quality roadmap](ROADMAP.md) defines the English pilot and review process. An empty catalog returns HTTP 409. Deployments do not import historical questions. A new approved question must be active and eligible for the learner's subscriptions and difficulty before practice can resume.

Answers can reference a question with `question_id`. When the question is valid and `subtopic_id` is omitted from the answer, the API takes the subtopic from the question. Deleting a question keeps its historical answers and clears their `question_id` reference.

For the initial learning flow, the learner submits `{"text":"..."}` to `POST /questions/{question_id}/response?username=martin`. The endpoint checks the active question and topic subscription, then returns `review_text` to copy into this Codex chat. It does not persist the response or ratings. Codex reviews the pasted answer here and determines all numeric ratings; only those ratings are sent to the existing `POST /answers` endpoint with the selected `question_id` and Martin's `user_id`. Automatic evaluation inside the API is not part of this version.

### Users

- `POST /users`
- `GET /users/list`
- `PATCH /users/{user_id}`
- `DELETE /users/{user_id}`
- `PUT /users/{user_id}/subscriptions/{topic_id}` — subscribe to an active topic; safe to repeat.
- `DELETE /users/{user_id}/subscriptions/{topic_id}` — unsubscribe; historical answers remain.

New users start with no topic subscriptions. The deployment migration seeds the configured learning user's current active topics once, preserving existing behavior. Later deployments do not restore removed subscriptions.

Passwords are hashed with Argon2id and are never returned by the API. The trusted user administration API uses the shared API key. The separate browser login endpoint is `POST /web/login`.

### Study instructions

- `POST /instructions`
- `GET /instructions/list` (filter by type, for example `?type=knowledge` or `?type=history`)
- `PATCH /instructions/{instruction_id}`
- `DELETE /instructions/{instruction_id}`

Instruction types hold behavior, learning plan, knowledge summary, handoff, history, and design-pattern notes. `/start` does not return these texts.

## Local development

Create and activate a virtual environment, then install the development requirements:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

Set the required environment variables and start the API:

```powershell
$env:LEARNIKAL_DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5432/learnikal"
$env:LEARNIKAL_API_KEY = "your-local-api-key"
$env:LEARNIKAL_USERNAME = "kalin"
uvicorn main:app --reload
```

The local API is available at `http://127.0.0.1:8000`, with Swagger UI at `http://127.0.0.1:8000/docs`.

Run the unit tests with:

```powershell
python -m unittest discover -s tests
```

The API tests use an in-memory fake store. PostgreSQL connectivity and production migrations require separate integration checks.

## Database

[`schema.sql`](schema.sql) describes the base PostgreSQL schema. Run `deploy/migrate-web-auth.py` after installing the base schema to install authentication, content revisions and the English lesson pool. The reset detaches historical attempts and answers from removed questions and closes unfinished attempts without scoring. Historical grades remain visible. Review and adaptive difficulty use only linked active questions.

## Deployment

The workflow in [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) runs on every push to `main` and can also be started manually. It connects to EC2 over SSH and:

1. Fast-forwards `/opt/learnikal` to the latest `main` commit.
2. Installs the current Python requirements.
3. Runs the topic, subtopic, instruction, answer, and question migrations.
4. Restarts the `learnikal` systemd service.
5. Checks `http://127.0.0.1:8000/health` and prints recent service logs if the check fails.

Because `main` deploys automatically, changes should be tested before they are pushed or merged into that branch.


### Learning experience

The portal offers light and dark themes and an English or Bulgarian interface. All lessons, hints, explanations and grading feedback are in English. Older clients may send a language preference but it does not change the lesson. Per-account daily goals (1–10), 14-day activity (UTC), topic score charts and recommendations use actual answer records. Review mode repeats subscribed active questions whose latest score is 0–2, without changing the existing adaptive selector. An unfinished attempt resumes first.

The AI tutor offers hints and follow-up questions before grading; after grading it can explain with examples, and offer a fixed reflection question in English. Chat and exercise text are temporary browser memory; no text is saved by LearniKal. Pre-grade hints and follow-ups lower the maximum independence rating to 3. Tutor and evaluation requests have no application-level request-count quota. Existing per-attempt concurrency protection prevents overlapping operations on the same question. The model cannot verify actual outside assistance. The tutor uses the existing configured model and key, not another provider.


### Account email verification and password recovery

Recovery requires prior verification of the account email. Existing accounts are not implicitly verified. Signed-in users can request a verification link; verified email owners can request a password reset from the login screen. Verification links expire after 60 minutes and reset links after 15 minutes; only SHA-256 token digests are retained. The reset is atomic, single-use, and revokes existing browser sessions. Requests are origin-checked and rate-limited; reset requests do not reveal account existence or verification status. Email links carry tokens in URL fragments, not request paths.

Email delivery is intentionally disabled until the operator configures a trusted transactional SMTP service in the protected EC2 environment file:

- LEARNIKAL_MAIL_ENABLED=true
- LEARNIKAL_SMTP_HOST
- LEARNIKAL_SMTP_PORT=587 (STARTTLS) or 465 (implicit TLS)
- LEARNIKAL_SMTP_FROM (verified sender email)
- LEARNIKAL_SMTP_USER and LEARNIKAL_SMTP_PASSWORD (if authentication required)

Use a sender/domain approved by the provider. Restart the service after configuration and test real delivery and recovery with a disposable account. SMTP delivery errors are logged without message content or tokens. The browser does not claim delivery, only that a link will be sent if eligible. Tests mock email delivery.


### Private administrator and account approval

Browser learning access is deny-by-default. Existing accounts other than the pinned administrator require verified email and explicit approval. Bootstrap the existing administrator once on EC2 as the trusted operator, after the migration, using `sudo -u postgres /opt/learnikal/.venv/bin/python /opt/learnikal/deploy/bootstrap-admin.py --email YOUR_EXISTING_EMAIL`. The singleton administrator is tied to a database ID and normalized email, cannot be changed through the portal, and is not inferred from a registration. No administrator exists until the operator bootstraps one.

The private /admin page uses the browser session, server-side role checks and origin validation for all changes. Approve/block accounts, manage catalog records, create/edit/delete ordinary users (password changes use email recovery), manage subscriptions and view/add ratings. Deleting users also deletes their answers; catalog deletion may affect related records. Admin audit rows record authorized attempts, not guaranteed success. Public Swagger, ReDoc and OpenAPI endpoints are disabled; the trusted machine API still requires its separate secret key, which is not sent to the browser. Account approval is applied to browser endpoints, not privileged machine-key operations.

Registration notices are queued durably even if SMTP is unavailable. Each new registration attempts delivery to the pinned administrator's address after the transaction commits; an administrator can retry unsent notices after SMTP configuration. Failed notices are eligible again after a five-minute lease. No real mail delivery is possible until SMTP is configured. The account flow does not claim delivery, and the notice contains only account ID and a link to the authenticated dashboard.

Production deployment no longer replays historical catalog migrations and CSV imports. This preserves manual changes, deactivations and deletions. Fresh database provisioning still requires the baseline schema and intentional catalog seeding; future schema migrations must be added explicitly to the deployment workflow.

The authenticated /profile page displays account details and email verification status separately from learning. Password changes require the current password, same-origin session authorization and a rate limit; successful changes revoke every session and outstanding recovery token. Technical SMTP status appears only in administration. Language, theme and sign-out controls remain in the top navigation. Self-service changes to the account email/username and two-factor authentication are not included in this release.
