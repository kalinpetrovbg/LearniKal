import hmac
import os
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, status
from fastapi.responses import JSONResponse

from .models import (
    Answer, AnswerInput, AnswerPage, DashboardContext, Instruction, InstructionInput, InstructionType,
    InstructionUpdate, LearnerResponseInput, NextQuestionContext, Question, QuestionInput,
    QuestionUpdate, ReviewRequest, StartContext,
    Subtopic, SubtopicInput, SubtopicUpdate, Topic, TopicInput, TopicSubscription,
    TopicUpdate, User,
    UserInput, UserUpdate,
)
from .question_selection import EmptyQuestionCatalogError, QuestionSelectionService
from .postgres import (
    ConflictError, NotFoundError, PostgresStore, StorageError, UserNotFoundError,
    QuestionConflictError, SubtopicConflictError, TopicConflictError, TopicInUseError,
    UserConflictError,
)


app = FastAPI(title="LearniKal API", version="0.9.0", docs_url=None, redoc_url=None, openapi_url=None)


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    expected = os.getenv("LEARNIKAL_API_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="API key is not configured")
    if not x_api_key or not hmac.compare_digest(
        x_api_key.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid API key")


def get_store() -> PostgresStore:
    dsn = os.getenv("LEARNIKAL_DATABASE_URL")
    if not dsn:
        raise HTTPException(status_code=503, detail="PostgreSQL is not configured")
    return PostgresStore(dsn, os.getenv("LEARNIKAL_USERNAME", "kalin"))


@app.exception_handler(NotFoundError)
async def not_found_handler(_request, _exc):
    return JSONResponse(status_code=404, content={"detail": "Not found"})


@app.exception_handler(UserNotFoundError)
async def user_not_found_handler(_request, _exc):
    return JSONResponse(status_code=404, content={"detail": "Username not found"})


@app.exception_handler(ConflictError)
async def conflict_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Answer ID already exists with different content"})


@app.exception_handler(TopicConflictError)
async def topic_conflict_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Topic slug or name already exists"})


@app.exception_handler(TopicInUseError)
async def topic_in_use_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Topic has answers; disable it instead"})


@app.exception_handler(SubtopicConflictError)
async def subtopic_conflict_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Subtopic slug or name already exists for this topic"})


@app.exception_handler(QuestionConflictError)
async def question_conflict_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Question already exists for this subtopic"})


@app.exception_handler(UserConflictError)
async def user_conflict_handler(_request, _exc):
    return JSONResponse(status_code=409, content={"detail": "Username or email already exists"})


@app.exception_handler(StorageError)
async def storage_error_handler(_request, _exc):
    return JSONResponse(status_code=503, content={"detail": "PostgreSQL is unavailable"})


@app.exception_handler(EmptyQuestionCatalogError)
async def empty_question_catalog_handler(_request, _exc):
    return JSONResponse(
        status_code=409,
        content={"detail": "No active questions are available at the allowed difficulty for subscribed topics"},
    )


@app.get("/health")
def health(store: PostgresStore = Depends(get_store)) -> dict[str, str]:
    store.ping()
    return {"status": "ok"}


@app.get("/start", response_model=StartContext, dependencies=[Depends(require_api_key)])
def start(
    username: Annotated[str | None, Query(
        min_length=3, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$"
    )] = None,
    store: PostgresStore = Depends(get_store),
) -> StartContext:
    return store.start(username=username.lower() if username is not None else None)


@app.get("/dashboard", response_model=DashboardContext, dependencies=[Depends(require_api_key)])
def dashboard(
    username: Annotated[str | None, Query(
        min_length=3, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$"
    )] = None,
    store: PostgresStore = Depends(get_store),
) -> DashboardContext:
    return store.dashboard(username=username.lower() if username is not None else None)


@app.post("/answers", response_model=Answer, status_code=status.HTTP_201_CREATED,
          tags=["Answers"], dependencies=[Depends(require_api_key)])
def create_answer(payload: AnswerInput, store: PostgresStore = Depends(get_store)) -> Answer:
    return store.create_answer(payload)


@app.post("/topics", response_model=Topic, status_code=status.HTTP_201_CREATED, tags=["Topics"],
          dependencies=[Depends(require_api_key)])
def create_topic(payload: TopicInput, store: PostgresStore = Depends(get_store)) -> Topic:
    return store.create_topic(payload)


@app.get("/topics/list", response_model=list[Topic], tags=["Topics"],
         dependencies=[Depends(require_api_key)])
def list_topics(store: PostgresStore = Depends(get_store)) -> list[Topic]:
    return store.list_topics()


@app.patch("/topics/{topic_id}", response_model=Topic, tags=["Topics"],
           dependencies=[Depends(require_api_key)])
def update_topic(
    topic_id: Annotated[int, Path(ge=1)],
    payload: TopicUpdate,
    store: PostgresStore = Depends(get_store),
) -> Topic:
    return store.update_topic(topic_id, payload)


@app.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Topics"],
            dependencies=[Depends(require_api_key)])
def delete_topic(
    topic_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.delete_topic(topic_id)


@app.post("/subtopics", response_model=Subtopic, status_code=status.HTTP_201_CREATED,
          tags=["Topics"], dependencies=[Depends(require_api_key)])
def create_subtopic(payload: SubtopicInput, store: PostgresStore = Depends(get_store)) -> Subtopic:
    return store.create_subtopic(payload)


@app.get("/subtopics/list", response_model=list[Subtopic], tags=["Topics"],
         dependencies=[Depends(require_api_key)])
def list_subtopics(store: PostgresStore = Depends(get_store)) -> list[Subtopic]:
    return store.list_subtopics()


@app.patch("/subtopics/{subtopic_id}", response_model=Subtopic, tags=["Topics"],
           dependencies=[Depends(require_api_key)])
def update_subtopic(
    subtopic_id: Annotated[int, Path(ge=1)],
    payload: SubtopicUpdate,
    store: PostgresStore = Depends(get_store),
) -> Subtopic:
    return store.update_subtopic(subtopic_id, payload)


@app.delete("/subtopics/{subtopic_id}", status_code=status.HTTP_204_NO_CONTENT,
            tags=["Topics"], dependencies=[Depends(require_api_key)])
def delete_subtopic(
    subtopic_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.delete_subtopic(subtopic_id)


@app.post("/questions", response_model=Question, status_code=status.HTTP_201_CREATED,
          tags=["Questions"], dependencies=[Depends(require_api_key)])
def create_question(payload: QuestionInput, store: PostgresStore = Depends(get_store)) -> Question:
    return store.create_question(payload)


@app.post("/questions/next", response_model=NextQuestionContext, tags=["Questions"],
          dependencies=[Depends(require_api_key)])
def next_question(
    username: Annotated[str | None, Query(
        min_length=3, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$"
    )] = None,
    store: PostgresStore = Depends(get_store),
) -> NextQuestionContext:
    return QuestionSelectionService(store).select(username=username.lower() if username else None)


@app.post("/questions/{question_id}/response", response_model=ReviewRequest,
          tags=["Questions"], dependencies=[Depends(require_api_key)])
def prepare_response_for_review(
    question_id: Annotated[int, Path(ge=1)],
    payload: LearnerResponseInput,
    username: Annotated[str | None, Query(
        min_length=3, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]{2,39}$"
    )] = None,
    store: PostgresStore = Depends(get_store),
) -> ReviewRequest:
    normalized_username = username.lower() if username else store.username
    user_id, question = store.question_for_review(question_id, normalized_username)
    return ReviewRequest(review_text=(
        f"Оцени отговора на {normalized_username} за question_id={question.id} "
        f"(user_id={user_id}, topic_id={question.topic_id}, "
        f"subtopic_id={question.subtopic_id}, difficulty={question.difficulty}).\n"
        f"Въпрос: {question.text}\n"
        f"Отговор: {payload.text}\n"
        "Върни числовите оценки за POST /answers; не записвай текста на отговора."
    ))


@app.get("/questions/list", response_model=list[Question], tags=["Questions"],
         dependencies=[Depends(require_api_key)])
def list_questions(
    topic_id: Annotated[int | None, Query(ge=1)] = None,
    subtopic_id: Annotated[int | None, Query(ge=1)] = None,
    is_active: bool | None = None,
    store: PostgresStore = Depends(get_store),
) -> list[Question]:
    return store.list_questions(topic_id, subtopic_id, is_active)


@app.patch("/questions/{question_id}", response_model=Question, tags=["Questions"],
           dependencies=[Depends(require_api_key)])
def update_question(
    question_id: Annotated[int, Path(ge=1)],
    payload: QuestionUpdate,
    store: PostgresStore = Depends(get_store),
) -> Question:
    return store.update_question(question_id, payload)


@app.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT,
            tags=["Questions"], dependencies=[Depends(require_api_key)])
def delete_question(
    question_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.delete_question(question_id)


@app.post("/users", response_model=User, status_code=status.HTTP_201_CREATED, tags=["Users"],
          dependencies=[Depends(require_api_key)])
def create_user(payload: UserInput, store: PostgresStore = Depends(get_store)) -> User:
    return store.create_user(payload)


@app.get("/users/list", response_model=list[User], tags=["Users"],
         dependencies=[Depends(require_api_key)])
def list_users(store: PostgresStore = Depends(get_store)) -> list[User]:
    return store.list_users()


@app.put("/users/{user_id}/subscriptions/{topic_id}", response_model=TopicSubscription,
         tags=["Users"], dependencies=[Depends(require_api_key)])
def subscribe_topic(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> TopicSubscription:
    return store.subscribe_topic(user_id, topic_id)


@app.delete("/users/{user_id}/subscriptions/{topic_id}", status_code=status.HTTP_204_NO_CONTENT,
            tags=["Users"], dependencies=[Depends(require_api_key)])
def unsubscribe_topic(
    user_id: Annotated[int, Path(ge=1)],
    topic_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.unsubscribe_topic(user_id, topic_id)


@app.patch("/users/{user_id}", response_model=User, tags=["Users"], dependencies=[Depends(require_api_key)])
def update_user(
    user_id: Annotated[int, Path(ge=1)],
    payload: UserUpdate,
    store: PostgresStore = Depends(get_store),
) -> User:
    return store.update_user(user_id, payload)


@app.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Users"],
            dependencies=[Depends(require_api_key)])
def delete_user(
    user_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.delete_user(user_id)


@app.post("/instructions", response_model=Instruction, status_code=status.HTTP_201_CREATED,
          tags=["Instructions"], dependencies=[Depends(require_api_key)])
def create_instruction(
    payload: InstructionInput,
    store: PostgresStore = Depends(get_store),
) -> Instruction:
    return store.create_instruction(payload)


@app.get("/instructions/list", response_model=list[Instruction], tags=["Instructions"],
         dependencies=[Depends(require_api_key)])
def list_instructions(
    instruction_type: Annotated[InstructionType | None, Query(alias="type")] = None,
    store: PostgresStore = Depends(get_store),
) -> list[Instruction]:
    return store.list_instructions(instruction_type)


@app.patch("/instructions/{instruction_id}", response_model=Instruction, tags=["Instructions"],
           dependencies=[Depends(require_api_key)])
def update_instruction(
    instruction_id: Annotated[int, Path(ge=1)],
    payload: InstructionUpdate,
    store: PostgresStore = Depends(get_store),
) -> Instruction:
    return store.update_instruction(instruction_id, payload)


@app.delete("/instructions/{instruction_id}", status_code=status.HTTP_204_NO_CONTENT,
            tags=["Instructions"], dependencies=[Depends(require_api_key)])
def delete_instruction(
    instruction_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> None:
    store.delete_instruction(instruction_id)


@app.get("/answers/list", response_model=AnswerPage, tags=["Answers"],
         dependencies=[Depends(require_api_key)])
def list_answers(
    topic_id: Annotated[int | None, Query(ge=1)] = None,
    subtopic_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[int, Query(ge=0)] = 0,
    store: PostgresStore = Depends(get_store),
) -> AnswerPage:
    return store.list_answers(topic_id, subtopic_id, limit, cursor)


@app.get("/answers/{answer_id}", response_model=Answer, tags=["Answers"],
         dependencies=[Depends(require_api_key)])
def get_answer(
    answer_id: Annotated[int, Path(ge=1)],
    store: PostgresStore = Depends(get_store),
) -> Answer:
    return store.get_answer(answer_id)


# Public portal and separate session-authenticated browser routes.
from .web import install_browser

install_browser(app)
