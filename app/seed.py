"""Database seeding with authentic RVCE clubs, students, admin, and opportunities."""

from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.models import (
    EventDiscussion,
    EventFeedback,
    Notification,
    Opportunity,
    Registration,
    SavedOpportunity,
    TeammatePost,
    User,
)


def _seed_feedback_and_discussions(db: Session) -> None:
    if db.query(EventFeedback).count() > 0 or db.query(EventDiscussion).count() > 0:
        return

    hackx = db.query(Opportunity).filter(Opportunity.title.like("%8th Mile HackX%")).first()
    python_boot = db.query(Opportunity).filter(Opportunity.title.like("%Python & Git Launchpad%")).first()
    aarav = db.query(User).filter(User.email == "aarav.cs26@rvce.edu.in").first()
    diya = db.query(User).filter(User.email == "diya.ai25@rvce.edu.in").first()
    meera = db.query(User).filter(User.email == "meera.is25@rvce.edu.in").first()
    coding_club = db.query(User).filter(User.email == "codingclub@rvce.edu.in").first()
    acm_club = db.query(User).filter(User.email == "acm@rvce.edu.in").first()

    if hackx and aarav and diya and meera and coding_club:
        db.add_all(
            [
                EventFeedback(
                    opportunity_id=hackx.id,
                    user_id=diya.id,
                    rating=5,
                    comment="Mentors at IEM Auditorium were super helpful last edition, especially for first-time hackathon teams!",
                ),
                EventFeedback(
                    opportunity_id=hackx.id,
                    user_id=meera.id,
                    rating=5,
                    comment="Loved the UN SDG 4 track and clear judging rubric. Great food and campus Wi-Fi.",
                ),
                EventDiscussion(
                    opportunity_id=hackx.id,
                    user_id=aarav.id,
                    message="Can 1st-year CSE and ISE students form an inter-branch team of 3 for the Beginner Track?",
                ),
                EventDiscussion(
                    opportunity_id=hackx.id,
                    user_id=coding_club.id,
                    message="Yes! Inter-branch teams of 2–4 members are welcome. Just bring your RVCE ID card and laptops; power strips & dinner are provided at IEM Auditorium.",
                ),
                EventDiscussion(
                    opportunity_id=hackx.id,
                    user_id=meera.id,
                    message="Are Figma prototypes allowed alongside a Python/FastAPI backend for the SDG 4 track?",
                ),
            ]
        )

    if python_boot and aarav and acm_club:
        db.add_all(
            [
                EventFeedback(
                    opportunity_id=python_boot.id,
                    user_id=aarav.id,
                    rating=5,
                    comment="Clear syllabus for absolute beginners — excited to finally learn Git properly!",
                ),
                EventDiscussion(
                    opportunity_id=python_boot.id,
                    user_id=aarav.id,
                    message="Do we need Python and Git pre-installed on our laptops before coming to CSE Seminar Hall?",
                ),
                EventDiscussion(
                    opportunity_id=python_boot.id,
                    user_id=acm_club.id,
                    message="Installing Python 3.11+ and Git beforehand saves time, though our volunteers will help anyone stuck during the first 20 minutes.",
                ),
            ]
        )

    db.commit()
    _seed_feedback_and_discussions(db)


def seed_database(db: Session) -> None:
    if db.query(User).count() > 0:
        _seed_feedback_and_discussions(db)
        return

    now = datetime.now(timezone.utc)

    # 1. Admin Account
    admin = User(
        name="Dr. Kavitha Rao",
        email="admin@rvce.edu.in",
        password_hash=hash_password("Admin@123"),
        role="admin",
        department="Dean Student Affairs",
        bio="RVCE Campus Innovation & UN SDG 4 Platform Administrator",
        is_approved=True,
        is_active=True,
    )
    db.add(admin)

    # 2. RVCE Clubs / Organisers
    organisers_data = [
        {
            "name": "Coding Club RVCE Lead",
            "email": "codingclub@rvce.edu.in",
            "club_name": "Coding Club RVCE",
            "club_description": "Official competitive programming, software engineering, and hackathon community of RVCE.",
            "department": "CSE",
            "is_approved": True,
        },
        {
            "name": "ACM RVCE Chapter",
            "email": "acm@rvce.edu.in",
            "club_name": "ACM RVCE Student Chapter",
            "club_description": "Advancing computing research, AI/ML mentorship, and open-source culture at RVCE.",
            "department": "CSE",
            "is_approved": True,
        },
        {
            "name": "IEEE RVCE Chair",
            "email": "ieee@rvce.edu.in",
            "club_name": "IEEE RVCE",
            "club_description": "Multidisciplinary technical society fostering AI, Signal Processing, IoT, and research papers.",
            "department": "ECE",
            "is_approved": True,
        },
        {
            "name": "ASTRA Robotics Lead",
            "email": "astra@rvce.edu.in",
            "club_name": "ASTRA Robotics RVCE",
            "club_description": "Interdisciplinary robotics & autonomous systems team building rovers and drones.",
            "department": "ME",
            "is_approved": True,
        },
        {
            "name": "E-Cell RVCE President",
            "email": "ecell@rvce.edu.in",
            "club_name": "E-Cell RVCE",
            "club_description": "Entrepreneurship Cell nurturing student startups, product builders, and pitch competitions.",
            "department": "ISE",
            "is_approved": True,
        },
        {
            "name": "NSS RVCE Coordinator",
            "email": "nss@rvce.edu.in",
            "club_name": "NSS RVCE (SDG 4 Cell)",
            "club_description": "National Service Scheme unit leading digital literacy, rural STEM outreach, and SDG 4 initiatives.",
            "department": "General",
            "is_approved": True,
        },
        {
            "name": "AeroRVCE Student Lead",
            "email": "aerorvce@rvce.edu.in",
            "club_name": "Team AeroRVCE",
            "club_description": "Pending club verification — UAV & aerospace design collective.",
            "department": "AE",
            "is_approved": False,
        },
    ]

    organisers = {}
    for od in organisers_data:
        org = User(
            name=od["name"],
            email=od["email"],
            password_hash=hash_password("Club@123"),
            role="organiser",
            department=od["department"],
            club_name=od["club_name"],
            club_description=od["club_description"],
            is_approved=od["is_approved"],
            is_active=True,
        )
        db.add(org)
        organisers[od["club_name"]] = org

    # 3. Demo RVCE Students
    students_data = [
        {
            "name": "Aarav Sharma",
            "email": "aarav.cs26@rvce.edu.in",
            "usn": "1RV26CS014",
            "department": "CSE",
            "year_of_study": 1,
            "experience_level": "Beginner",
            "skills": ["Python", "C", "HTML", "CSS"],
            "interests": ["AI", "Web Development", "Hackathons", "Open Source"],
            "preferred_categories": ["Hackathon", "Workshop", "Bootcamp", "Competition"],
            "bio": "First-year CSE student at RVCE excited to explore Python, AI tools, and beginner hackathons.",
        },
        {
            "name": "Diya Nair",
            "email": "diya.ai25@rvce.edu.in",
            "usn": "1RV25AI028",
            "department": "AI&ML",
            "year_of_study": 2,
            "experience_level": "Intermediate",
            "skills": ["Python", "PyTorch", "Machine Learning", "Pandas", "SQL"],
            "interests": ["Artificial Intelligence", "Computer Vision", "Research", "Generative AI"],
            "preferred_categories": ["Hackathon", "Research", "Competition"],
            "bio": "2nd-year AI & ML student building RAG pipelines and computer vision models.",
        },
        {
            "name": "Rohan Kulkarni",
            "email": "rohan.ec24@rvce.edu.in",
            "usn": "1RV24EC073",
            "department": "ECE",
            "year_of_study": 3,
            "experience_level": "Intermediate",
            "skills": ["C++", "ROS2", "Arduino", "Embedded Systems", "Python"],
            "interests": ["Robotics", "IoT", "Edge AI", "Autonomous Systems"],
            "preferred_categories": ["Workshop", "Competition", "Internship"],
            "bio": "3rd-year ECE enthusiast passionate about autonomous rovers and Edge-AI hardware.",
        },
        {
            "name": "Meera Venkatesh",
            "email": "meera.is25@rvce.edu.in",
            "usn": "1RV25IS041",
            "department": "ISE",
            "year_of_study": 2,
            "experience_level": "Beginner",
            "skills": ["Figma", "JavaScript", "React", "UI/UX"],
            "interests": ["Product Design", "Startups", "Social Impact", "SDG 4"],
            "preferred_categories": ["Competition", "Volunteering", "Hackathon"],
            "bio": "ISE student combining human-centered design with UN SDG 4 educational outreach.",
        },
    ]

    students = []
    for sd in students_data:
        stu = User(
            name=sd["name"],
            email=sd["email"],
            password_hash=hash_password("Student@123"),
            role="student",
            usn=sd["usn"],
            department=sd["department"],
            year_of_study=sd["year_of_study"],
            experience_level=sd["experience_level"],
            skills=sd["skills"],
            interests=sd["interests"],
            preferred_categories=sd["preferred_categories"],
            ai_profile_consent=True,
            bio=sd["bio"],
            is_approved=True,
            is_active=True,
        )
        db.add(stu)
        students.append(stu)

    db.flush()

    # 4. RVCE-Oriented Opportunities
    opps_data = [
        {
            "title": "8th Mile HackX – RVCE Flagship 24-Hr Hackathon",
            "category": "Hackathon",
            "club": "Coding Club RVCE",
            "description": (
                "RVCE's premier 24-hour campus hackathon featuring dedicated tracks in Generative AI, "
                "UN SDG 4 Quality Education, FinTech, and Smart Campus. Includes a mentored Beginner Track "
                "specifically designed for 1st-year and 2nd-year teams."
            ),
            "eligibility": "Open to all RVCE students (1st to 4th Year, all branches). Teams of 2–4 members; dedicated First-Year Beginner Track.",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Python", "JavaScript", "HTML", "UI/UX", "Problem Solving"],
            "tags": ["Hackathon", "AI", "SDG 4", "Beginner Track", "Flagship"],
            "venue": "IEM Auditorium, RVCE Campus",
            "mode": "Offline",
            "deadline_days": 4,
            "event_days": 9,
            "registration_link": "https://rvce.edu.in/events/8th-mile-hackx",
            "fee": "Free",
            "activity_points": 20,
            "max_participants": 300,
            "featured": True,
        },
        {
            "title": "Beginner's Python & Git Launchpad Bootcamp",
            "category": "Bootcamp",
            "club": "ACM RVCE Student Chapter",
            "description": (
                "Hands-on weekend bootcamp tailored for first-year and beginner coders at RVCE. "
                "Master Python fundamentals, functions, APIs, Git version control, and build your first mini-project in 2 days."
            ),
            "eligibility": "1st & 2nd Year students across all branches. Zero prior coding experience required.",
            "eligible_years": [1, 2],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Python", "Git"],
            "tags": ["Python", "Git", "First Year", "Coding", "Technical Skills"],
            "venue": "CSE Seminar Hall, New CSE Block, RVCE",
            "mode": "Offline",
            "deadline_days": 2,
            "event_days": 5,
            "registration_link": "https://rvce.edu.in/acm/python-launchpad",
            "fee": "Free",
            "activity_points": 10,
            "max_participants": 120,
            "featured": True,
        },
        {
            "title": "CodeSprint: Beginner-Friendly Coding Competition",
            "category": "Competition",
            "club": "Coding Club RVCE",
            "description": (
                "An introductory competitive programming & algorithmic puzzle contest built for newcomers. "
                "Div-2 beginner leaderboard ensures 1st-year students compete fairly using Python, C, or C++."
            ),
            "eligibility": "1st & 2nd Year RVCE students (Beginner Division) and 3rd Year (Open Division).",
            "eligible_years": [1, 2, 3],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Python", "C", "C++", "Algorithms"],
            "tags": ["Coding Competition", "DSA", "Python", "Beginner"],
            "venue": "Online + CSE Lab 1, RVCE",
            "mode": "Hybrid",
            "deadline_days": 3,
            "event_days": 6,
            "registration_link": "https://rvce.edu.in/codingclub/codesprint",
            "fee": "Free",
            "activity_points": 10,
            "max_participants": 250,
            "featured": True,
        },
        {
            "title": "Generative AI & RAG Agents Buildathon",
            "category": "Hackathon",
            "club": "IEEE RVCE",
            "description": (
                "Build production-grade AI assistants using Gemini APIs, Retrieval-Augmented Generation (RAG), "
                "and vector search. Includes a 90-minute pre-hackathon crash course on LLM prompting and Python backends."
            ),
            "eligibility": "All RVCE students familiar with basic Python or web APIs (1st to 4th Year).",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["CSE", "ISE", "AI&ML", "ECE", "ALL"],
            "beginner_friendly": False,
            "difficulty": "Intermediate",
            "required_skills": ["Python", "Machine Learning", "APIs", "LLM"],
            "tags": ["AI", "Generative AI", "RAG", "Gemini", "Hackathon"],
            "venue": "Kotak Mahindra Hall, RVCE",
            "mode": "Offline",
            "deadline_days": 6,
            "event_days": 12,
            "registration_link": "https://rvce.edu.in/ieee/genai-buildathon",
            "fee": "Free",
            "activity_points": 15,
            "max_participants": 160,
            "featured": True,
        },
        {
            "title": "ASTRA Autonomous Rover Trial & ROS2 Workshop",
            "category": "Workshop",
            "club": "ASTRA Robotics RVCE",
            "description": (
                "Learn Robot Operating System (ROS2), sensor fusion, and embedded motor control directly inside "
                "ASTRA's robotics bay. Top performers get fast-tracked to ASTRA team recruitment."
            ),
            "eligibility": "1st, 2nd & 3rd Year students from ECE, ME, CSE, AI&ML, and EEE.",
            "eligible_years": [1, 2, 3],
            "eligible_departments": ["ECE", "ME", "CSE", "AI&ML", "EEE"],
            "beginner_friendly": True,
            "difficulty": "Intermediate",
            "required_skills": ["C++", "Python", "ROS2", "Arduino"],
            "tags": ["Robotics", "ROS2", "Embedded Systems", "Workshop"],
            "venue": "ASTRA Robotics Bay, Mechanical Block, RVCE",
            "mode": "Offline",
            "deadline_days": 7,
            "event_days": 14,
            "registration_link": "https://rvce.edu.in/astra/ros2-trial",
            "fee": "Free",
            "activity_points": 15,
            "max_participants": 80,
            "featured": False,
        },
        {
            "title": "RVCE E-Summit Startup Pitch & Social Ideathon",
            "category": "Competition",
            "club": "E-Cell RVCE",
            "description": (
                "Pitch innovative tech or social-impact startup ideas to Bengaluru angel mentors. "
                "Special UN SDG 4 EdTech prize pool for student teams solving campus or school education challenges."
            ),
            "eligibility": "Open to all RVCE students (1st to 4th Year, all branches). Solo or teams up to 4.",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Pitching", "Product Design", "UI/UX"],
            "tags": ["Entrepreneurship", "Ideathon", "SDG 4", "First Year Welcome"],
            "venue": "Main Quadrangle Auditorium, RVCE",
            "mode": "Offline",
            "deadline_days": 5,
            "event_days": 11,
            "registration_link": "https://rvce.edu.in/ecell/esummit-pitch",
            "fee": "Free",
            "activity_points": 15,
            "max_participants": 200,
            "featured": True,
        },
        {
            "title": "UN SDG 4 Rural Digital Literacy & STEM Fellowship",
            "category": "Volunteering",
            "club": "NSS RVCE (SDG 4 Cell)",
            "description": (
                "Join NSS RVCE volunteers mentoring government school students near Kengeri in basic computing, "
                "scratch coding, and career awareness. Earn 25 AICTE Activity Points and a verified SDG 4 certificate."
            ),
            "eligibility": "All RVCE students (1st–4th Year) passionate about teaching and UN SDG 4 Quality Education.",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Communication", "Python", "Teaching"],
            "tags": ["SDG 4", "Volunteering", "AICTE Points", "Education", "First Year"],
            "venue": "RVCE Campus & Partner Schools, Kengeri",
            "mode": "Offline",
            "deadline_days": 10,
            "event_days": 16,
            "registration_link": "https://rvce.edu.in/nss/sdg4-fellowship",
            "fee": "Free",
            "activity_points": 25,
            "max_participants": 100,
            "featured": True,
        },
        {
            "title": "ACM Winter Research Mentorship in AI & Computer Vision",
            "category": "Research",
            "club": "ACM RVCE Student Chapter",
            "description": (
                "Six-week faculty-and-senior mentored research sprint covering PyTorch, vision transformers, "
                "and IEEE/ACM paper drafting. Ideal for students aiming at undergraduate publications."
            ),
            "eligibility": "2nd, 3rd & 4th Year students in CSE, ISE, AI&ML, or ECE with Python & ML basics.",
            "eligible_years": [2, 3, 4],
            "eligible_departments": ["CSE", "ISE", "AI&ML", "ECE"],
            "beginner_friendly": False,
            "difficulty": "Advanced",
            "required_skills": ["Python", "PyTorch", "Machine Learning", "Linear Algebra"],
            "tags": ["Research", "AI", "Computer Vision", "PyTorch"],
            "venue": "AI & Data Science Lab, RVCE (Hybrid)",
            "mode": "Hybrid",
            "deadline_days": 12,
            "event_days": 20,
            "registration_link": "https://rvce.edu.in/acm/cv-research",
            "fee": "Free",
            "activity_points": 20,
            "max_participants": 45,
            "featured": False,
        },
        {
            "title": "IEEE Edge-AI & IoT Summer Internship Readiness Lab",
            "category": "Internship",
            "club": "IEEE RVCE",
            "description": (
                "Industry-backed micro-internship & lab track with Bengaluru IoT startups. Deploy TinyML models "
                "on microcontrollers and earn pre-placement interview referrals."
            ),
            "eligibility": "2nd & 3rd Year ECE, CSE, AI&ML, and EEE students.",
            "eligible_years": [2, 3],
            "eligible_departments": ["ECE", "CSE", "AI&ML", "EEE"],
            "beginner_friendly": False,
            "difficulty": "Intermediate",
            "required_skills": ["Python", "C++", "Embedded Systems", "Machine Learning"],
            "tags": ["Internship", "Edge AI", "IoT", "Career"],
            "venue": "ECE Seminar Hall, RVCE",
            "mode": "Hybrid",
            "deadline_days": 9,
            "event_days": 18,
            "registration_link": "https://rvce.edu.in/ieee/edge-ai-internship",
            "fee": "Free",
            "activity_points": 20,
            "max_participants": 75,
            "featured": False,
        },
        {
            "title": "Open Source First-PR & Web Dev Workshop",
            "category": "Workshop",
            "club": "Coding Club RVCE",
            "description": (
                "Never made an open-source pull request? Bring your laptop and ship your first real GitHub PR, "
                "learn HTML/CSS/JavaScript tooling, and explore Google Summer of Code (GSoC) pathways."
            ),
            "eligibility": "Open to all RVCE students; specially curated for 1st & 2nd Year beginners.",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["HTML", "CSS", "JavaScript", "Git"],
            "tags": ["Open Source", "Web Development", "Workshop", "First Year"],
            "venue": "CSE Lab 4, RVCE Campus",
            "mode": "Offline",
            "deadline_days": 8,
            "event_days": 13,
            "registration_link": "https://rvce.edu.in/codingclub/first-pr",
            "fee": "Free",
            "activity_points": 10,
            "max_participants": 110,
            "featured": False,
        },
        {
            "title": "Hands-On Neural Networks & AI Career Workshop",
            "category": "Workshop",
            "club": "ACM RVCE Student Chapter",
            "description": (
                "Demystify neural networks, scikit-learn, and data pipelines with Python notebooks from scratch. "
                "Great stepping stone for first- and second-year students entering AI."
            ),
            "eligibility": "1st, 2nd & 3rd Year students from all branches with basic Python familiarity.",
            "eligible_years": [1, 2, 3],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["Python", "NumPy", "Pandas"],
            "tags": ["AI", "Workshop", "Python", "Technical Skills"],
            "venue": "Online (Microsoft Teams / RVCE Portal)",
            "mode": "Online",
            "deadline_days": 14,
            "event_days": 21,
            "registration_link": "https://rvce.edu.in/acm/neural-workshop",
            "fee": "Free",
            "activity_points": 10,
            "max_participants": 300,
            "featured": False,
        },
        {
            "title": "DTL Design Thinking & SDG 4 Campus Innovation Showcase",
            "category": "Seminar",
            "club": "E-Cell RVCE",
            "description": (
                "Showcase Design Thinking Lab prototypes solving real student campus challenges aligned with UN SDG 4. "
                "Receive feedback from alumni founders and RVCE innovation mentors."
            ),
            "eligibility": "All RVCE students (1st to 4th Year, all branches).",
            "eligible_years": [1, 2, 3, 4],
            "eligible_departments": ["ALL"],
            "beginner_friendly": True,
            "difficulty": "Beginner",
            "required_skills": ["UI/UX", "Problem Solving"],
            "tags": ["DTL", "SDG 4", "Design Thinking", "Showcase"],
            "venue": "IEM Seminar Hall, RVCE",
            "mode": "Offline",
            "deadline_days": 16,
            "event_days": 24,
            "registration_link": "https://rvce.edu.in/ecell/dtl-showcase",
            "fee": "Free",
            "activity_points": 15,
            "max_participants": 180,
            "featured": False,
        },
    ]

    created_opps = []
    for od in opps_data:
        org = organisers[od["club"]]
        opp = Opportunity(
            title=od["title"],
            category=od["category"],
            organiser_id=org.id,
            club_name=od["club"],
            description=od["description"],
            eligibility=od["eligibility"],
            eligible_years=od["eligible_years"],
            eligible_departments=od["eligible_departments"],
            beginner_friendly=od["beginner_friendly"],
            difficulty=od["difficulty"],
            required_skills=od["required_skills"],
            tags=od["tags"],
            venue=od["venue"],
            mode=od["mode"],
            deadline=now + timedelta(days=od["deadline_days"]),
            event_date=now + timedelta(days=od["event_days"]),
            registration_link=od["registration_link"],
            fee=od["fee"],
            activity_points=od["activity_points"],
            max_participants=od["max_participants"],
            status="published",
            featured=od["featured"],
        )
        db.add(opp)
        created_opps.append(opp)

    db.flush()

    # 5. Seed initial registrations, saved items, teammate post, and notifications for Aarav (Demo Student #1)
    aarav = students[0]
    diya = students[1]

    db.add(
        Registration(
            student_id=aarav.id,
            opportunity_id=created_opps[0].id,  # 8th Mile HackX
            team_name="ByteBuilders RVCE",
            notes="First-year SDG 4 track team",
            status="registered",
        )
    )
    db.add(
        Registration(
            student_id=diya.id,
            opportunity_id=created_opps[3].id,  # GenAI Buildathon
            team_name="RAG Titans",
            notes="Building Gemini RAG pipeline",
            status="registered",
        )
    )
    db.add(SavedOpportunity(student_id=aarav.id, opportunity_id=created_opps[1].id))
    db.add(SavedOpportunity(student_id=aarav.id, opportunity_id=created_opps[2].id))

    db.add(
        TeammatePost(
            opportunity_id=created_opps[0].id,
            user_id=aarav.id,
            looking_for_skills=["UI/UX", "React", "Pitching"],
            message="1st-year CSE coder (Python/HTML) looking for a UI designer & presenter for 8th Mile HackX Beginner Track!",
        )
    )
    db.add(
        TeammatePost(
            opportunity_id=created_opps[0].id,
            user_id=students[3].id,  # Meera
            looking_for_skills=["Python", "Backend", "AI"],
            message="2nd-year ISE UI/UX designer (Figma/React) seeking Python/AI teammates for SDG 4 HackX track.",
        )
    )

    db.add_all(
        [
            Notification(
                user_id=aarav.id,
                title="Urgent Deadline: Beginner's Python & Git Launchpad",
                message="Registration closes in 2 days! You saved this ACM RVCE bootcamp.",
                type="deadline",
                opportunity_id=created_opps[1].id,
            ),
            Notification(
                user_id=aarav.id,
                title="High AI Match (96%): CodeSprint Beginner Contest",
                message="Matches your Python skill and 1st-year CSE profile. Closes in 3 days.",
                type="recommendation",
                opportunity_id=created_opps[2].id,
            ),
            Notification(
                user_id=aarav.id,
                title="Registration Confirmed: 8th Mile HackX",
                message="Your team 'ByteBuilders RVCE' is registered at IEM Auditorium.",
                type="registration",
                opportunity_id=created_opps[0].id,
            ),
        ]
    )

    db.commit()
    _seed_feedback_and_discussions(db)


# --------------------------------------------------------------------------------------
# Demo mode vs production
# --------------------------------------------------------------------------------------

DEMO_EMAILS = {
    "admin@rvce.edu.in", "codingclub@rvce.edu.in", "acm@rvce.edu.in", "ieee@rvce.edu.in",
    "astra@rvce.edu.in", "ecell@rvce.edu.in", "nss@rvce.edu.in", "aerorvce@rvce.edu.in",
    "aarav.cs26@rvce.edu.in", "diya.ai25@rvce.edu.in", "rohan.ec24@rvce.edu.in",
    "meera.is25@rvce.edu.in",
}

# Shown as 1-click logins only while DEMO_MODE is on.
DEMO_LOGINS = {
    "students": [
        {"label": "Aarav Sharma (1st Yr CSE · Beginner)", "email": "aarav.cs26@rvce.edu.in", "password": "Student@123", "role": "student"},
        {"label": "Diya Nair (2nd Yr AI&ML · Intermediate)", "email": "diya.ai25@rvce.edu.in", "password": "Student@123", "role": "student"},
        {"label": "Rohan Kulkarni (3rd Yr ECE · Robotics)", "email": "rohan.ec24@rvce.edu.in", "password": "Student@123", "role": "student"},
    ],
    "organisers": [
        {"label": "Coding Club RVCE", "email": "codingclub@rvce.edu.in", "password": "Club@123", "role": "organiser"},
        {"label": "ACM RVCE Student Chapter", "email": "acm@rvce.edu.in", "password": "Club@123", "role": "organiser"},
    ],
    "admin": [
        {"label": "RVCE Platform Admin", "email": "admin@rvce.edu.in", "password": "Admin@123", "role": "admin"},
    ],
}


def disable_demo_accounts(db: Session) -> int:
    """Outside demo mode, the seeded accounts (whose passwords are public) can never sign in."""
    users = db.query(User).filter(User.email.in_(DEMO_EMAILS), User.is_active == True).all()  # noqa: E712
    for u in users:
        u.is_active = False
    if users:
        db.commit()
    return len(users)


def bootstrap_admin(db: Session, email: str, password: str, name: str) -> bool:
    """Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD if that account does not exist."""
    from app.schemas import normalise_email, validate_password

    if not email or not password:
        return False
    if db.query(User).filter(User.email == email.lower()).first():
        return False
    email = normalise_email(email)
    validate_password(password)
    if email in DEMO_EMAILS:
        raise ValueError("ADMIN_EMAIL must not be one of the public demo accounts.")
    db.add(
        User(
            name=name or "Platform Admin",
            email=email,
            password_hash=hash_password(password),
            role="admin",
            department="Administration",
            is_approved=True,
            is_active=True,
        )
    )
    db.commit()
    return True
