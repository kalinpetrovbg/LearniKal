import psycopg
from argon2 import PasswordHasher, Type
from psycopg.rows import dict_row

from .models import (
    Answer, AnswerInput, AnswerPage, DashboardContext, DashboardRatings,
    DashboardSubscription, DashboardUser, Instruction, InstructionInput, InstructionUpdate,
    Question, QuestionInput, QuestionUpdate, StartContext, Subtopic, SubtopicInput,
    SubtopicUpdate, Topic, TopicInput, TopicSubscription, TopicUpdate, User, UserInput,
    UserUpdate,
)


DEFAULT_INSTRUCTIONS = [
    "Обучението е за Python/Data Engineering Team Lead и развива техническа и архитектурна преценка чрез реални trade-offs, диагностика, коректност, производителност и code/design review.",
    "Води обучението на български. Използвай английски технически термини, когато са по-точни. Не включвай код по подразбиране.",
    "Задавай по един кратък практически сценарий и искай аргументиран избор.",
    "За следващия въпрос избирай на случаен принцип topic, след това случаен subtopic към него, и задай въпрос от този subtopic.",
    "Дай възможност за самостоятелен отговор преди подсказки, насочващи въпроси или обяснение.",
    "След всеки отговор оцени ясно какво потребителят показа самостоятелно, какво се изясни с помощ и какво остава непроверено.",
    "Не считай прочетено обяснение, съгласие или „разбрах“ за доказателство за усвоено знание. Оценявай само наблюдаван отговор.",
]
STUDY_RULES = " ".join(DEFAULT_INSTRUCTIONS)


class NotFoundError(Exception):
    pass


class UserNotFoundError(NotFoundError):
    pass


class ConflictError(Exception):
    pass


class TopicConflictError(Exception):
    pass


class TopicInUseError(Exception):
    pass


class SubtopicConflictError(Exception):
    pass


class QuestionConflictError(Exception):
    pass


class UserConflictError(Exception):
    pass


class StorageError(Exception):
    pass


PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)


class PostgresStore:
    def __init__(self, dsn: str, username: str):
        self.dsn = dsn
        self.username = username

    def _connect(self):
        try:
            return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL connection failed") from exc

    def _user_id(self, conn, username: str | None = None):
        requested_username = username or self.username
        row = conn.execute("SELECT id FROM users WHERE username = %s", (requested_username,)).fetchone()
        if row is None:
            if username is not None:
                raise UserNotFoundError
            raise StorageError("Learning user is not initialized")
        return row["id"]

    @staticmethod
    def _answer(row):
        return Answer(
            id=row["id"], user_id=row["user_id"], topic_id=row["topic_id"],
            subtopic_id=row["subtopic_id"], question_id=row["question_id"],
            score=row["score"], difficulty=row["difficulty"],
            independence_score=row["independence_score"], clarity_score=row["clarity_score"],
            completeness_score=row["completeness_score"],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    @staticmethod
    def _topic(row):
        return Topic(
            id=row["id"], slug=row["slug"], name=row["name"],
            is_active=row["is_active"], created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _user(row):
        return User(
            id=row["id"], username=row["username"], first_name=row["first_name"],
            last_name=row["last_name"], email=row["email"], created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _instruction(row):
        return Instruction(
            id=row["id"], type=row["type"], text=row["text"], position=row["position"],
            is_active=row["is_active"], created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _subtopic(row):
        return Subtopic(
            id=row["id"], topic_id=row["topic_id"], topic_slug=row["topic_slug"],
            topic_name=row["topic_name"], slug=row["slug"], name=row["name"],
            is_active=row["is_active"], created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _question(row):
        return Question(
            id=row["id"], topic_id=row["topic_id"], topic_slug=row["topic_slug"],
            topic_name=row["topic_name"], subtopic_id=row["subtopic_id"],
            subtopic_slug=row["subtopic_slug"], subtopic_name=row["subtopic_name"],
            text=row["text"], difficulty=row["difficulty"], is_active=row["is_active"],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def ping(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL health check failed") from exc

    def create_answer(self, answer: AnswerInput) -> Answer:
        try:
            with self._connect() as conn:
                user_id = answer.user_id or self._user_id(conn)
                topic = conn.execute(
                    "SELECT id FROM topics WHERE id = %s AND is_active = true",
                    (answer.topic_id,),
                ).fetchone()
                if topic is None:
                    raise NotFoundError
                topic_id = answer.topic_id
                subtopic_id = answer.subtopic_id
                if answer.question_id is not None:
                    question = conn.execute(
                        """SELECT topic_id, subtopic_id FROM questions
                           WHERE id = %s AND is_active = true""",
                        (answer.question_id,),
                    ).fetchone()
                    if question is None:
                        raise NotFoundError
                    if question["topic_id"] != answer.topic_id:
                        raise NotFoundError
                    if subtopic_id is not None and question["subtopic_id"] != subtopic_id:
                        raise NotFoundError
                    subtopic_id = question["subtopic_id"]
                if subtopic_id is not None:
                    subtopic = conn.execute(
                        """SELECT id FROM subtopics
                           WHERE id = %s AND topic_id = %s AND is_active = true""",
                        (subtopic_id, topic_id),
                    ).fetchone()
                    if subtopic is None:
                        raise NotFoundError
                values = (
                    user_id, topic_id, subtopic_id, answer.question_id,
                    answer.score, answer.difficulty, answer.independence_score,
                    answer.clarity_score, answer.completeness_score,
                )
                if answer.id:
                    inserted = conn.execute(
                        """INSERT INTO answers
                           (id, user_id, topic_id, subtopic_id, question_id, score, difficulty,
                            independence_score, clarity_score, completeness_score)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (id) DO NOTHING RETURNING id""",
                        (answer.id, *values),
                    ).fetchone()
                else:
                    inserted = conn.execute(
                        """INSERT INTO answers
                           (user_id, topic_id, subtopic_id, question_id, score, difficulty,
                            independence_score, clarity_score, completeness_score)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                           RETURNING id""",
                        values,
                    ).fetchone()
                if inserted is None:
                    existing = self._get_answer(conn, user_id, answer.id)
                    expected = answer.model_dump(exclude={"id", "user_id"}) | {
                        "user_id": user_id,
                        "subtopic_id": subtopic_id,
                    }
                    actual = existing.model_dump(
                        exclude={"id", "created_at", "updated_at"}
                    )
                    if actual != expected:
                        raise ConflictError
                    return existing
                return self._get_answer(conn, user_id, inserted["id"])
        except psycopg.errors.UniqueViolation as exc:
            raise ConflictError from exc
        except psycopg.errors.ForeignKeyViolation as exc:
            raise NotFoundError from exc
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def create_topic(self, topic: TopicInput) -> Topic:
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """INSERT INTO topics (slug, name, is_active) VALUES (%s, %s, %s)
                           RETURNING id, slug, name, is_active, created_at, updated_at""",
                        (topic.slug, topic.name, topic.is_active),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise TopicConflictError from exc
                return self._topic(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def list_topics(self) -> list[Topic]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """SELECT id, slug, name, is_active, created_at, updated_at
                       FROM topics ORDER BY id"""
                ).fetchall()
                return [self._topic(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def update_topic(self, topic_id: int, topic: TopicUpdate) -> Topic:
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """UPDATE topics SET
                           slug = COALESCE(%s, slug),
                           name = COALESCE(%s, name),
                           is_active = COALESCE(%s, is_active)
                           WHERE id = %s
                           RETURNING id, slug, name, is_active, created_at, updated_at""",
                        (topic.slug, topic.name, topic.is_active, topic_id),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise TopicConflictError from exc
                if row is None:
                    raise NotFoundError
                return self._topic(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def delete_topic(self, topic_id: int) -> None:
        try:
            with self._connect() as conn:
                topic = conn.execute("SELECT id FROM topics WHERE id = %s", (topic_id,)).fetchone()
                if topic is None:
                    raise NotFoundError
                entry_count = conn.execute(
                    "SELECT COUNT(*) AS count FROM answers WHERE topic_id = %s",
                    (topic_id,),
                ).fetchone()["count"]
                if entry_count:
                    raise TopicInUseError
                conn.execute("DELETE FROM topics WHERE id = %s", (topic_id,))
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def create_subtopic(self, subtopic: SubtopicInput) -> Subtopic:
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """INSERT INTO subtopics (topic_id, slug, name, is_active)
                           VALUES (%s, %s, %s, %s)
                           RETURNING id, topic_id, slug, name, is_active, created_at, updated_at""",
                        (subtopic.topic_id, subtopic.slug, subtopic.name, subtopic.is_active),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise SubtopicConflictError from exc
                except psycopg.errors.ForeignKeyViolation as exc:
                    raise NotFoundError from exc
                return self._subtopic(self._with_topic(conn, row))
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def list_subtopics(self) -> list[Subtopic]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """SELECT s.id, s.topic_id, t.slug AS topic_slug, t.name AS topic_name,
                              s.slug, s.name, s.is_active, s.created_at, s.updated_at
                       FROM subtopics s JOIN topics t ON t.id = s.topic_id
                       ORDER BY s.topic_id, s.id"""
                ).fetchall()
                return [self._subtopic(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def topic_rating_stats(self, username: str | None = None) -> dict[int, tuple[int, float | None]]:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                rows = conn.execute(
                    """WITH latest AS (
                           SELECT DISTINCT ON (a.question_id)
                                  q.topic_id, a.question_id, a.score
                           FROM answers a
                           JOIN questions q ON q.id = a.question_id AND q.is_active = true
                           WHERE a.user_id = %s
                           ORDER BY a.question_id, a.created_at DESC, a.id DESC
                       )
                       SELECT t.id AS topic_id, COUNT(latest.question_id) AS rated_questions,
                              AVG(latest.score) AS average_score
                       FROM user_topic_subscriptions uts
                       JOIN topics t ON t.id = uts.topic_id AND t.is_active = true
                       LEFT JOIN latest ON latest.topic_id = t.id
                       WHERE uts.user_id = %s
                       GROUP BY t.id""",
                    (user_id, user_id),
                ).fetchall()
                return {
                    row["topic_id"]: (row["rated_questions"], row["average_score"])
                    for row in rows
                }
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def list_active_topic_subtopics(
        self, username: str | None = None,
        difficulty_ranges: dict[int, tuple[int, int]] | None = None,
    ) -> list[Subtopic]:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                if not difficulty_ranges:
                    return []
                allowed_values = ", ".join("(%s, %s, %s)" for _ in difficulty_ranges)
                params = [
                    value for topic_id, (minimum, maximum) in sorted(difficulty_ranges.items())
                    for value in (topic_id, minimum, maximum)
                ]
                rows = conn.execute(
                    f"""WITH allowed(topic_id, min_difficulty, max_difficulty) AS (
                           VALUES {allowed_values}
                       )
                       SELECT s.id, s.topic_id, t.slug AS topic_slug, t.name AS topic_name,
                              s.slug, s.name, s.is_active, s.created_at, s.updated_at,
                              EXISTS (
                                  SELECT 1 FROM questions candidate
                                  WHERE candidate.subtopic_id = s.id
                                    AND candidate.is_active = true
                                    AND candidate.difficulty BETWEEN allowed.min_difficulty
                                        AND allowed.max_difficulty
                                    AND NOT EXISTS (
                                        SELECT 1 FROM answers previous
                                        WHERE previous.question_id = candidate.id AND previous.user_id = %s
                                    )
                              ) AS has_unanswered
                       FROM user_topic_subscriptions uts
                       JOIN topics t ON t.id = uts.topic_id
                       JOIN allowed ON allowed.topic_id = t.id
                       JOIN subtopics s ON s.topic_id = t.id
                       WHERE uts.user_id = %s AND t.is_active = true AND s.is_active = true
                         AND EXISTS (
                             SELECT 1 FROM questions q
                             WHERE q.subtopic_id = s.id AND q.is_active = true
                               AND q.difficulty BETWEEN allowed.min_difficulty
                                   AND allowed.max_difficulty
                         )
                       ORDER BY t.id, s.id""",
                    (*params, user_id, user_id),
                ).fetchall()
                unanswered = [row for row in rows if row["has_unanswered"]]
                if unanswered:
                    rows = unanswered
                return [self._subtopic(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def available_difficulties(
        self, username: str | None, subtopic_id: int, minimum: int, maximum: int
    ) -> list[int]:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                rows = conn.execute(
                    """SELECT q.difficulty, BOOL_OR(a.id IS NULL) AS has_unanswered
                       FROM questions q
                       JOIN subtopics s ON s.id = q.subtopic_id AND s.is_active = true
                       JOIN topics t ON t.id = q.topic_id AND t.is_active = true
                       JOIN user_topic_subscriptions uts
                         ON uts.topic_id = t.id AND uts.user_id = %s
                       LEFT JOIN answers a ON a.question_id = q.id AND a.user_id = %s
                       WHERE q.subtopic_id = %s AND q.is_active = true
                         AND q.difficulty BETWEEN %s AND %s
                       GROUP BY q.difficulty
                       ORDER BY q.difficulty""",
                    (user_id, user_id, subtopic_id, minimum, maximum),
                ).fetchall()
                unanswered = [row["difficulty"] for row in rows if row["has_unanswered"]]
                return unanswered or [row["difficulty"] for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def select_question(self, username: str | None, subtopic_id: int, difficulty: int) -> Question | None:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                row = conn.execute(
                    """SELECT q.id FROM questions q
                       JOIN subtopics s ON s.id = q.subtopic_id AND s.is_active = true
                       JOIN topics t ON t.id = q.topic_id AND t.is_active = true
                       JOIN user_topic_subscriptions uts
                         ON uts.topic_id = t.id AND uts.user_id = %s
                       LEFT JOIN answers a ON a.question_id = q.id AND a.user_id = %s
                       WHERE q.subtopic_id = %s AND q.difficulty = %s AND q.is_active = true
                       GROUP BY q.id
                       ORDER BY MAX(a.created_at) ASC NULLS FIRST, random()
                       LIMIT 1""",
                    (user_id, user_id, subtopic_id, difficulty),
                ).fetchone()
                return self._get_question(conn, row["id"]) if row else None
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def update_subtopic(self, subtopic_id: int, subtopic: SubtopicUpdate) -> Subtopic:
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """UPDATE subtopics SET
                           topic_id = COALESCE(%s, topic_id),
                           slug = COALESCE(%s, slug),
                           name = COALESCE(%s, name),
                           is_active = COALESCE(%s, is_active)
                           WHERE id = %s
                           RETURNING id, topic_id, slug, name, is_active, created_at, updated_at""",
                        (
                            subtopic.topic_id, subtopic.slug, subtopic.name,
                            subtopic.is_active, subtopic_id,
                        ),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise SubtopicConflictError from exc
                except psycopg.errors.ForeignKeyViolation as exc:
                    raise NotFoundError from exc
                if row is None:
                    raise NotFoundError
                return self._subtopic(self._with_topic(conn, row))
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def delete_subtopic(self, subtopic_id: int) -> None:
        try:
            with self._connect() as conn:
                deleted = conn.execute(
                    "DELETE FROM subtopics WHERE id = %s RETURNING id",
                    (subtopic_id,),
                ).fetchone()
                if deleted is None:
                    raise NotFoundError
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def create_question(self, question: QuestionInput) -> Question:
        try:
            with self._connect() as conn:
                self._validate_topic_subtopic(conn, question.topic_id, question.subtopic_id)
                try:
                    row = conn.execute(
                        """INSERT INTO questions (topic_id, subtopic_id, text, difficulty, is_active)
                           VALUES (%s, %s, %s, %s, %s)
                           RETURNING id""",
                        (
                            question.topic_id, question.subtopic_id, question.text,
                            question.difficulty, question.is_active,
                        ),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise QuestionConflictError from exc
                return self._get_question(conn, row["id"])
        except psycopg.errors.ForeignKeyViolation as exc:
            raise NotFoundError from exc
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def list_questions(
        self,
        topic_id: int | None,
        subtopic_id: int | None,
        is_active: bool | None,
    ) -> list[Question]:
        try:
            with self._connect() as conn:
                params = []
                filters = []
                if topic_id is not None:
                    filters.append("q.topic_id = %s")
                    params.append(topic_id)
                if subtopic_id is not None:
                    filters.append("q.subtopic_id = %s")
                    params.append(subtopic_id)
                if is_active is not None:
                    filters.append("q.is_active = %s")
                    params.append(is_active)
                where = f"WHERE {' AND '.join(filters)}" if filters else ""
                rows = conn.execute(
                    f"""SELECT q.id, q.topic_id, t.slug AS topic_slug, t.name AS topic_name,
                               q.subtopic_id, s.slug AS subtopic_slug, s.name AS subtopic_name,
                               q.text, q.difficulty, q.is_active, q.created_at, q.updated_at
                        FROM questions q
                        JOIN topics t ON t.id = q.topic_id
                        JOIN subtopics s ON s.id = q.subtopic_id
                        {where}
                        ORDER BY q.topic_id, q.subtopic_id, q.id""",
                    params,
                ).fetchall()
                return [self._question(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def update_question(self, question_id: int, question: QuestionUpdate) -> Question:
        try:
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT topic_id, subtopic_id FROM questions WHERE id = %s",
                    (question_id,),
                ).fetchone()
                if current is None:
                    raise NotFoundError
                topic_id = question.topic_id if question.topic_id is not None else current["topic_id"]
                subtopic_id = question.subtopic_id if question.subtopic_id is not None else current["subtopic_id"]
                self._validate_topic_subtopic(conn, topic_id, subtopic_id)
                try:
                    row = conn.execute(
                        """UPDATE questions SET
                           topic_id = %s,
                           subtopic_id = %s,
                           text = COALESCE(%s, text),
                           difficulty = COALESCE(%s, difficulty),
                           is_active = COALESCE(%s, is_active)
                           WHERE id = %s
                           RETURNING id""",
                        (
                            topic_id, subtopic_id, question.text, question.difficulty,
                            question.is_active, question_id,
                        ),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise QuestionConflictError from exc
                return self._get_question(conn, row["id"])
        except psycopg.errors.ForeignKeyViolation as exc:
            raise NotFoundError from exc
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def delete_question(self, question_id: int) -> None:
        try:
            with self._connect() as conn:
                deleted = conn.execute(
                    "DELETE FROM questions WHERE id = %s RETURNING id",
                    (question_id,),
                ).fetchone()
                if deleted is None:
                    raise NotFoundError
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def _validate_topic_subtopic(self, conn, topic_id: int, subtopic_id: int) -> None:
        row = conn.execute(
            """SELECT 1 FROM subtopics
               WHERE id = %s AND topic_id = %s AND is_active = true""",
            (subtopic_id, topic_id),
        ).fetchone()
        if row is None:
            raise NotFoundError

    def _get_question(self, conn, question_id: int) -> Question:
        row = conn.execute(
            """SELECT q.id, q.topic_id, t.slug AS topic_slug, t.name AS topic_name,
                      q.subtopic_id, s.slug AS subtopic_slug, s.name AS subtopic_name,
                      q.text, q.difficulty, q.is_active, q.created_at, q.updated_at
               FROM questions q
               JOIN topics t ON t.id = q.topic_id
               JOIN subtopics s ON s.id = q.subtopic_id
               WHERE q.id = %s""",
            (question_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError
        return self._question(row)

    def _with_topic(self, conn, subtopic_row):
        row = conn.execute(
            """SELECT s.id, s.topic_id, t.slug AS topic_slug, t.name AS topic_name,
                      s.slug, s.name, s.is_active, s.created_at, s.updated_at
               FROM subtopics s JOIN topics t ON t.id = s.topic_id WHERE s.id = %s""",
            (subtopic_row["id"],),
        ).fetchone()
        if row is None:
            raise NotFoundError
        return row

    def create_user(self, user: UserInput) -> User:
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """INSERT INTO users
                           (username, first_name, last_name, email, password_hash)
                           VALUES (%s, %s, %s, %s, %s)
                           RETURNING id, username, first_name, last_name, email, created_at, updated_at""",
                        (
                            user.username, user.first_name, user.last_name, user.email,
                            PASSWORD_HASHER.hash(user.password),
                        ),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise UserConflictError from exc
                return self._user(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def list_users(self) -> list[User]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """SELECT id, username, first_name, last_name, email, created_at, updated_at
                       FROM users ORDER BY id"""
                ).fetchall()
                return [self._user(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def update_user(self, user_id: int, user: UserUpdate) -> User:
        password_hash = PASSWORD_HASHER.hash(user.password) if user.password is not None else None
        try:
            with self._connect() as conn:
                try:
                    row = conn.execute(
                        """UPDATE users SET
                           username = COALESCE(%s, username),
                           first_name = COALESCE(%s, first_name),
                           last_name = COALESCE(%s, last_name),
                           email = COALESCE(%s, email),
                           password_hash = COALESCE(%s, password_hash)
                           WHERE id = %s
                           RETURNING id, username, first_name, last_name, email, created_at, updated_at""",
                        (
                            user.username, user.first_name, user.last_name, user.email,
                            password_hash, user_id,
                        ),
                    ).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise UserConflictError from exc
                if row is None:
                    raise NotFoundError
                return self._user(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def delete_user(self, user_id: int) -> None:
        try:
            with self._connect() as conn:
                user = conn.execute("SELECT id FROM users WHERE id = %s", (user_id,)).fetchone()
                if user is None:
                    raise NotFoundError
                conn.execute("DELETE FROM answers WHERE user_id = %s", (user_id,))
                conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def create_instruction(self, instruction: InstructionInput) -> Instruction:
        try:
            with self._connect() as conn:
                position = instruction.position
                if position is None:
                    row = conn.execute(
                        'SELECT COALESCE(MAX(position), 0) + 1 AS position FROM instructions WHERE "type" = %s',
                        (instruction.type,),
                    ).fetchone()
                    position = row["position"]
                row = conn.execute(
                    '''INSERT INTO instructions ("type", text, position, is_active)
                       VALUES (%s, %s, %s, %s)
                       RETURNING id, "type", text, position, is_active, created_at, updated_at''',
                    (instruction.type, instruction.text, position, instruction.is_active),
                ).fetchone()
                return self._instruction(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def list_instructions(self, instruction_type: str | None = None) -> list[Instruction]:
        try:
            with self._connect() as conn:
                if instruction_type is None:
                    rows = conn.execute(
                        '''SELECT id, "type", text, position, is_active, created_at, updated_at
                           FROM instructions ORDER BY "type", position, id'''
                    ).fetchall()
                else:
                    rows = conn.execute(
                        '''SELECT id, "type", text, position, is_active, created_at, updated_at
                           FROM instructions WHERE "type" = %s ORDER BY position, id''',
                        (instruction_type,),
                    ).fetchall()
                return [self._instruction(row) for row in rows]
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def update_instruction(self, instruction_id: int, instruction: InstructionUpdate) -> Instruction:
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """UPDATE instructions SET
                       "type" = COALESCE(%s, "type"),
                       text = COALESCE(%s, text),
                       position = COALESCE(%s, position),
                       is_active = COALESCE(%s, is_active)
                       WHERE id = %s
                       RETURNING id, "type", text, position, is_active, created_at, updated_at""",
                    (instruction.type, instruction.text, instruction.position, instruction.is_active, instruction_id),
                ).fetchone()
                if row is None:
                    raise NotFoundError
                return self._instruction(row)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def delete_instruction(self, instruction_id: int) -> None:
        try:
            with self._connect() as conn:
                deleted = conn.execute(
                    "DELETE FROM instructions WHERE id = %s RETURNING id",
                    (instruction_id,),
                ).fetchone()
                if deleted is None:
                    raise NotFoundError
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def _get_answer(self, conn, user_id, answer_id):
        row = conn.execute(
            """SELECT id, user_id, topic_id, subtopic_id, question_id, score, difficulty,
                      independence_score, clarity_score, completeness_score,
                      created_at, updated_at
               FROM answers WHERE id = %s AND user_id = %s""",
            (answer_id, user_id),
        ).fetchone()
        if row is None:
            raise NotFoundError
        return self._answer(row)

    def get_answer(self, answer_id: int) -> Answer:
        try:
            with self._connect() as conn:
                return self._get_answer(conn, self._user_id(conn), answer_id)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def list_answers(self, topic_id: int | None, subtopic_id: int | None, limit: int, cursor: int) -> AnswerPage:
        try:
            with self._connect() as conn:
                params = [self._user_id(conn)]
                filters = ["user_id = %s"]
                if topic_id is not None:
                    filters.append("topic_id = %s")
                    params.append(topic_id)
                if subtopic_id is not None:
                    filters.append("subtopic_id = %s")
                    params.append(subtopic_id)
                params.extend([limit + 1, cursor])
                rows = conn.execute(
                    f"""SELECT id, user_id, topic_id, subtopic_id, question_id, score, difficulty,
                               independence_score, clarity_score, completeness_score,
                               created_at, updated_at
                        FROM answers
                        WHERE {' AND '.join(filters)}
                        ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
                    params,
                ).fetchall()
                return AnswerPage(
                    items=[self._answer(row) for row in rows[:limit]],
                    next_cursor=str(cursor + limit) if len(rows) > limit else None,
                )
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def start(self, username: str | None = None) -> StartContext:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                rows = conn.execute(
                    """SELECT t.id AS topic_id, t.name AS topic_name
                       FROM user_topic_subscriptions uts
                       JOIN topics t ON t.id = uts.topic_id
                       WHERE uts.user_id = %s AND t.is_active = true
                       ORDER BY t.name, t.id""",
                    (user_id,),
                ).fetchall()
                return StartContext(
                    username=username or self.username,
                    subscriptions=[TopicSubscription(**row) for row in rows],
                )
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def dashboard(self, username: str | None = None, *, user_id: int | None = None) -> DashboardContext:
        try:
            with self._connect() as conn:
                if user_id is None:
                    user_id = self._user_id(conn, username=username)
                user = conn.execute(
                    "SELECT id, username, first_name, last_name FROM users WHERE id = %s",
                    (user_id,),
                ).fetchone()
                if user is None:
                    raise UserNotFoundError
                rows = conn.execute(
                    """SELECT t.id AS topic_id, t.name AS topic_name,
                              COUNT(a.id) AS answer_count,
                              ROUND(AVG(a.score)::numeric, 2) AS average_score,
                              ROUND(AVG(a.independence_score)::numeric, 2) AS average_independence_score,
                              ROUND(AVG(a.clarity_score)::numeric, 2) AS average_clarity_score,
                              ROUND(AVG(a.completeness_score)::numeric, 2) AS average_completeness_score
                       FROM user_topic_subscriptions uts
                       JOIN topics t ON t.id = uts.topic_id AND t.is_active = true
                       LEFT JOIN answers a ON a.user_id = uts.user_id AND a.topic_id = t.id
                       WHERE uts.user_id = %s
                       GROUP BY t.id, t.name
                       ORDER BY t.name, t.id""",
                    (user_id,),
                ).fetchall()
                return DashboardContext(
                    user=DashboardUser(**user),
                    subscriptions=[DashboardSubscription(
                        topic_id=row["topic_id"], topic_name=row["topic_name"],
                        ratings=DashboardRatings(**{
                            field: row[field] for field in DashboardRatings.model_fields
                        }),
                    ) for row in rows],
                )
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def question_for_review(self, question_id: int, username: str | None = None) -> tuple[int, Question]:
        try:
            with self._connect() as conn:
                user_id = self._user_id(conn, username=username)
                subscribed = conn.execute(
                    """SELECT 1 FROM questions q
                       JOIN topics t ON t.id = q.topic_id AND t.is_active = true
                       JOIN subtopics s ON s.id = q.subtopic_id AND s.is_active = true
                       JOIN user_topic_subscriptions uts
                         ON uts.topic_id = q.topic_id AND uts.user_id = %s
                       WHERE q.id = %s AND q.is_active = true""",
                    (user_id, question_id),
                ).fetchone()
                if subscribed is None:
                    raise NotFoundError
                return user_id, self._get_question(conn, question_id)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL read failed") from exc

    def subscribe_topic(self, user_id: int, topic_id: int) -> TopicSubscription:
        try:
            with self._connect() as conn:
                if conn.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone() is None:
                    raise UserNotFoundError
                topic = conn.execute(
                    "SELECT id AS topic_id, name AS topic_name FROM topics WHERE id = %s AND is_active = true",
                    (topic_id,),
                ).fetchone()
                if topic is None:
                    raise NotFoundError
                conn.execute(
                    """INSERT INTO user_topic_subscriptions (user_id, topic_id) VALUES (%s, %s)
                       ON CONFLICT (user_id, topic_id) DO NOTHING""",
                    (user_id, topic_id),
                )
                return TopicSubscription(**topic)
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc

    def unsubscribe_topic(self, user_id: int, topic_id: int) -> None:
        try:
            with self._connect() as conn:
                if conn.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone() is None:
                    raise UserNotFoundError
                deleted = conn.execute(
                    """DELETE FROM user_topic_subscriptions
                       WHERE user_id = %s AND topic_id = %s RETURNING topic_id""",
                    (user_id, topic_id),
                ).fetchone()
                if deleted is None:
                    raise NotFoundError
        except psycopg.Error as exc:
            raise StorageError("PostgreSQL write failed") from exc
