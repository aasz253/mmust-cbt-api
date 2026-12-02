"""Seed the MMUST CBT database with the course, examiner, students and 30 MCQs.

Run from the backend directory:
    .venv/bin/python seed.py

The script is idempotent: existing records are updated rather than duplicated.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password, utcnow
from app.models import (
    Course,
    Examination,
    LecturerProfile,
    Question,
    QuestionOption,
    StudentProfile,
    User,
    UserRole,
)
from app.services.grading import DEFAULT_GRADING_SCALE
from app.services.settings import get_examination_defaults, get_settings_row

LECTURER_NAME = "Waliaro M. Apollo"
LECTURER_EMAIL = "awaliaro@mmust.ac.ke"
LECTURER_STAFF_NUMBER = "SPD004"
LECTURER_PHONE = "0700176843"
LECTURER_OFFICE = "SPD004"

COURSE_CODE = "CSC 311 / BIT 310"
COURSE_TITLE = "Software Engineering"

STUDENTS = [
    ("Brian Wekesa", "COM/B/1001/2023", "brian.wekesa@student.mmust.ac.ke"),
    ("Faith Achieng", "COM/B/1002/2023", "faith.achieng@student.mmust.ac.ke"),
    ("Kevin Otieno", "COM/B/1003/2023", "kevin.otieno@student.mmust.ac.ke"),
    ("Mercy Chebet", "COM/B/1004/2023", "mercy.chebet@student.mmust.ac.ke"),
    ("Ian Mutua", "COM/B/1005/2023", "ian.mutua@student.mmust.ac.ke"),
    ("Diana Nekesa", "COM/B/1006/2023", "diana.nekesa@student.mmust.ac.ke"),
    ("Samuel Kariuki", "COM/B/1007/2023", "samuel.kariuki@student.mmust.ac.ke"),
    ("Vivian Anyango", "COM/B/1008/2023", "vivian.anyango@student.mmust.ac.ke"),
]

# Each entry has exactly one correct option. The examination engine shuffles both
# questions and options for every candidate, so the stored labels are irrelevant to
# the order a candidate sees.
QUESTIONS = [
    {
        "topic": "Software engineering fundamentals",
        "question": "Which statement best defines software engineering?",
        "options": [
            ("Writing code with no planning or documentation", False),
            ("A systematic, disciplined and quantifiable approach to software development and maintenance", True),
            ("Installing and repairing computer hardware", False),
            ("Using only the newest programming language for every project", False),
        ],
        "explanation": "Software engineering applies engineering principles to the entire software lifecycle, not just coding.",
        "difficulty": "easy",
    },
    {
        "topic": "Requirements engineering",
        "question": "Which technique is most appropriate for eliciting detailed requirements from stakeholders?",
        "options": [
            ("Deleting unclear requirements", False),
            ("Writing code before meeting users", False),
            ("Structured interviews and workshops", True),
            ("Ignoring user feedback", False),
        ],
        "explanation": "Interviews and workshops allow analysts to clarify needs, constraints and expectations directly with stakeholders.",
        "difficulty": "easy",
    },
    {
        "topic": "Requirements engineering",
        "question": "Which of the following is a functional requirement for a library system?",
        "options": [
            ("The system shall allow a librarian to register a new member.", True),
            ("The system shall respond within two seconds.", False),
            ("The system shall be available 99.9% of the time.", False),
            ("The system shall use TLS 1.3 for all connections.", False),
        ],
        "explanation": "A functional requirement describes a service or behaviour the system must provide.",
        "difficulty": "easy",
    },
    {
        "topic": "Requirements engineering",
        "question": "A requirement stating that the system must support 500 concurrent users is:",
        "options": [
            ("A functional requirement", False),
            ("A business constraint", False),
            ("A user story", False),
            ("A non-functional requirement", True),
        ],
        "explanation": "Concurrent-user capacity is a quality attribute, so it is a non-functional requirement.",
        "difficulty": "easy",
    },
    {
        "topic": "Software process models",
        "question": "Which sequence matches the classic Waterfall model?",
        "options": [
            ("Testing, design, requirements, implementation, deployment", False),
            ("Requirements, design, implementation, testing, deployment", True),
            ("Implementation, requirements, testing, design, deployment", False),
            ("Design, deployment, requirements, implementation, testing", False),
        ],
        "explanation": "Waterfall proceeds through requirements, design, implementation, testing and deployment in sequence.",
        "difficulty": "easy",
    },
    {
        "topic": "Software process models",
        "question": "What is a key characteristic of an incremental development model?",
        "options": [
            ("The entire product must be completed before any delivery", False),
            ("Requirements are frozen permanently at the start", False),
            ("The system is delivered in usable increments", True),
            ("Testing happens only after all increments are finished", False),
        ],
        "explanation": "Incremental delivery releases usable portions of the system and builds on them over time.",
        "difficulty": "medium",
    },
    {
        "topic": "Agile methods",
        "question": "Which is a Scrum artifact?",
        "options": [
            ("Class diagram", False),
            ("Gantt chart", False),
            ("Data-flow diagram", False),
            ("Product backlog", True),
        ],
        "explanation": "Scrum artifacts include the product backlog, sprint backlog and increment.",
        "difficulty": "easy",
    },
    {
        "topic": "Agile methods",
        "question": "A typical Scrum sprint lasts:",
        "options": [
            ("Two to four weeks", True),
            ("Six to twelve months", False),
            ("Exactly one day", False),
            ("One academic year", False),
        ],
        "explanation": "Sprints are short, time-boxed iterations, commonly two to four weeks.",
        "difficulty": "easy",
    },
    {
        "topic": "Agile methods",
        "question": "Which value is emphasised by the Agile Manifesto?",
        "options": [
            ("Comprehensive documentation over working software", False),
            ("Working software over comprehensive documentation", True),
            ("Contract negotiation over customer collaboration", False),
            ("Following a plan over responding to change", False),
        ],
        "explanation": "The manifesto values working software more highly than comprehensive documentation while still recognising documentation's value.",
        "difficulty": "medium",
    },
    {
        "topic": "Requirements modelling",
        "question": "In a use-case diagram, an actor represents:",
        "options": [
            ("A database table", False),
            ("A method inside a class", False),
            ("An external person or system that interacts with the system", True),
            ("A line of source code", False),
        ],
        "explanation": "Actors are external entities, such as users or other systems, that interact with the system boundary.",
        "difficulty": "easy",
    },
    {
        "topic": "UML and design",
        "question": "Which UML relationship represents inheritance between classes?",
        "options": [
            ("Association", False),
            ("Dependency", False),
            ("Aggregation", False),
            ("Generalization", True),
        ],
        "explanation": "Generalization is the UML relationship used for inheritance, drawn with a hollow triangle arrow.",
        "difficulty": "medium",
    },
    {
        "topic": "Software design",
        "question": "Coupling measures:",
        "options": [
            ("The degree of interdependence between modules", True),
            ("How closely related the responsibilities inside one module are", False),
            ("The number of users in a system", False),
            ("The speed of a database query", False),
        ],
        "explanation": "Low coupling means modules depend on each other as little as possible, making change easier.",
        "difficulty": "medium",
    },
    {
        "topic": "Software design",
        "question": "Cohesion is best described as:",
        "options": [
            ("The number of connections between separate systems", False),
            ("How strongly related and focused the responsibilities within a module are", True),
            ("The amount of network traffic generated", False),
            ("The process of deploying a release", False),
        ],
        "explanation": "High cohesion means a module has a single, well-focused purpose.",
        "difficulty": "medium",
    },
    {
        "topic": "SOLID principles",
        "question": "The Single Responsibility Principle states that a class should:",
        "options": [
            ("Have only one method", False),
            ("Be used by only one actor at runtime", False),
            ("Have one reason to change", True),
            ("Contain only static methods", False),
        ],
        "explanation": "A class should have one reason to change, meaning one cohesive responsibility.",
        "difficulty": "medium",
    },
    {
        "topic": "Design patterns",
        "question": "Which design pattern ensures that a class has only one instance and provides a global access point?",
        "options": [
            ("Observer", False),
            ("Adapter", False),
            ("Strategy", False),
            ("Singleton", True),
        ],
        "explanation": "The Singleton pattern controls instantiation so that only one object exists.",
        "difficulty": "medium",
    },
    {
        "topic": "Configuration management",
        "question": "What is the primary purpose of version control?",
        "options": [
            ("Track changes and support collaboration on source files", True),
            ("Compile source code automatically", False),
            ("Replace all software testing", False),
            ("Design the user interface", False),
        ],
        "explanation": "Version control records changes, supports branching and merging, and enables teams to collaborate safely.",
        "difficulty": "easy",
    },
    {
        "topic": "Software testing",
        "question": "Unit testing focuses on:",
        "options": [
            ("The complete deployed system", False),
            ("Individual components or functions in isolation", True),
            ("Only the user interface", False),
            ("Customer acceptance criteria", False),
        ],
        "explanation": "Unit tests verify the smallest testable pieces of code in isolation.",
        "difficulty": "easy",
    },
    {
        "topic": "Software testing",
        "question": "Black-box testing is based on:",
        "options": [
            ("Reading every line of source code", False),
            ("The internal database schema", False),
            ("Inputs, outputs and specified behaviour without internal implementation knowledge", True),
            ("The compiler's optimisation settings", False),
        ],
        "explanation": "Black-box testing checks behaviour against requirements without relying on internal code structure.",
        "difficulty": "medium",
    },
    {
        "topic": "Software testing",
        "question": "Why is regression testing performed after a change?",
        "options": [
            ("To measure developer productivity", False),
            ("To design new features", False),
            ("To replace acceptance testing", False),
            ("To ensure existing functionality has not been broken", True),
        ],
        "explanation": "Regression tests detect unintended side effects caused by modifications.",
        "difficulty": "easy",
    },
    {
        "topic": "Software testing",
        "question": "Acceptance testing is primarily intended to:",
        "options": [
            ("Confirm that the system meets agreed user and business requirements", True),
            ("Test individual private methods", False),
            ("Check source-code formatting", False),
            ("Measure CPU temperature", False),
        ],
        "explanation": "Acceptance testing validates the system against user needs and agreed criteria before release.",
        "difficulty": "medium",
    },
    {
        "topic": "DevOps and delivery",
        "question": "Continuous integration means:",
        "options": [
            ("Deploying every change directly to production without tests", False),
            ("Frequently integrating changes and running automated builds and tests", True),
            ("Writing all code in one large commit", False),
            ("Using only one developer on a project", False),
        ],
        "explanation": "CI detects integration problems early by automatically building and testing frequent changes.",
        "difficulty": "medium",
    },
    {
        "topic": "Software quality",
        "question": "Technical debt refers to:",
        "options": [
            ("Money owed for software licences", False),
            ("The number of unresolved bug reports", False),
            ("Short-term compromises that make future maintenance harder", True),
            ("A loan taken to buy servers", False),
        ],
        "explanation": "Technical debt is the future cost of choosing expedient solutions over maintainable ones.",
        "difficulty": "medium",
    },
    {
        "topic": "Project management",
        "question": "Risk management involves:",
        "options": [
            ("Ignoring all uncertain events", False),
            ("Only purchasing insurance", False),
            ("Assigning blame after a failure", False),
            ("Identifying, assessing and mitigating risks", True),
        ],
        "explanation": "Risk management proactively identifies threats and plans responses before they become problems.",
        "difficulty": "easy",
    },
    {
        "topic": "Project management",
        "question": "A Gantt chart is mainly used to show:",
        "options": [
            ("Project tasks and their schedule over time", True),
            ("Class inheritance relationships", False),
            ("Database normal forms", False),
            ("Network packet headers", False),
        ],
        "explanation": "Gantt charts display tasks, durations, dependencies and milestones across a timeline.",
        "difficulty": "easy",
    },
    {
        "topic": "Project management",
        "question": "COCOMO is a model used for:",
        "options": [
            ("Estimating software development effort and cost", True),
            ("Testing database transactions", False),
            ("Drawing state diagrams", False),
            ("Compressing source code", False),
        ],
        "explanation": "COCOMO estimates effort and cost from project size and cost drivers.",
        "difficulty": "medium",
    },
    {
        "topic": "Software maintenance",
        "question": "Maintainability is the ease with which software can be:",
        "options": [
            ("Sold to a new customer", False),
            ("Executed on any hardware without changes", False),
            ("Understood, corrected and modified", True),
            ("Converted into a paper document", False),
        ],
        "explanation": "Maintainability concerns how readily software can be understood, corrected and enhanced.",
        "difficulty": "medium",
    },
    {
        "topic": "Verification and validation",
        "question": "Which statement correctly distinguishes verification from validation?",
        "options": [
            ("Verification checks the product against user needs; validation checks code style", False),
            ("Verification is performed only by customers; validation only by developers", False),
            ("Verification and validation are identical activities", False),
            ("Verification asks whether we built the product right; validation asks whether we built the right product", True),
        ],
        "explanation": "Verification checks conformance to specifications, while validation checks fitness for the intended use.",
        "difficulty": "hard",
    },
    {
        "topic": "Software design",
        "question": "Refactoring is the process of:",
        "options": [
            ("Improving internal code structure without changing external behaviour", True),
            ("Adding as many features as possible before release", False),
            ("Rewriting the user manual", False),
            ("Replacing all tests with manual checks", False),
        ],
        "explanation": "Refactoring improves design and readability while preserving observable behaviour.",
        "difficulty": "medium",
    },
    {
        "topic": "Configuration management",
        "question": "Software configuration management is concerned with:",
        "options": [
            ("Designing the company logo", False),
            ("Identifying, controlling and tracking changes to software items", True),
            ("Only installing operating systems", False),
            ("Recruiting new developers", False),
        ],
        "explanation": "Configuration management controls versions, changes, baselines and releases of software items.",
        "difficulty": "medium",
    },
    {
        "topic": "Software process improvement",
        "question": "What is the main purpose of a post-implementation review?",
        "options": [
            ("To punish team members for mistakes", False),
            ("To add new requirements after deployment", False),
            ("To capture lessons learned and improve future projects", True),
            ("To remove all project documentation", False),
        ],
        "explanation": "Post-implementation reviews evaluate outcomes and identify improvements for future work.",
        "difficulty": "easy",
    },
]


def _get_or_create_user(db: Session, *, email: str, full_name: str, role: str) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(settings.seed_lecturer_password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        user.full_name = full_name
        user.role = role
        user.is_active = True
    return user


def seed() -> None:
    db = SessionLocal()
    try:
        lecturer = _get_or_create_user(
            db,
            email=LECTURER_EMAIL,
            full_name=LECTURER_NAME,
            role=UserRole.LECTURER.value,
        )
        lecturer.password_hash = hash_password(settings.seed_lecturer_password)
        if lecturer.lecturer_profile is None:
            db.add(
                LecturerProfile(
                    user_id=lecturer.id,
                    staff_number=LECTURER_STAFF_NUMBER,
                    phone=LECTURER_PHONE,
                    office=LECTURER_OFFICE,
                    department="Department of Computer Science",
                )
            )
        else:
            lecturer.lecturer_profile.staff_number = LECTURER_STAFF_NUMBER
            lecturer.lecturer_profile.phone = LECTURER_PHONE
            lecturer.lecturer_profile.office = LECTURER_OFFICE
        db.flush()

        course = db.scalar(select(Course).where(Course.code == COURSE_CODE))
        if course is None:
            course = Course(
                code=COURSE_CODE,
                title=COURSE_TITLE,
                school="School of Computing and Informatics",
                department="Department of Computer Science",
                description="Third-year Software Engineering course.",
                created_by=lecturer.id,
            )
            db.add(course)
            db.flush()
        else:
            course.title = COURSE_TITLE
            course.created_by = lecturer.id

        for full_name, registration_number, email in STUDENTS:
            student = db.scalar(select(User).where(User.registration_number == registration_number))
            if student is None:
                student = User(
                    full_name=full_name,
                    registration_number=registration_number,
                    email=email.lower(),
                    password_hash=hash_password(settings.seed_student_password),
                    role=UserRole.STUDENT.value,
                    is_active=True,
                )
                db.add(student)
                db.flush()
            else:
                student.full_name = full_name
                student.email = email.lower()
                student.is_active = True
            if student.student_profile is None:
                db.add(
                    StudentProfile(
                        user_id=student.id,
                        programme="BSc Computer Science",
                        admission_year=2023,
                    )
                )

        existing_questions = {
            question.question_text: question
            for question in db.scalars(select(Question).where(Question.course_id == course.id)).all()
        }
        for item in QUESTIONS:
            question = existing_questions.get(item["question"])
            if question is None:
                question = Question(
                    course_id=course.id,
                    created_by=lecturer.id,
                    topic=item["topic"],
                    question_text=item["question"],
                    explanation=item["explanation"],
                    difficulty=item["difficulty"],
                    is_active=True,
                )
                db.add(question)
                db.flush()
            else:
                question.topic = item["topic"]
                question.explanation = item["explanation"]
                question.difficulty = item["difficulty"]
                question.is_active = True
                for option in list(question.options):
                    db.delete(option)
                db.flush()
            for label, (text, is_correct) in zip("ABCD", item["options"]):
                db.add(
                    QuestionOption(
                        question_id=question.id,
                        label=label,
                        option_text=text,
                        is_correct=is_correct,
                    )
                )

        now = utcnow().replace(microsecond=0)
        exam = db.scalar(select(Examination).where(Examination.course_id == course.id))
        if exam is None:
            exam = Examination(
                course_id=course.id,
                created_by=lecturer.id,
                title="CSC 311 / BIT 310 Software Engineering CAT",
                academic_year="2026/2027",
                semester="I",
                instructions=(
                    "This is a computer-based examination for CSC 311 / BIT 310 Software Engineering. "
                    "Answer all 30 multiple-choice questions. Each question carries 1 mark, for a total "
                    "of 30 marks. The examination runs for 50 minutes from the moment you start. "
                    "Do not open other tabs, leave fullscreen, reload the page or use unauthorised "
                    "materials. Your answers are saved automatically. The server timer is authoritative."
                ),
                duration_minutes=50,
                starts_at=now - timedelta(minutes=5),
                closes_at=now + timedelta(days=14),
                question_count=30,
                marks_per_question=1,
                pass_mark_percentage=40,
                randomize_questions=True,
                randomize_options=True,
                status="published",
                results_released=False,
                grading_scale=[band.copy() for band in DEFAULT_GRADING_SCALE],
                published_at=now,
            )
            db.add(exam)
            db.flush()
        else:
            exam.duration_minutes = 50
            exam.question_count = 30
            exam.marks_per_question = 1
            exam.randomize_questions = True
            exam.randomize_options = True
            if exam.status == "draft":
                exam.status = "published"
                exam.published_at = now
            if exam.closes_at <= now:
                exam.closes_at = now + timedelta(days=14)
            if exam.starts_at > exam.closes_at:
                exam.starts_at = now - timedelta(minutes=5)

        get_settings_row(db)
        defaults = get_examination_defaults(db)
        defaults["default_duration_minutes"] = 50
        db.commit()

        print("Seed complete")
        print(f"Lecturer: {LECTURER_EMAIL} (staff {LECTURER_STAFF_NUMBER})")
        print(f"Course: {course.code} - {course.title}")
        print(f"Questions: {len(QUESTIONS)}")
        print(f"Examination: {exam.title} ({exam.duration_minutes} minutes, {exam.question_count} questions)")
        print(f"Students: {len(STUDENTS)} (password from SEED_STUDENT_PASSWORD)")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()
