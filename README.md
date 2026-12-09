# OPEN DOORS – RVCE AI-Powered Student Opportunity Discovery Platform

Aligned with **UN SDG 4 – Quality Education**, **OPEN DOORS** centralises scattered campus opportunities (hackathons, workshops, coding competitions, internships, research mentorships, and volunteering drives) into one intelligent, AI-powered platform for **R.V. College of Engineering (RVCE)** students, clubs, and administrators.

---

## Key Features Implemented

1. **Premium 3D Website & Fluid UI**
   - Deep navy (`#080D1C`), midnight (`#101A32`), electric blue (`#526BFF`), cyan (`#40D9FF`), soft purple (`#9B7BFF`), and clean light surfaces (`#F5F7FC`).
   - Interactive **Three.js** WebGL 3D hero scene (translucent glass spheres, glowing orbs, metallic polyhedra, particle depth) + pointer-reactive floating 3D opportunity cards.
   - Fluid scroll-reveal animations, animated counters, responsive glass navbar, and `prefers-reduced-motion` support.
2. **Open Doors AI Assistant (Grounded RAG)**
   - Floating chat drawer accessible across the platform.
   - Supports natural-language queries, 7 suggested questions, conversation history, clear chat, typing indicator, and explicit **student profile privacy consent toggle**.
   - **Zero-Hallucination Grounding:** Retrieves real database records first and links verified clickable opportunity cards.
   - Powered by **Google Gemini API (`google-genai`, free tier)** when `GEMINI_API_KEY` is provided in `.env`, with an automatic **grounded local RAG fallback** so it works reliably offline or without a key.
3. **Intelligent Opportunity Recommendation Engine**
   - Scores every opportunity using skills, interests, department, year of study, experience level, preferred categories, eligibility, and deadline urgency.
   - Displays **Match %**, **Why This Fits You**, **Skill Gaps**, and a **3-Step SDG 4 Prep Plan**.
4. **RVCE Demo Ecosystem Pre-Seeded**
   - **Clubs:** Coding Club RVCE, ACM RVCE Student Chapter, IEEE RVCE, ASTRA Robotics RVCE, E-Cell RVCE, NSS RVCE (SDG 4 Cell), and a pending club (Team AeroRVCE) for Admin approval testing.
   - **12 RVCE Opportunities** across Hackathons, Workshops, Bootcamps, Competitions, Research, Internships, Volunteering, and Seminars.
   - **Bonus Features:** Event Feedback & 1–5★ Ratings, Event Discussions with live **AI Discussion Summaries**, AI WhatsApp/PDF Notice Auto-Parser for Organisers, Teammate Finder board, `.ics` Calendar download, AICTE Activity Points tracking, and UN SDG 4 Admin analytics.

---

## Quick Start (Windows / PowerShell)

```powershell
# 1. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 2. (Optional) Add your free Google Gemini API key in .env
# Get a free key from https://aistudio.google.com/apikey
# GEMINI_API_KEY=your_key_here

# 3. Start the server
uvicorn app.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser (API Swagger docs at **http://127.0.0.1:8000/docs**).

---

## Pre-Seeded RVCE Demo Accounts (Also Available as 1-Click Buttons in Login)

| Role | Name / Club | Email | Password |
| :--- | :--- | :--- | :--- |
| **Student (1st Yr CSE)** | Aarav Sharma | `aarav.cs26@rvce.edu.in` | `Student@123` |
| **Student (2nd Yr AI&ML)** | Diya Nair | `diya.ai25@rvce.edu.in` | `Student@123` |
| **Student (3rd Yr ECE)** | Rohan Kulkarni | `rohan.ec24@rvce.edu.in` | `Student@123` |
| **Organiser** | Coding Club RVCE | `codingclub@rvce.edu.in` | `Club@123` |
| **Organiser** | ACM RVCE Student Chapter | `acm@rvce.edu.in` | `Club@123` |
| **Admin** | Dr. Kavitha Rao | `admin@rvce.edu.in` | `Admin@123` |

---

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -c "from tests.test_api import test_full_open_doors_platform; test_full_open_doors_platform(); print('ALL_TESTS_PASSED')"
```
