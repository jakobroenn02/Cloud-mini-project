# Cloud-mini-project
This repository contains for source code for Group 2 cloud compute mini project.

Make sure you install all the dependencies in requirements.txt by running:   *pip3 install -r requirements.txt*
Check you have the correct version of django by running:                     *python -m django --version*
The result should be: *Django==6.1.2*

App idea: Disruption alert system.
App name: Disruption pal.


User logs in, and is presented with a dashboard where the user can type in their location and destination. 
The app will monitor road and public transport routes for disruptions. 
If a disruption happens on the users route, the user is alerted. 

and maybe serve the user a alternative route if possible




## Team responsibilities

| Area | Owner |
|---|---|
| Core backend: TfL integration, saved journeys, REST API, disruption matching | Can |
| Accounts: login, signup, authentication | Efe |
| Dashboard and its integration with the REST API | Mimu |
| Cloud database: GCP PostgreSQL and database roles | Kiran |
| Frontend/backend support now; later deployment, HTTPS and scaling | Jakob |
| Periodic monitoring and alerts | Not assigned yet |

## Running locally

All commands run from the repository root unless stated otherwise. Python 3.12+ and Django 6.1.2 (pinned in `requirements.txt`).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd src
python manage.py migrate
python manage.py createsuperuser        # or sign up at /cloud/signup/
python manage.py runserver
```

Open http://127.0.0.1:8000/ (redirects to `/cloud/dashboard/`). The database defaults to `src/db.sqlite3`; set `DB_ENGINE` to anything other than `sqlite` to use the PostgreSQL settings in `src/Project/settings.py`.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | insecure dev key | Signs sessions, CSRF tokens **and journey selection tokens**. Every deployed instance must use the same value. |
| `DJANGO_DEBUG` | `1` | Set `0` in deployment. With debug off, `DJANGO_SECRET_KEY` is required and the app trusts `X-Forwarded-Proto` from the load balancer. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Comma-separated host names the app answers to. Probes to `/healthz` skip this check. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | Comma-separated origins such as `https://example.com`, only needed for cross-origin form posts. |
| `DJANGO_HTTPS` | `0` | Set `1` once served over HTTPS: secure-only session/CSRF cookies and HSTS (`DJANGO_HSTS_SECONDS`, default 3600). |
| `DB_ENGINE` | `sqlite` | Anything else switches to PostgreSQL (configured by Kiran, the database owner). |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `127.0.0.1` / `5432` / `disruptionpal` / empty / empty | PostgreSQL connection. On GKE the Cloud SQL Auth Proxy listens on `127.0.0.1:5432` inside each pod. An empty password falls back to `~/.pgpass`. |
| `TFL_APP_KEY` | empty | Optional TfL Unified API key, sent as the `app_key` query parameter. Never commit it. |
| `TFL_BASE_URL` | `https://api.tfl.gov.uk` | TfL API base URL. |
| `TFL_TIMEOUT_SECONDS` | `8` | Timeout for each outbound TfL request. |
| `TFL_STATUS_CACHE_SECONDS` | `30` | How long one instance reuses a TfL line-status answer. |
| `JOURNEY_SELECTION_MAX_AGE_SECONDS` | `3600` | How long a search result can still be saved. |

TfL access: the API answered without a key when tested (25 Nov 2026). The TfL API portal FAQ documents a free "500 Requests per min" product for registered keys; it does not publish an anonymous limit or the over-limit response, so the client handles HTTP 429 and `Retry-After` defensively.

## Core backend: journeys REST API (Can)

### Architecture

```
browser/dashboard --(session cookie + CSRF)--> Django /cloud/api/...   (our REST API)
                                                   |
                         cloudProject/tfl.py  ---- HTTPS ---->  api.tfl.gov.uk (external REST service)
                                                   |
                         SavedJourney + JourneyLeg tables (SQLite locally, PostgreSQL in the cloud)
```

| File | Purpose |
|---|---|
| `src/cloudProject/tfl.py` | The only code that calls TfL. Bounded timeouts, no retry loops, 429/`Retry-After` cooldown, `app_key` never logged. |
| `src/cloudProject/journeys.py` | Turns TfL itineraries into selectable options, signs/validates selection tokens, saves and replaces routes atomically, JSON serialisation. |
| `src/cloudProject/disruptions.py` | `check_journey_status(journey)`: the route-specific disruption matcher reused by the API and by monitoring. |
| `src/cloudProject/api_views.py` | JSON endpoints, status codes, authentication and ownership checks. |
| `src/cloudProject/models.py` | `SavedJourney` (owned by `settings.AUTH_USER_MODEL`) and ordered `JourneyLeg` rows. |
| `src/cloudProject/tfl_fixtures.py` | Representative TfL payloads (fixtures) for tests and the fixture demo. |
| `src/cloudProject/management/commands/demo_disruption_fixture.py` | `python manage.py demo_disruption_fixture`: fixture-only demo of the matching rules. |
| `src/cloudProject/tests/` | 45 automated tests; none needs network access. |

The client-facing REST API (our resources under `/cloud/api/`) is separate from the outbound TfL request. Saved journeys live in the shared database, so any instance behind a load balancer can serve them, and every saved journey has a stable URI `/cloud/api/journeys/{id}/`. Live status is time-sensitive, so it is a separate sub-resource.

### Endpoints

Base URL locally: `http://127.0.0.1:8000`. All bodies are JSON.

| Method & path | Auth | Success | Purpose |
|---|---|---|---|
| `GET /cloud/api/health/` | none | 200 | DB check + instance hostname. No TfL call: use it for load balancer health checks and load tests. |
| `GET /cloud/api/csrf/` | none | 200 | Sets the `csrftoken` cookie and returns `{"csrfToken": ...}`. |
| `GET /cloud/api/journey-options/?from=…&to=…` | login | 200 options, 300 needs refinement | Live TfL Journey Planner search. Optional `date=YYYYMMDD`, `time=HHMM`, `timeIs=departing\|arriving`. |
| `GET /cloud/api/journeys/` | login | 200 | List the current user's saved journeys. |
| `POST /cloud/api/journeys/` | login + CSRF | 201 + `Location` | Save the selected option: `{"selection": "<token>", "name": "optional"}`. |
| `GET /cloud/api/journeys/{id}/` | login, owner | 200 | Retrieve one journey with legs and its latest stored status. |
| `PATCH /cloud/api/journeys/{id}/` | login + CSRF, owner | 200 | Rename (`{"name": ...}`) and/or change route (`{"selection": "<new token>"}`, replaces legs atomically). |
| `DELETE /cloud/api/journeys/{id}/` | login + CSRF, owner | 204, empty body | Delete the journey; its legs are deleted by cascade. |
| `GET /cloud/api/journeys/{id}/status/` | login, owner | 200 | Live TfL disruption check for this route; also stored as `latest_status`. |

Errors are always JSON: `{"error": {"code": "...", "message": "...", "fields": {...}}}`.

| Status | When |
|---|---|
| 400 | Missing/invalid input (`invalid_input`), unknown location (`location_not_found`), bad or expired selection token (`invalid_selection`, `selection_expired`), unsupported field such as `owner`. |
| 401 | Not logged in (`not_authenticated`). JSON, never an HTML login redirect. |
| 403 | CSRF check failed (`csrf_failed`). JSON for `/cloud/api/` paths. |
| 404 | Journey does not exist **or belongs to another user** (`not_found`); TfL found no journey (`no_journey_found`). |
| 405 | Wrong method; `Allow` header lists the valid ones. |
| 502 | TfL unreachable, unexpected HTTP status or malformed body. |
| 503 | TfL rate limit (`Retry-After` passed through), or a status check where no line could be verified. |
| 504 | TfL timed out. |

### Authentication, ownership and CSRF

* Sessions from Django's auth (`/cloud/login/`, `/cloud/signup/`); passwords are PBKDF2 hashes from `django.contrib.auth`.
* The owner is always `request.user`. Clients cannot send an owner; an `owner` field is rejected with 400.
* Every journey query is filtered by `owner=request.user`, so another user's id answers 404 for GET, PATCH, DELETE and status, the same as a non-existent id. No TfL call is made for someone else's journey.
* Search also requires login, matching the dashboard's rule that logged-out users must sign in before monitoring.
* POST/PATCH/DELETE need the `X-CSRFToken` header set to the current `csrftoken` cookie. **Django rotates the token at login**, so read the cookie again after logging in.

Browser/dashboard JavaScript:

```js
function csrf() { return document.cookie.split("; ").find(c => c.startsWith("csrftoken="))?.split("=")[1]; }
const res = await fetch("/cloud/api/journeys/", {
  method: "POST",
  credentials: "same-origin",
  headers: {"Content-Type": "application/json", "X-CSRFToken": csrf()},
  body: JSON.stringify({selection: option.selection, name: "Morning commute"}),
});
```

### Dashboard flow

1. The user submits `From` (postcode) and `To`. Call `GET /cloud/api/journey-options/?from=E1 4NS&to=SE1 7PB`.
2. `200` returns `options[]`. `300` means a location is ambiguous: show `from.options[]` / `to.options[]` and search again with the chosen `value` as the new `from`/`to`. `400 location_not_found` means a location was not recognised.
3. The user picks one option. Its `selection` string identifies that exact option.
4. `POST /cloud/api/journeys/` with `{"selection": option.selection}` saves exactly that option's legs.
5. List with `GET /cloud/api/journeys/`. Each item has `latest_status` (stored) and `status_url` (live check).
6. Rename with `PATCH`, change route with `PATCH {"selection": ...}`, remove with `DELETE`.

How the selection works: each option's `selection` is the normalised option (legs, line ids, stop ids, times) signed with `SECRET_KEY` (`django.core.signing`). The server checks the signature, the user and the age, then stores those legs without searching again, so the client cannot alter them and choosing option 2 saves option 2.

### Example: search (live TfL response, 25 Nov 2026, trimmed)

`GET /cloud/api/journey-options/?from=E1%204NS&to=SE1%207PB&date=20261126&time=0900` → `200`

```json
{
  "status": "ok", "provider": "tfl", "fetched_at": "2026-11-25T00:57:56+00:00",
  "from": "E1 4NS", "to": "SE1 7PB",
  "options": [{
    "index": 0,
    "summary": "District line to Embankment",
    "duration_minutes": 43,
    "departure_time": "2026-11-26T09:01:00+00:00", "arrival_time": "2026-11-26T09:44:00+00:00",
    "origin_name": "E1 4NS", "destination_name": "SE1 7PB",
    "modes": ["walking", "tube"], "line_ids": ["district"],
    "legs": [
      {"order": 0, "mode": "walking", "summary": "Walk to Stepney Green Station", "line_id": "", "...": "..."},
      {"order": 1, "mode": "tube", "summary": "District line to Embankment", "line_id": "district",
       "line_name": "District", "direction": "Richmond Underground Station",
       "departure_stop_id": "940GZZLUSGN", "departure_stop_name": "Stepney Green Underground Station",
       "arrival_stop_id": "940GZZLUEMB", "arrival_stop_name": "Embankment Underground Station",
       "stop_ids": ["940GZZLUSGN", "9400ZZLUSGN2", "940GZZLUWPL", "..."], "duration_minutes": 17},
      {"order": 2, "mode": "walking", "summary": "Walk to SE1 7PB", "...": "..."}
    ],
    "selection": ".eJytVNFq4zAQ_BWj13NBckxL_XZp0hRal3BOCbS..."
  }]
}
```

Ambiguous destination (live): `GET …?from=E1%204NS&to=Bank` → `300`

```json
{"status": "needs_refinement", "message": "Choose one of the suggested locations and search again.",
 "from": {"query": "E1 4NS", "match_status": "identified", "options": []},
 "to": {"query": "Bank", "match_status": "list", "options": [
   {"value": "1000013", "name": "City of London, Bank", "place_type": "StopPoint", "match_quality": 1000}, "..."]}}
```

### Example: save the selected option (live, trimmed)

```http
POST /cloud/api/journeys/
Content-Type: application/json
X-CSRFToken: <csrftoken cookie>

{"name": "Morning commute", "selection": "<options[0].selection>"}
```

`201 Created`, `Location: /cloud/api/journeys/3/`

```json
{"id": 3, "url": "http://127.0.0.1:8765/cloud/api/journeys/3/",
 "status_url": "http://127.0.0.1:8765/cloud/api/journeys/3/status/",
 "name": "Morning commute",
 "origin": {"query": "E1 4NS", "name": "E1 4NS"}, "destination": {"query": "SE1 7PB", "name": "SE1 7PB"},
 "summary": "District line to Embankment", "duration_minutes": 43,
 "planned_departure": "2026-11-26T09:01:00+00:00", "planned_arrival": "2026-11-26T09:44:00+00:00",
 "modes": ["walking", "tube"], "line_ids": ["district"],
 "legs": [{"order": 1, "mode": "tube", "line_id": "district",
           "departure_stop": {"id": "940GZZLUSGN", "name": "Stepney Green Underground Station"},
           "arrival_stop": {"id": "940GZZLUEMB", "name": "Embankment Underground Station"}, "...": "..."}],
 "latest_status": {"status": "unchecked", "checked_at": null, "detail": null, "note": "..."},
 "created_at": "2026-11-25T00:58:04+00:00", "updated_at": "2026-11-25T00:58:04+00:00"}
```

### Example: status check

Live (`GET /cloud/api/journeys/3/status/`, 25 Nov 2026 00:58, trimmed) → `200`

```json
{"journey_id": 3, "status": "no_relevant_disruption", "is_complete": true,
 "checked_at": "2026-11-25T00:58:04+00:00", "provider": "tfl",
 "source": "TfL Unified API /Line/{ids}/Status?detail=true",
 "lines_checked": ["district"], "lines_unverified": [],
 "legs": [
   {"order": 0, "mode": "walking", "result": "not_applicable", "matches": [], "upcoming": [], "ignored": []},
   {"order": 1, "mode": "tube", "line_id": "district", "result": "no_relevant_disruption",
    "matches": [], "upcoming": [], "ignored": []}],
 "roads": {"checked": false, "reason": "TfL Journey Planner legs do not include TfL road identifiers, ..."},
 "retry_after": null}
```

FIXTURE example (from `tfl_fixtures.JUBILEE_SEGMENT_DISRUPTION`, not live), leg entry for a Jubilee leg Canary Wharf → Waterloo:

```json
{"order": 1, "mode": "tube", "line_id": "jubilee", "result": "disrupted",
 "matches": [{"key": "0082fdb2aff7f144", "line_id": "jubilee", "severity": 3, "severity_description": "Part Suspended",
   "category": "RealTime",
   "reason": "Jubilee Line: No service between Canada Water and Waterloo due to a signal failure at London Bridge.",
   "scope": "segment", "confirmed": true,
   "matched_stops": ["Canada Water Underground Station", "Bermondsey Underground Station",
                     "London Bridge Underground Station", "Southwark Underground Station"],
   "validity_periods": [{"from": "2026-11-25T06:00:00Z", "to": "2026-11-26T01:29:00Z", "is_now": true}]}],
 "upcoming": [], "ignored": []}
```

### Disruption matching rules

`check_journey_status(journey, client=None, save=True)` in `disruptions.py`:

1. Collect the distinct TfL line ids of the saved legs. Walking/cycling legs are `not_applicable`; any other leg without a line id is `unknown` (`missing_identifier`).
2. One request, `/Line/{ids}/Status?detail=true`, covers every line (cached per instance for `TFL_STATUS_CACHE_SECONDS`). If TfL rejects the batch with 404, lines are checked one by one so the others still get a result.
3. For each non-good status (good = severity 10, 18, 19) of a leg's line:
   * not valid now → `upcoming` (shown, does not change the result);
   * `affectedStops` overlap the leg's stops → `segment` (confirmed); no overlap → `elsewhere_on_line` (ignored);
   * `affectedRoutes` overlap with partial sections → `segment`; whole routes and a closure/suspension → `whole_line` (confirmed); whole routes and delays → `line` advisory; no overlap → ignored;
   * no location detail: Closed/Suspended/Not Running/Service Closed → `whole_line`; otherwise `line` advisory.
4. Overall `status`: `disrupted` (any confirmed) > `advisory` (line-level only) > `unknown` (some leg not verifiable) > `no_relevant_disruption`. `is_complete` is false whenever a leg could not be checked; timeouts, 429 and malformed answers never become "good service".

Disruptions on lines the journey does not use are never requested. A Central line suspension therefore cannot affect a Jubilee-only route. Each match has a stable `key` (hash of line, severity, category and reason) so monitoring can recognise the same continuing disruption across checks.

Limitations: the status describes the network **now**, not at the journey's planned departure time. Road disruptions are not matched because Journey Planner legs carry no TfL road ids (the result says `"roads": {"checked": false}`). Stop matching compares TfL NaPTAN ids; bus disruptions usually have no stop detail and appear as line-level advisories. No alternative route is suggested yet. The only storage is the latest status snapshot (`latest_status`); there is no alert history table.

### Tests and checks

```bash
cd src
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test cloudProject
python manage.py demo_disruption_fixture      # FIXTURE demo of the matching rules, DB unchanged
```

The tests use TfL fixtures (`tfl_fixtures.py`) and mocked HTTP, so they pass without network access. They cover search/refinement/invalid input, selection of the second option, CRUD status codes, persistence across sessions, two-user isolation, CSRF, matching outcomes, walking legs, empty responses, timeouts, 429s and the existing page URLs.

### Curl smoke test (live TfL)

```bash
B=http://127.0.0.1:8000; JAR=$(mktemp)
curl -s -c $JAR -b $JAR $B/cloud/api/csrf/ > /dev/null
curl -s -c $JAR -b $JAR -o /dev/null -w "%{http_code}\n" \
  --data-urlencode "username=YOUR_USER" --data-urlencode "password=YOUR_PASSWORD" \
  --data-urlencode "csrfmiddlewaretoken=$(grep csrftoken $JAR | awk '{print $7}')" $B/cloud/login/
curl -s -b $JAR "$B/cloud/api/journey-options/?from=E1%204NS&to=SE1%207PB"
```

After login, send `-H "X-CSRFToken: $(grep csrftoken $JAR | awk '{print $7}')"` with POST/PATCH/DELETE.

### Database notes

Tables `cloudProject_savedjourney` (FK `owner_id` → `auth_user`, `ON DELETE CASCADE`) and `cloudProject_journeyleg` (FK `journey_id`, unique `(journey_id, order)`). Migrations `0001_initial` (the earlier `user` model) and `0002_savedjourney_journeyleg`. The web app role needs SELECT/INSERT/UPDATE/DELETE on both tables plus `auth_*`, `django_session` and `django_content_type`; a status check UPDATEs `last_status`, `last_checked_at` and `last_status_detail`. A read-only role needs only SELECT, which is enough for listing and retrieving.


### Handoffs from the core backend

* **Accounts (Efe):** journeys reference `settings.AUTH_USER_MODEL` and use Django sessions. `login.html` and `signup.html` are still empty, so the browser forms render blank (POSTs to them already work). The missing `from django.contrib.auth import login` in `views.signup` was added, because successful signups crashed with a NameError. Django rotates `csrftoken` at login, so clients must re-read the cookie. The unused plaintext `user` model in `models.py` can probably be removed.
* **Dashboard and API integration (Mimu):** call `GET /cloud/api/journey-options/?from=&to=`. On 300, show `to.options[].name` / `from.options[].name` and search again with the chosen `value`. Save with `POST /cloud/api/journeys/` and body `{"name": ..., "selection": option.selection}` plus the `X-CSRFToken` header. Show `status` as: `no_relevant_disruption` green, `advisory` amber ("line-level, may not affect your section"), `disrupted` red with `reason` and `matched_stops`, `unknown` grey ("could not verify"). Never show `unknown` as good service.
* **Cloud database (Kiran):** run `python manage.py migrate` against Cloud SQL (migrations `0001`, `0002`). Role privileges are listed under *Database notes* above. A read-only role with SELECT is enough to demonstrate listing and retrieving journeys.
* **Deployment, HTTPS and scaling (Jakob, later):** every instance needs the same `DJANGO_SECRET_KEY`; `TFL_APP_KEY` is optional; instances need outbound HTTPS to `api.tfl.gov.uk`. Load-test `/cloud/api/health/` (database only; it returns the serving `instance` hostname as load-balancing evidence) or an authenticated `GET /cloud/api/journeys/`. Do not load-test `journey-options` or `status`, which call TfL. Production settings now come from environment variables (see the table above); the `Dockerfile` builds a gunicorn image with static files served by WhiteNoise, and Kubernetes probes use `/healthz`.
* **Periodic monitoring and alerts:** done, see *Monitoring and alerts* below.

### Monitoring and alerts

Saved journeys can be checked again and again. Each new disruption on a journey becomes an **alert**, and the same disruption is never alerted twice (one `Alert` row per journey and disruption `key`). If TfL can't be reached, no alert is made and the journey's status becomes `unknown`.

* **Scheduled check:** `python manage.py check_journeys` checks every saved journey and prints any new alerts. Run it on a schedule in the cloud (for example every 5 minutes with cron or Cloud Scheduler).
* **"Check my journeys" button:** `POST /cloud/api/alerts/check/` (with the `X-CSRFToken` header) checks the logged-in user's journeys now and returns `{"count": n, "new_alerts": [...]}`.
* **List my alerts:** `GET /cloud/api/alerts/` returns `{"count": n, "results": [...]}`, newest first. Users only see alerts for their own journeys.
* Each alert has `id`, `journey_id`, `journey_name`, `line_id`, `severity` (for example "Part Suspended"), `reason`, `confirmed` and `created_at`. Show `confirmed: true` in red (it affects the user's stops) and `false` in amber (line-wide warning).
* Code: `monitoring.py` (`check_journey_and_alert()`), `management/commands/check_journeys.py`, the `Alert` model in `models.py`, and tests in `tests/test_alerts.py`.

The old unused `user` model that stored plain-text passwords has been removed (migration `0003`). Accounts use Django's built-in `User`, which stores hashed passwords.


## Cloud deployment: GKE, Cloud SQL, HTTPS (Jakob)

Live at **https://136-68-44-8.sslip.io/** (project `cloud-project-514312`, region `europe-west2` London).

```
browser --HTTPS--> Google global load balancer (static IP 136.68.44.8, Google-managed certificate)
                        |  container-native load balancing: straight to pod IPs
                        v
        GKE Autopilot cluster "disruptionpal", namespace "disruptionpal"
          web pods (2-6, HorizontalPodAutoscaler on CPU), each:
             gunicorn + Django  --127.0.0.1:5432-->  Cloud SQL Auth Proxy sidecar
          CronJob check-journeys (every 10 min)          |  IAM-authorised, encrypted
                                                         v
                               Cloud SQL PostgreSQL 17 "disruptionpal-db"
```

| Piece | Where | Notes |
|---|---|---|
| Image | `Dockerfile` → Artifact Registry `europe-west2-docker.pkg.dev/cloud-project-514312/disruptionpal/web` | Built by Cloud Build (no local Docker needed). gunicorn, non-root user, static files via WhiteNoise. |
| Web app | `deploy/k8s/app/deployment.yaml` | Probes use `/healthz` (answered before the host check, see `src/Project/health.py`), with timeouts sized from the load test. A 15 s `preStop` wait lets a stopping pod finish serving while the load balancer detaches it. |
| Scaling | `deploy/k8s/app/hpa.yaml` | 2 to 6 pods, target 60% CPU. |
| Load balancer | `ingress.yaml`, `service.yaml`, `backendconfig.yaml` | Global external Application Load Balancer on the reserved IP `disruptionpal-ip`. |
| HTTPS | `managedcertificate.yaml`, `frontendconfig.yaml` | Google-managed certificate for `136-68-44-8.sslip.io` (sslip.io maps that name to the IP). |
| Database access | `serviceaccount.yaml` | Workload Identity: pods act as `disruptionpal-sql@…`, which only has `roles/cloudsql.client`. No key files. |
| Migrations | `deploy/k8s/migrate/job-migrate.yaml` | Run as the `migrator` role before each rollout. |
| Monitoring | `cronjob-check-journeys.yaml` | `python manage.py check_journeys` every 10 minutes. |

### Database roles (role-based access policy)

Defined in `deploy/db/roles.sql`, created by `deploy/db/setup_roles.py`. The roles are created with SQL rather than `gcloud sql users create`, because Cloud SQL makes gcloud-created users members of `cloudsqlsuperuser`.

| Role | Used by | Privileges |
|---|---|---|
| `postgres` | admins only, for setup | Cloud SQL admin (`cloudsqlsuperuser`). Not used by the app. |
| `migrator` | migrate Job | Owns the database and all tables; the only role that can run DDL. |
| `app_rw` | web pods, CronJob | `SELECT, INSERT, UPDATE, DELETE` on tables; no DDL, no `TRUNCATE`. |
| `app_readonly` | inspection / demo | `SELECT` only. |

`PUBLIC` has no access to the database and cannot create objects in the `public` schema. Default privileges give `app_rw`/`app_readonly` access to tables that future migrations create.

### Deploying a new version

```bash
deploy/deploy.sh          # Cloud Build -> migrate Job -> rolling update
```

Needs `gcloud` logged in with access to the project and `gcloud components install kubectl gke-gcloud-auth-plugin`.

### Load test: autoscaling in action

`deploy/loadtest.py` (Python standard library only) sends requests through the public load balancer. Every 10 seconds it prints the request rate, latency, errors and which pods answered. By default it requests the login page, which Django renders without calling TfL or the database, so the load lands on the web pods.

```bash
# Terminal 1 and 2: watch the autoscaler and the pods
kubectl -n disruptionpal get hpa web --watch
kubectl -n disruptionpal get pods -l app=disruptionpal-web --watch
# Terminal 3: 8 minutes of load from 32 parallel connections
python3 deploy/loadtest.py https://136-68-44-8.sslip.io --duration 480 --concurrency 32
```

Result on 9 Dec 2026 (from a laptop in London):

| Time | What happened |
|---|---|
| 0 s | 2 pods (the minimum), CPU at 1% of the request |
| 15 s | CPU at 176% of the request, so the HPA scales to 4 pods |
| 30 s | HPA scales to 6 pods (the maximum) |
| 50 s | All 6 pods are healthy in the load balancer and serving requests |
| 8 min | Load stops. 117,137 requests, **0 errors**, about 250 requests/s, median 80 ms, 95th percentile 400 ms |
| 13½ min | HPA scales back to 2 pods, 5½ minutes after the load stopped (its scale-down window is 5 minutes) |

While the first 2 pods were saturated and the new ones were starting (15 to 40 s), the 95th percentile rose to 4.5 s. If Autopilot has to add a node first, new pods take 2 to 3 minutes instead of 50 s to start serving.

The first run found three problems, now fixed:

* **Database connections.** `db-f1-micro` allows 25 connections, and each pod can hold 8 (2 gunicorn workers × 4 threads, kept open between requests). At 6 pods, requests that use the database would fail. The instance's `max_connections` flag is now 64.
* **Probes restarting healthy pods.** With Kubernetes' default 1 s timeout, a new pod that received traffic while it was still warming up failed its liveness probe and was restarted. A startup probe now covers boot. Readiness and liveness probes have 3 s and 5 s timeouts, and liveness restarts a pod only after a minute without answers.
* **502 errors when a pod is removed.** Autopilot preempted a pod during the scale-up. The load balancer kept sending it requests for about 12 s after gunicorn had closed. A 15 s `preStop` wait now keeps a stopping pod serving until it is detached. The first run had 6 errors in 98,705 requests. The second run had none.

### One-time setup (already done, for reference)

```bash
P=cloud-project-514312; R=europe-west2
gcloud services enable container.googleapis.com sqladmin.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com compute.googleapis.com
gcloud sql instances create disruptionpal-db --database-version=POSTGRES_17 --edition=ENTERPRISE --tier=db-f1-micro \
  --region=$R --storage-size=10 --ssl-mode=ENCRYPTED_ONLY --root-password=...
# db-f1-micro allows 25 connections; 6 pods x 8 gunicorn threads need ~50 (restarts the instance):
gcloud sql instances patch disruptionpal-db --database-flags=max_connections=64
gcloud container clusters create-auto disruptionpal --region $R
gcloud artifacts repositories create disruptionpal --repository-format=docker --location=$R
gcloud compute addresses create disruptionpal-ip --global
gcloud iam service-accounts create disruptionpal-sql
gcloud projects add-iam-policy-binding $P --member=serviceAccount:disruptionpal-sql@$P.iam.gserviceaccount.com --role=roles/cloudsql.client
gcloud iam service-accounts add-iam-policy-binding disruptionpal-sql@$P.iam.gserviceaccount.com \
  --role=roles/iam.workloadIdentityUser --member="serviceAccount:$P.svc.id.goog[disruptionpal/disruptionpal]"
# Database and roles, through a local Cloud SQL Auth Proxy:
cloud-sql-proxy --gcloud-auth --port 5433 $P:$R:disruptionpal-db &
python deploy/db/setup_roles.py --port 5433     # needs the four *_PASSWORD env vars
# Kubernetes secrets (never committed):
kubectl create namespace disruptionpal
kubectl -n disruptionpal create secret generic disruptionpal-app --from-literal=DJANGO_SECRET_KEY=... --from-literal=DB_PASSWORD=<app_rw password>
kubectl -n disruptionpal create secret generic disruptionpal-migrator --from-literal=DB_PASSWORD=<migrator password>
```

### Costs and teardown

Roughly $2-3 per day while everything runs (pods, load balancer, Cloud SQL; the cluster fee is covered by GKE's free tier for one cluster). After the video:

```bash
kubectl -n disruptionpal delete ingress web                             # removes the load balancer cleanly
gcloud container clusters delete disruptionpal --region europe-west2
gcloud compute addresses delete disruptionpal-ip --global
gcloud sql instances delete disruptionpal-db                            # deletes all data
```


# Cloud Mini-Project Checklist (40 Points)

## 1. Core Requirements (18 Points)

- [x] **REST API (6 points)**
  - [x] Implement a dynamically generated REST API. JSON under `/cloud/api/`, built from the database and live TfL data ([Endpoints](#endpoints)).
  - [x] Support CRUD operations. Journeys: `POST`, `GET`, `PATCH`, `DELETE` on `/cloud/api/journeys/`.
  - [x] Follow REST standards (e.g., HTTP response codes). 200 OK, 201 Created, 204 No Content, 300 for an ambiguous location, 400/401/403/404/405 for client errors, and 502/503/504 when TfL fails. All covered by tests ([Tests and checks](#tests-and-checks)).

- [x] **External REST Service (6 points)**
  - [x] Integrate an external REST API to complement application functionality. The TfL Unified API: Journey Planner for route options, line status for disruptions ([Disruption matching rules](#disruption-matching-rules)).

- [x] **Cloud Database (5 points)**
  - [x] Use an external cloud database for persistent data storage. Cloud SQL for PostgreSQL 17, reached through the Cloud SQL Auth Proxy ([Cloud deployment](#cloud-deployment-gke-cloud-sql-https-jakob)).

- [x] **Documentation (1 point)**
  - [x] Document the application code. Docstrings in the API, TfL, journey, disruption and monitoring modules, plus comments in `deploy/`.
  - [x] Provide documentation in `README.md`. This file.

## 2. Additional Requirements (22 Points)

### Task 1: Load Balancing / Scaling (10 Points)

- [x] Implement load balancing or scaling (e.g., Kubernetes/GKE). A Google global load balancer in front of 2 to 6 GKE pods, with a CPU HorizontalPodAutoscaler. Load-tested from 2 to 6 pods with 0 errors ([Load test](#load-test-autoscaling-in-action)).
- [ ] Demonstrate its practical effects in the video presentation. Use the load test commands.

### Task 2: Security (12 Points)

- [x] Serve the application over HTTPS. (3 points) Google-managed certificate, HTTP redirects to HTTPS, HSTS, secure cookies.
- [x] Implement hash-based authentication. (3 points) Django's PBKDF2 password hashes; no plain-text passwords are stored ([Authentication](#authentication-ownership-and-csrf)).
- [x] Implement user accounts and access management. (3 points) Sign-up and login. Every journey and alert is filtered by owner, so another user's id answers 404.
- [x] Secure the database using role-based policies. (3 points) Separate `migrator`, `app_rw` and `app_readonly` roles, with no access for `PUBLIC` ([Database roles](#database-roles-role-based-access-policy)).

## 3. Submission Requirements

- [x] Host the application code in a Git repository (public GitHub or private QMUL ITS Research GitHub).
- [ ] Record a video demonstrating the application.
- [ ] Explain what the application does and how it works.
- [ ] Upload the video to YouTube.
- [ ] Submit the Git repository URL.
- [ ] Submit the YouTube video URL.

---

**Total: 40 Points (40% of final module grade)**
