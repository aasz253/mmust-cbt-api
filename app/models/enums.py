import enum


class UserRole(str, enum.Enum):
    STUDENT = "student"
    LECTURER = "lecturer"


class ExaminationStatus(str, enum.Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    CLOSED = "closed"


class AttemptStatus(str, enum.Enum):
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    TIMED_OUT = "timed_out"


class ViolationType(str, enum.Enum):
    FULLSCREEN_EXIT = "FULLSCREEN_EXIT"
    TAB_SWITCH = "TAB_SWITCH"
    WINDOW_BLUR = "WINDOW_BLUR"
    PAGE_RELOAD = "PAGE_RELOAD"
    UNEXPECTED_NAVIGATION = "UNEXPECTED_NAVIGATION"
    REPEATED_FULLSCREEN_EXIT = "REPEATED_FULLSCREEN_EXIT"
    CONNECTION_INTERRUPTION = "CONNECTION_INTERRUPTION"
    FAILED_SUBMISSION = "FAILED_SUBMISSION"
    CAMERA_NOT_ENABLED = "CAMERA_NOT_ENABLED"
    CAMERA_OFF = "CAMERA_OFF"
    SUSPICIOUS_ACTIVITY = "SUSPICIOUS_ACTIVITY"


class ViolationSeverity(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    REVIEWED = "reviewed"
    ESCALATED = "escalated"
