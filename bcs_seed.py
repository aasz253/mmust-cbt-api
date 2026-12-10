"""BCS course units: 30 MCQs each for BCS 311, BCS 315 and BCS 215.

Item format: (topic, question, correct_answer, [wrong, wrong, wrong], difficulty).
The correct answer is rotated through positions A-D by index when stored, so the
stored correct label is balanced instead of always being "A". The examination
engine additionally shuffles questions and options per candidate.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import utcnow
from app.models import Course, Examination, Question, QuestionOption, User
from app.services.grading import DEFAULT_GRADING_SCALE

BCS_COURSES = [
    ("BCS 311", "BCS 311 - Software Engineering", "Software Engineering course unit."),
    ("BCS 315", "BCS 315 - Automata Theory", "Automata Theory course unit."),
    ("BCS 215", "BCS 215 - Systems Analysis & Design", "Systems Analysis and Design course unit."),
]

# Each list MUST contain exactly 30 items.
BCS_QUESTIONS: dict[str, list[tuple]] = {
    "BCS 311": [
        ("Software engineering fundamentals", "Which statement best defines software engineering?", "A systematic, disciplined and quantifiable approach to software development and maintenance", ["Writing code with no planning or documentation", "Installing and repairing computer hardware", "Using only the newest programming language for every project"], "easy"),
        ("Requirements engineering", "Which technique is most appropriate for eliciting detailed requirements from stakeholders?", "Structured interviews and workshops", ["Deleting unclear requirements", "Writing code before meeting users", "Ignoring user feedback"], "easy"),
        ("Requirements engineering", "Which of the following is a functional requirement for a library system?", "The system shall allow a librarian to register a new member.", ["The system shall respond within two seconds.", "The system shall be available 99.9% of the time.", "The system shall use TLS 1.3 for all connections."], "easy"),
        ("Requirements engineering", "A requirement stating that the system must support 500 concurrent users is:", "A non-functional requirement", ["A functional requirement", "A business constraint", "A user story"], "easy"),
        ("Software process models", "Which sequence matches the classic Waterfall model?", "Requirements, design, implementation, testing, deployment", ["Testing, design, requirements, implementation, deployment", "Implementation, requirements, testing, design, deployment", "Design, deployment, requirements, implementation, testing"], "easy"),
        ("Software process models", "What is a key characteristic of an incremental development model?", "The system is delivered in usable increments", ["The entire product must be completed before any delivery", "Requirements are frozen permanently at the start", "Testing happens only after all increments are finished"], "medium"),
        ("Agile methods", "Which is a Scrum artifact?", "Product backlog", ["Class diagram", "Gantt chart", "Data-flow diagram"], "easy"),
        ("Agile methods", "A typical Scrum sprint lasts:", "Two to four weeks", ["Six to twelve months", "Exactly one day", "One academic year"], "easy"),
        ("Agile methods", "Which value is emphasised by the Agile Manifesto?", "Working software over comprehensive documentation", ["Comprehensive documentation over working software", "Contract negotiation over customer collaboration", "Following a plan over responding to change"], "medium"),
        ("Requirements modelling", "In a use-case diagram, an actor represents:", "An external person or system that interacts with the system", ["A database table", "A method inside a class", "A line of source code"], "easy"),
        ("UML and design", "Which UML relationship represents inheritance between classes?", "Generalization", ["Association", "Dependency", "Aggregation"], "medium"),
        ("Software design", "Coupling measures:", "The degree of interdependence between modules", ["How closely related the responsibilities inside one module are", "The number of users in a system", "The speed of a database query"], "medium"),
        ("Software design", "Cohesion is best described as:", "How strongly related and focused the responsibilities within a module are", ["The number of connections between separate systems", "The amount of network traffic generated", "The process of deploying a release"], "medium"),
        ("SOLID principles", "The Single Responsibility Principle states that a class should:", "Have one reason to change", ["Have only one method", "Be used by only one actor at runtime", "Contain only static methods"], "medium"),
        ("Design patterns", "Which design pattern ensures that a class has only one instance and provides a global access point?", "Singleton", ["Observer", "Adapter", "Strategy"], "medium"),
        ("Configuration management", "What is the primary purpose of version control?", "Track changes and support collaboration on source files", ["Compile source code automatically", "Replace all software testing", "Design the user interface"], "easy"),
        ("Software testing", "Unit testing focuses on:", "Individual components or functions in isolation", ["The complete deployed system", "Only the user interface", "Customer acceptance criteria"], "easy"),
        ("Software testing", "Black-box testing is based on:", "Inputs, outputs and specified behaviour without internal implementation knowledge", ["Reading every line of source code", "The internal database schema", "The compiler's optimisation settings"], "medium"),
        ("Software testing", "Why is regression testing performed after a change?", "To ensure existing functionality has not been broken", ["To measure developer productivity", "To design new features", "To replace acceptance testing"], "easy"),
        ("Software testing", "Acceptance testing is primarily intended to:", "Confirm that the system meets agreed user and business requirements", ["Test individual private methods", "Check source-code formatting", "Measure CPU temperature"], "medium"),
        ("DevOps and delivery", "Continuous integration means:", "Frequently integrating changes and running automated builds and tests", ["Deploying every change directly to production without tests", "Writing all code in one large commit", "Using only one developer on a project"], "medium"),
        ("Software quality", "Technical debt refers to:", "Short-term compromises that make future maintenance harder", ["Money owed for software licences", "The number of unresolved bug reports", "A loan taken to buy servers"], "medium"),
        ("Project management", "Risk management involves:", "Identifying, assessing and mitigating risks", ["Ignoring all uncertain events", "Only purchasing insurance", "Assigning blame after a failure"], "easy"),
        ("Project management", "A Gantt chart is mainly used to show:", "Project tasks and their schedule over time", ["Class inheritance relationships", "Database normal forms", "Network packet headers"], "easy"),
        ("Project management", "COCOMO is a model used for:", "Estimating software development effort and cost", ["Testing database transactions", "Drawing state diagrams", "Compressing source code"], "medium"),
        ("Software maintenance", "Maintainability is the ease with which software can be:", "Understood, corrected and modified", ["Sold to a new customer", "Executed on any hardware without changes", "Converted into a paper document"], "medium"),
        ("Verification and validation", "Which statement correctly distinguishes verification from validation?", "Verification asks whether we built the product right; validation asks whether we built the right product", ["Verification checks the product against user needs; validation checks code style", "Verification is performed only by customers; validation only by developers", "Verification and validation are identical activities"], "hard"),
        ("Software design", "Refactoring is the process of:", "Improving internal code structure without changing external behaviour", ["Adding as many features as possible before release", "Rewriting the user manual", "Replacing all tests with manual checks"], "medium"),
        ("Configuration management", "Software configuration management is concerned with:", "Identifying, controlling and tracking changes to software items", ["Designing the company logo", "Only installing operating systems", "Recruiting new developers"], "medium"),
        ("Software process improvement", "What is the main purpose of a post-implementation review?", "To capture lessons learned and improve future projects", ["To punish team members for mistakes", "To add new requirements after deployment", "To remove all project documentation"], "easy"),
    ],
    "BCS 315": [
        ("Finite Automata", "A DFA is defined by a 5-tuple (Q, d, q0, F, Sigma). What does q0 represent?", "Start state", ["Set of final states", "Set of all states", "Input alphabet"], "easy"),
        ("Regular Expressions", "Which of the following regular expressions matches strings starting with \"ab\"?", "ab(a+b)*", ["a*b*", "a|b", "(ab)*"], "easy"),
        ("Context-Free Grammars", "A CFG is defined by a 4-tuple (V, P, S). What does V represent?", "Set of non-terminal symbols", ["Set of terminal symbols", "Set of production rules", "Start symbol"], "easy"),
        ("Pushdown Automata", "A PDA is an NFA with an additional", "Stack", ["Queue", "Tape", "Counter"], "easy"),
        ("Pumping Lemma", "The pumping lemma for context-free languages states that any sufficiently long string in a CFL can be pumped in", "two segments", ["the first segment", "three segments", "four segments"], "hard"),
        ("Turing Machines", "A Turing machine has a", "Both a finite control and an infinite tape", ["Only a finite control with no tape", "Only an infinite tape with no control", "A finite queue processed by a PDA"], "easy"),
        ("Decidability", "The halting problem is", "undecidable", ["decidable", "partially decidable", "unknown"], "hard"),
        ("Complexity Theory", "P = NP if and only if", "P equals NP", ["P contains NP", "NP contains P", "P is different from NP"], "hard"),
        ("Grammars", "A grammar is in Chomsky Normal Form if every production is of the form A -> BC or A -> a, where", "A, B, C are non-terminals and a is a terminal", ["A, B, C are terminals and a is a non-terminal", "All productions must have exactly two non-terminals", "All productions must be right-linear"], "hard"),
        ("Finite Automata", "An epsilon transition in an NFA allows the automaton to", "Move to another state without consuming an input symbol", ["Read the whole input at once", "Enter a final state immediately", "Erase the input tape"], "medium"),
        ("Finite Automata", "Minimising a DFA produces a DFA that", "Accepts the same language with the fewest possible states", ["Accepts more strings than the original", "Has only one state", "Always has an epsilon transition"], "hard"),
        ("Regular Languages", "The union, intersection and concatenation of two regular languages are", "Regular languages", ["Context-free but not regular", "Undecidable", "Context-sensitive only"], "medium"),
        ("Regular Expressions", "By Arden's lemma, if R = Q + RP where P does not contain the empty string, then R =", "QP*", ["PQ*", "Q+P", "P*Q"], "hard"),
        ("Regular Expressions", "What is the Kleene star of the empty set?", "{epsilon}", ["The empty set", "{epsilon, epsilon}", "All finite strings"], "medium"),
        ("Context-Free Languages", "The language {a^n b^n | n >= 1} is", "Context-free but not regular", ["Regular", "Not context-free", "Undecidable"], "medium"),
        ("Context-Free Grammars", "A sentential form of a CFG is", "A string of terminals and non-terminals derivable from the start symbol", ["A string of terminals only", "A single production rule", "The set of final states"], "easy"),
        ("Context-Free Grammars", "A grammar is ambiguous if it has", "Two distinct parse trees (or leftmost derivations) for some string", ["No terminal symbols", "Only one production rule", "No start symbol"], "medium"),
        ("Pushdown Automata", "Acceptance by empty stack and acceptance by final state for PDAs are", "Equivalent", ["Completely unrelated", "Only equivalent for DFAs", "Never both possible"], "hard"),
        ("Pushdown Automata", "A deterministic PDA differs from a general PDA because it", "Cannot recognise all context-free languages, for example even-length palindromes", ["Uses no stack at all", "Accepts only regular languages", "Always runs in polynomial time on all inputs"], "hard"),
        ("Turing Machines", "A Turing machine accepts its input when it", "Enters a designated accept (halt) state", ["Empties its tape", "Reads the entire input twice", "Reaches the last cell of the tape"], "easy"),
        ("Decidability", "A language is decidable if there is a Turing machine that", "Halts on every input, accepting members and rejecting non-members", ["Accepts members and loops on non-members", "Never halts", "Uses only finite memory"], "medium"),
        ("Decidability", "A language is Turing-recognizable if there is a Turing machine that", "Accepts every member, and may loop or reject on non-members", ["Halts on every input", "Rejects every string", "Uses a pushdown stack"], "medium"),
        ("Decidability", "The Post Correspondence Problem is", "Undecidable", ["Decidable in polynomial time", "Regular", "Context-free"], "hard"),
        ("Complexity Theory", "A problem is in NP if a proposed solution can be", "Verified in polynomial time given a certificate", ["Solved in polynomial time always", "Verified only by a Turing machine with infinite tape", "Solved without any input"], "medium"),
        ("Complexity Theory", "The SAT problem is important in complexity theory because it was the first problem proved to be", "NP-complete (Cook-Levin theorem)", ["PSPACE-complete", "Decidable", "Regular"], "medium"),
        ("Complexity Theory", "A problem A reduces to B (A <=p B) means that", "Solving B efficiently would let us solve A efficiently", ["B is a subset of A", "A and B have the same alphabet", "B always runs faster than A"], "hard"),
        ("Grammars", "In a right-linear (regular) grammar, productions have the form", "A -> aB or A -> a", ["A -> BC or A -> a", "A -> aB and A -> B", "A -> alpha B beta"], "medium"),
        ("Finite Automata", "In a Mealy machine, the output on each transition depends on", "The current state and the input symbol", ["Only the final state", "Only the input length", "The stack contents"], "medium"),
        ("Pumping Lemma", "The pumping lemma for regular languages says that in any sufficiently long string", "A segment within the first p symbols can be pumped while staying in the language", ["Every symbol can simply be deleted", "The string must become empty", "The language becomes finite"], "hard"),
        ("Grammars", "In the Chomsky hierarchy, regular expressions and finite automata describe", "Type-3 (regular) languages", ["Type-0 (recursively enumerable) languages", "Type-1 (context-sensitive) languages", "Type-2 (context-free) languages"], "easy"),
    ],
    "BCS 215": [
        ("Requirements Engineering", "Which technique is most appropriate for eliciting requirements from stakeholders?", "Structured interviews and workshops", ["Writing code before meeting users", "Deleting unclear requirements", "Ignoring user feedback"], "easy"),
        ("Use Cases", "A use case describes", "The system functionality from a user perspective", ["The internal database schema", "The code implementation", "The network topology"], "easy"),
        ("Use Case Diagrams", "Actors in a use case diagram represent", "External people or systems", ["Database tables", "Methods inside a class", "Lines of source code"], "easy"),
        ("Software Development Life Cycle", "Which phase comes after requirements analysis in the classical Waterfall model?", "Design", ["Testing", "Implementation", "Maintenance"], "easy"),
        ("Software Prototyping", "Prototyping is most effective when", "Requirements are unclear or complex", ["Requirements are well understood", "The project is small", "The team is inexperienced"], "medium"),
        ("Design Methodologies", "Entity-Relationship diagrams are used for", "Database design", ["User interface design", "Algorithm design", "Network design"], "easy"),
        ("Design Patterns", "Which design pattern ensures a class has only one instance?", "Singleton", ["Factory", "Observer", "Strategy"], "easy"),
        ("Object-Oriented Design", "Encapsulation hides", "Implementation details", ["User interface", "Database schema", "Network configuration"], "easy"),
        ("Testing Strategies", "Unit testing focuses on", "Individual components or functions", ["The complete deployed system", "Only the user interface", "Customer acceptance criteria"], "easy"),
        ("System Maintenance", "Reverse engineering is performed during", "System maintenance and evolution", ["New system development", "Initial requirements gathering", "System deployment"], "medium"),
        ("Feasibility Study", "A feasibility study mainly assesses", "Technical, economic, schedule and operational viability", ["Only the programming language", "Only the office location", "Only staff holidays"], "easy"),
        ("Requirements Engineering", "What is the main purpose of a Software Requirements Specification (SRS)?", "To document the agreed functional and non-functional requirements", ["To store the compiled source code", "To replace user testing", "To define the network cabling"], "easy"),
        ("Data Flow Diagrams", "A level-0 data flow diagram (context diagram) shows", "The whole system as a single process interacting with external entities", ["Every function in the code", "The database tables only", "Individual lines of code"], "medium"),
        ("Data Flow Diagrams", "A data dictionary is used to", "Define the meaning and composition of data flows, stores and elements", ["Store user passwords", "Compile programs", "Draw network diagrams"], "medium"),
        ("Design Principles", "A module has high cohesion when", "Its elements are closely related and work towards one purpose", ["It has many dependencies", "It performs many unrelated tasks", "It has no documentation"], "medium"),
        ("Design Principles", "Low coupling between modules is desirable because it", "Localises the effect of changes within a module", ["Makes modules longer", "Removes the need for testing", "Increases duplicate code"], "medium"),
        ("Design Methodologies", "An IPO chart describes a module in terms of", "Inputs, processing and outputs", ["Internet protocol options", "Internal procedure ownership", "Input price optimisation"], "easy"),
        ("Systems Analysis", "The main output of systems analysis is", "A logical specification of what the new system must do", ["The finished executable program", "The hardware purchase invoice", "The office floor plan"], "easy"),
        ("Requirements Engineering", "JAD stands for", "Joint Application Development", ["Java Application Deployment", "Joint Analysis Documentation", "Junior Analyst Duties"], "easy"),
        ("CASE Tools", "Computer-Aided Software Engineering (CASE) tools primarily help analysts and designers to", "Automate and document analysis, design and code generation tasks", ["Replace all human judgement", "Repair hardware faults", "Remove the need for requirements"], "easy"),
        ("Database Design", "First Normal Form (1NF) requires that tables contain", "No repeating groups or multi-valued attributes", ["At least five columns", "Only numeric data", "No primary keys"], "medium"),
        ("Database Design", "A primary key is a column or set of columns that", "Uniquely identifies each row in a table", ["Can be null in every row", "Duplicates in all rows", "Stores only passwords"], "easy"),
        ("Database Design", "A foreign key in one table", "References the primary key of another table", ["Encrypts the whole database", "Must be the first column", "Cannot be null"], "easy"),
        ("Human-Computer Interaction", "According to Nielsen's heuristics, 'visibility of system status' means the system should", "Keep users informed about what is happening through appropriate feedback", ["Hide all progress information", "Show only errors", "Never display messages"], "medium"),
        ("Testing Strategies", "Alpha testing is", "Testing by the development team in the laboratory environment", ["Testing by the general public", "Testing of hardware only", "The final step after deployment"], "medium"),
        ("Testing Strategies", "Beta testing is", "Testing by real users in their own working environment", ["Testing only by programmers", "Acceptance of invoices", "Testing without any users"], "medium"),
        ("Testing Strategies", "Boundary value analysis focuses test cases on", "Input values at or near the boundaries of valid ranges", ["Only the maximum possible values", "Random invalid data only", "The user interface colours"], "hard"),
        ("Configuration Management", "The main purpose of configuration management is to", "Identify, control and track versions and changes to software items", ["Delete old documentation", "Avoid all changes after coding", "Replace testing"], "easy"),
        ("System Maintenance", "Corrective maintenance means", "Fixing defects discovered after the system is in use", ["Adding completely new features", "Upgrading hardware daily", "Rewriting the system from scratch yearly"], "easy"),
        ("System Maintenance", "Re-engineering a legacy system involves", "Reverse engineering it and then forward engineering a restructured system", ["Only documenting it", "Deleting it without replacement", "Buying a new building"], "hard"),
    ],
}


def _rotated_options(correct: str, wrongs: list[str], index: int) -> list[tuple[str, bool]]:
    pos = index % 4
    opts = wrongs[:pos] + [correct] + wrongs[pos:]
    return [(text, text == correct) for text in opts]


def ensure_bcs(db: Session, lecturer: User) -> dict[str, int]:
    """Create/update the BCS courses, their 30 questions and published exams. Idempotent."""
    counts: dict[str, int] = {}
    now = utcnow().replace(microsecond=0)
    for code, title, description in BCS_COURSES:
        course = db.scalar(select(Course).where(Course.code == code))
        if course is None:
            course = Course(
                code=code, title=title,
                school="School of Computing and Informatics",
                department="Department of Computer Science",
                description=description, created_by=lecturer.id,
            )
            db.add(course)
            db.flush()
        else:
            course.title = title
            course.created_by = lecturer.id

        existing = {
            q.question_text: q
            for q in db.scalars(select(Question).where(Question.course_id == course.id)).all()
        }
        items = BCS_QUESTIONS[code]
        assert len(items) == 30, f"{code} must have 30 questions, has {len(items)}"
        for index, (topic, text, correct, wrongs, difficulty) in enumerate(items):
            question = existing.get(text)
            if question is None:
                question = Question(
                    course_id=course.id, created_by=lecturer.id, topic=topic,
                    question_text=text, explanation="", difficulty=difficulty,
                    question_type="mcq", marks=1, is_active=True,
                )
                db.add(question)
                db.flush()
            else:
                question.topic = topic
                question.difficulty = difficulty
                question.question_type = "mcq"
                question.marks = 1
                question.is_active = True
                for option in list(question.options):
                    db.delete(option)
                db.flush()
            for label, (otext, is_correct) in zip("ABCD", _rotated_options(correct, wrongs, index)):
                db.add(QuestionOption(
                    question_id=question.id, label=label,
                    option_text=otext, is_correct=is_correct,
                ))
        counts[code] = len(items)

        exam = db.scalar(select(Examination).where(Examination.course_id == course.id))
        if exam is None:
            exam = Examination(
                course_id=course.id, created_by=lecturer.id,
                title=f"{code} {title.split(' - ', 1)[-1]} CAT",
                academic_year="2026/2027", semester="I",
                instructions=(
                    f"This is a computer-based examination for {code}. Answer all 30 "
                    "multiple-choice questions. Each question carries 1 mark, for a total of "
                    "30 marks. The examination runs for 50 minutes from the moment you start. "
                    "Do not open other tabs, leave fullscreen, reload the page or use "
                    "unauthorised materials. Your answers are saved automatically. "
                    "The server timer is authoritative."
                ),
                duration_minutes=50,
                starts_at=now - timedelta(minutes=5),
                closes_at=now + timedelta(days=14),
                question_count=30, marks_per_question=1, pass_mark_percentage=40,
                randomize_questions=True, randomize_options=True,
                status="published", results_released=False,
                grading_scale=[band.copy() for band in DEFAULT_GRADING_SCALE],
                published_at=now,
            )
            db.add(exam)
            db.flush()
        else:
            exam.title = f"{code} {title.split(' - ', 1)[-1]} CAT"
            exam.question_count = 30
            exam.marks_per_question = 1
            exam.duration_minutes = 50
            exam.randomize_questions = True
            exam.randomize_options = True
            exam.status = "published"
            if not exam.published_at:
                exam.published_at = now
            if exam.closes_at <= now:
                exam.closes_at = now + timedelta(days=14)
            if exam.starts_at > exam.closes_at:
                exam.starts_at = now - timedelta(minutes=5)
    return counts
