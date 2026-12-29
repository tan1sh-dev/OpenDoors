# OPEN DOORS – RVCE AI-Powered Student Opportunity Discovery Platform

Aligned with **UN SDG 4 – Quality Education**, **OPEN DOORS** centralises scattered campus opportunities (hackathons, workshops, coding competitions, internships, research mentorships, and volunteering drives) into one intelligent, AI-powered platform for **R.V. College of Engineering (RVCE)** students, clubs, and administrators.

---

## Key Features Implemented

1. **Deadline-first interface** (see [DESIGN.md](DESIGN.md))
   - The landing page opens on a live **Closing soon** board, a search box and category shortcuts.
   - Every card carries a date stub for its registration deadline; a yellow highlight marks only deadlines within 5 days.
   - The explorer has a filter rail (search, category, year, mode, beginner friendly, closing soon) beside the results.
   - Accessible by default: visible labels on every field, WCAG AA contrast, keyboard focus styles, 44px targets, works from 320px wide, `prefers-reduced-motion` respected. No third-party scripts.
2. **Open Doors AI Assistant (Grounded RAG)**
   - Floating chat drawer accessible across the platform.
   - Supports natural-language queries, 7 suggested questions, conversation history, clear chat, typing indicator, and explicit **student profile privacy consent toggle**.
   - **Zero-Hallucination Grounding:** Retrieves real database records first and links verified clickable opportunity cards.
   - Powered by **Google Gemini API (`google-genai`, free tier)** when `GEMINI_API_KEY` is provided in `.env`, with an automatic **grounded local RAG fallback** so it works reliably offline or without a key.
3. **Intelligent Opportunity Recommendation Engine**
   - Scores every opportunity using skills, interests, department, year of study, experience level, preferred categories, eligibility, and deadline urgency.
   - Displays **Match %**, **Why This Fits You**, **Skill Gaps**, and a **3-Step SDG 4 Prep Plan**.
4. **Listings imported from the internet** (`app/ingest/`)
   - Admins manage sources in the admin console under **Where listings come from**:
     - **Codeforces contests:** public API, on by default.
     - **CLIST contest calendar:** CodeChef, AtCoder, LeetCode and others; needs a free key.
     - **Kaggle competitions:** needs a key.
     - **Calendar feeds (.ics):** Google Calendar, Luma, Meetup.
     - **RSS/Atom news feeds:** only posts that invite people to take part are kept.
     - **Web pages with schema.org event data:** robots.txt is honoured.
     - **Newsletter inbox (IMAP):** every email is read with Gemini or the notice parser.
   - Signed-in users can **share a link** from the explorer. An admin checks it before it appears, and the sharer is notified when it goes live.
   - Duplicates are caught by source id, by normalised link and by title plus date.
   - Sources marked as trusted publish straight away; everything else, and anything whose date had to be guessed, waits in the admin review list.
   - When a source changes a date or venue, the listing updates and students who saved it are notified. Unreviewed items leave the queue once their deadline passes.
   - Imported events show who runs them and a **Register on <site>** button. Students can save them, add them to their calendar and discuss them; registration happens on the organiser's site.
   - All outside requests go through one safe fetcher. It allows only http(s) and only public internet addresses, checks every redirect, caps size and time, and sends a generic User-Agent.
5. **RVCE Demo Ecosystem Pre-Seeded**
   - **Clubs:** Coding Club RVCE, ACM RVCE Student Chapter, IEEE RVCE, ASTRA Robotics RVCE, E-Cell RVCE, NSS RVCE (SDG 4 Cell), and a pending club (Team AeroRVCE) for Admin approval testing.
   - **12 RVCE Opportunities** across Hackathons, Workshops, Bootcamps, Competitions, Research, Internships, Volunteering, and Seminars.
   - **Bonus Features:** Event Feedback & 1–5★ Ratings, Event Discussions with live **AI Discussion Summaries**, AI WhatsApp/PDF Notice Auto-Parser for Organisers, Teammate Finder board, `.ics` Calendar download, AICTE Activity Points tracking, and UN SDG 4 Admin analytics.

---

## What each role can do

| Role | Can do |
| :--- | :--- |
| **Student** | Browse, search and filter open opportunities; share links to outside opportunities for review; get AI match scores and prep plans; register (deadline, capacity and year eligibility enforced) and cancel; save events; post teammate requests, questions and reviews (reviews only for events they registered for, once the event has started); get notified of changes; change password; delete their account. |
| **Organiser (club)** | Sign up and wait for admin approval; publish, edit, close/reopen and delete their events; AI-fill the form from a WhatsApp notice or PDF; see participants and download them as CSV; moderate their events' discussions; get notified of new questions. Registered students are notified automatically when the date, venue or mode changes, or the event is closed or cancelled. |
| **Admin** | Add, pause, run and delete import sources; review imported and shared listings; approve or revoke clubs; activate, deactivate, reset passwords of, or delete accounts (search + paging); feature, archive or take down any event (a takedown cannot be undone by the club); delete any review or post. At least one active admin always remains. |

Every event has a shareable link (`/#/opportunity/<id>`) that works with the browser's Back and Forward buttons.

---

## Quick Start (development)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env        # optional: add GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** (API explorer at **/docs** in development).

In development `DEMO_MODE` is on: the database is seeded with RVCE demo clubs, students and
events, and the login dialog shows 1-click demo logins:

| Role | Email | Password |
| :--- | :--- | :--- |
| Student (1st Yr CSE) | `aarav.cs26@rvce.edu.in` | `Student@123` |
| Student (2nd Yr AI&ML) | `diya.ai25@rvce.edu.in` | `Student@123` |
| Student (3rd Yr ECE) | `rohan.ec24@rvce.edu.in` | `Student@123` |
| Organiser | `codingclub@rvce.edu.in` / `acm@rvce.edu.in` | `Club@123` |
| Admin | `admin@rvce.edu.in` | `Admin@123` |

These passwords are public. With `DEMO_MODE` off they are never shown, and any of these
seeded accounts already in the database are disabled at startup.

---

## Deploying to production

1. Create `.env` (or set environment variables) with at least:
   ```
   APP_ENV=production
   SECRET_KEY=<python -c "import secrets; print(secrets.token_urlsafe(48))">
   ADMIN_EMAIL=you@rvce.edu.in
   ADMIN_PASSWORD=<a strong password>
   ALLOWED_EMAIL_DOMAINS=rvce.edu.in
   ```
   The app **refuses to start** in production without a strong `SECRET_KEY`. The first admin
   is created from `ADMIN_EMAIL`/`ADMIN_PASSWORD` if that account does not exist.
2. Build and run the container (SQLite database kept on the `/data` volume):
   ```powershell
   docker build -t open-doors .
   docker run -d --name open-doors -p 8000:8000 --env-file .env -v open-doors-data:/data open-doors
   ```
3. Put it behind HTTPS (Caddy, nginx, a cloud load balancer). Set `FORWARDED_ALLOW_IPS` to the
   proxy's address so rate limits see real client IPs. `/health` reports app and database status.
4. Back up the `/data` volume (or use PostgreSQL via `DATABASE_URL`).

**Scaling notes.** The image runs one worker on purpose: login/chat rate limits and the AI
summary cache live in process memory, and SQLite prefers a single writer. For several workers
or hosts, move to PostgreSQL and enforce rate limits at the proxy. Schema changes are applied by
a small built-in migration step for SQLite (`app/database.py`); adopt Alembic before making
larger schema changes on PostgreSQL.

All settings are documented in [.env.example](.env.example).

---

## Security model

- Bearer-token auth (no cookies, so no CSRF surface); tokens are revoked when the password
  changes or an admin resets it, and rejected as soon as an account is deactivated.
- Passwords: bcrypt, 8+ characters with an uppercase letter and a digit; timing-safe login;
  per-IP and per-account login rate limits.
- Every input is validated (types, lengths, allowed values); malformed requests get 422, never 500.
- Only `http(s)` links are stored or rendered; all user text is HTML-escaped; a strict
  Content-Security-Policy and security headers are sent on every page.
- Unpublished, closed, taken-down events and events of deactivated or unapproved clubs are
  invisible to everyone except their club and admins.
- Public responses carry no emails, user ids or password data (tested in `tests/test_security.py`).
  Who shared a link is visible to admins only (tested in `tests/test_ingest.py`).
- Links from admins and students are fetched server-side only through `app/ingest/fetch.py`,
  which refuses private, loopback and cloud-metadata addresses, including after redirects.
- Imported listings belong to an internal importer account that cannot sign in and is hidden
  from the admin user list.
- Guests' AI chats are keyed by a random per-browser id and deleted after
  `GUEST_CHAT_RETENTION_DAYS`; signed-in chats belong to the account.

---

## Running the tests

```powershell
pip install -r requirements-dev.txt
pytest
```

Tests run against a throwaway SQLite database in a temp folder and never touch
`open_doors.db`, `.env` or the Gemini API.
