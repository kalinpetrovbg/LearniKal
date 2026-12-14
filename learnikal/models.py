from datetime import datetime
from typing import Literal

from .answer_policy import require_plain_answer

from pydantic import BaseModel, Field, field_validator, model_validator


class AnswerInput(BaseModel):
    id: int | None = Field(default=None, ge=1)
    user_id: int | None = Field(default=None, ge=1)
    topic_id: int = Field(ge=1)
    subtopic_id: int | None = Field(default=None, ge=1)
    question_id: int | None = Field(default=None, ge=1)
    score: int = Field(ge=0, le=5)
    difficulty: int = Field(ge=1, le=5)
    independence_score: int = Field(ge=1, le=5)
    clarity_score: int = Field(ge=1, le=5)
    completeness_score: int = Field(ge=1, le=5)


class Answer(AnswerInput):
    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime


class AnswerPage(BaseModel):
    items: list[Answer]
    next_cursor: str | None = None


class TopicInput(BaseModel):
    slug: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        return value.lower()

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value


class TopicUpdate(BaseModel):
    slug: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else value

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value

    @model_validator(mode="after")
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError("At least one topic field must be provided")
        return self


class Topic(TopicInput):
    id: int
    created_at: datetime
    updated_at: datetime


class SubtopicInput(BaseModel):
    topic_id: int = Field(ge=1)
    slug: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        return value.lower()

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value


class SubtopicUpdate(BaseModel):
    topic_id: int | None = Field(default=None, ge=1)
    slug: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else value

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value

    @model_validator(mode="after")
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError("At least one subtopic field must be provided")
        return self


class Subtopic(SubtopicInput):
    id: int
    topic_slug: str
    topic_name: str
    created_at: datetime
    updated_at: datetime


class QuestionInput(BaseModel):
    topic_id: int = Field(ge=1)
    subtopic_id: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=20000)
    difficulty: int = Field(ge=1, le=5)
    is_active: bool = True

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return require_plain_answer(value)


class QuestionUpdate(BaseModel):
    topic_id: int | None = Field(default=None, ge=1)
    subtopic_id: int | None = Field(default=None, ge=1)
    text: str | None = Field(default=None, min_length=1, max_length=20000)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    is_active: bool | None = None

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return require_plain_answer(value)

    @model_validator(mode="after")
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError("At least one question field must be provided")
        return self


class Question(QuestionInput):
    id: int
    topic_slug: str
    topic_name: str
    subtopic_slug: str
    subtopic_name: str
    created_at: datetime
    updated_at: datetime


class NextQuestionContext(BaseModel):
    question_id: int
    text: str
    topic_id: int
    topic_name: str
    subtopic_id: int
    subtopic_name: str
    difficulty: int = Field(ge=1, le=5)


class LearnerResponseInput(BaseModel):
    text: str = Field(min_length=1, max_length=20000)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value


class ReviewRequest(BaseModel):
    review_text: str


InstructionType = Literal["behavior", "plan", "knowledge", "handoff", "history", "patterns"]


class InstructionInput(BaseModel):
    type: InstructionType = "behavior"
    text: str = Field(min_length=1, max_length=250_000)
    position: int | None = Field(default=None, ge=1)
    is_active: bool = True

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value


class InstructionUpdate(BaseModel):
    type: InstructionType | None = None
    text: str | None = Field(default=None, min_length=1, max_length=250_000)
    position: int | None = Field(default=None, ge=1)
    is_active: bool | None = None

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value

    @model_validator(mode="after")
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError("At least one instruction field must be provided")
        return self


class Instruction(InstructionInput):
    id: int
    created_at: datetime
    updated_at: datetime


class UserInput(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$")
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.lower()

    @field_validator("first_name", "last_name", "email", "password")
    @classmethod
    def reject_blank_profile_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class UserUpdate(BaseModel):
    username: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$")
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, min_length=3, max_length=320)
    password: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else value

    @field_validator("first_name", "last_name", "email", "password")
    @classmethod
    def reject_blank_profile_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Must contain non-whitespace text")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else value

    @model_validator(mode="after")
    def require_update_field(self):
        if not self.model_fields_set:
            raise ValueError("At least one user field must be provided")
        return self


class User(BaseModel):
    id: int
    username: str
    first_name: str
    last_name: str
    email: str
    created_at: datetime
    updated_at: datetime


class StartContext(BaseModel):
    username: str
    subscriptions: list["TopicSubscription"] = Field(default_factory=list)


class TopicSubscription(BaseModel):
    topic_id: int
    topic_name: str


class DashboardUser(BaseModel):
    id: int
    username: str
    first_name: str
    last_name: str


class DashboardRatings(BaseModel):
    answer_count: int = Field(ge=0)
    average_score: float | None = None
    average_independence_score: float | None = None
    average_clarity_score: float | None = None
    average_completeness_score: float | None = None


class DashboardSubscription(TopicSubscription):
    ratings: DashboardRatings


class DashboardContext(BaseModel):
    user: DashboardUser
    subscriptions: list[DashboardSubscription] = Field(default_factory=list)
