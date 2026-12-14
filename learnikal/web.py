"""Same-origin browser portal. The existing machine API remains key-only."""
import json
import os
import re
from uuid import UUID
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Path as ApiPath, Query, Request
from typing import Annotated
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .models import UserInput
from .postgres import UserConflictError
from .web_auth import BrowserStore, SESSION_SECONDS
from .web_lessons import Lessons
from . import recovery
from .accounts import Accounts
from .admin import Admin

ASSETS = Path(__file__).with_name("web_assets")
router = APIRouter(prefix="/web", include_in_schema=False)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def get_browser_store() -> BrowserStore:
    from .api import get_store
    return BrowserStore(get_store())


def web_origin() -> str:
    return os.getenv("LEARNIKAL_WEB_ORIGIN", "https://learnikal.com").rstrip("/")


def cookie_settings() -> tuple[str, bool]:
    origin = urlsplit(web_origin())
    local = origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1"}
    if origin.scheme != "https" and not local:
        raise HTTPException(503, "Browser origin misconfigured")
    return ("learnikal_session_dev", False) if local else ("__Host-learnikal_session", True)


def token_from(request: Request) -> str | None:
    name, _ = cookie_settings()
    value = request.cookies.get(name, "")
    return value if TOKEN.fullmatch(value) else None


def require_origin(request: Request) -> None:
    if request.headers.get("origin") != web_origin():
        raise HTTPException(403, "Invalid request origin")
    if request.headers.get("sec-fetch-site") not in (None, "same-origin"):
        raise HTTPException(403, "Invalid request origin")


async def json_body(request: Request) -> dict:
    require_origin(request)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")
    body = bytearray()
    maximum = (1100000 if request.url.path.startswith("/web/admin/resources/") else
               24000 if request.url.path.endswith(('/evaluate','/tutor')) else 8192)
    async for chunk in request.stream():
        if len(body) + len(chunk) > maximum:
            raise HTTPException(413, "Request too large")
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "Invalid request") from None
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid request")
    return payload


def ip_address(request: Request) -> str:
    # Uvicorn trusts forwarded headers only from its loopback reverse proxy.
    # Do not consume a client-controlled X-Forwarded-For header here.
    return request.client.host if request.client else "unknown"


def issue_cookie(token: str, status_code: int = 200) -> JSONResponse:
    name, secure = cookie_settings()
    response = JSONResponse({"ok": True}, status_code=status_code)
    response.set_cookie(name, token, max_age=SESSION_SECONDS, path="/",
                        secure=secure, httponly=True, samesite="strict")
    return response


def limit(store: BrowserStore, action: str, request: Request, identifier: str = "") -> None:
    if not store.limit(action, ip_address(request), identifier):
        raise HTTPException(429, "Too many attempts. Please try again later.", headers={"Retry-After": "600"})


def text_field(payload: dict, key: str, maximum: int) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not 1 <= len(value) <= maximum or "\x00" in value:
        raise HTTPException(400, "Check the supplied fields.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise HTTPException(400, "Check the supplied fields.") from None
    return value


@router.post("/register")
def register(request: Request, background: BackgroundTasks, payload: dict = Depends(json_body),
             store: BrowserStore = Depends(get_browser_store)):
    if set(payload) != {"username", "first_name", "last_name", "email", "password"}:
        raise HTTPException(400, "Check the supplied fields.")
    password = text_field(payload, "password", 200)
    if len(password) < 12 or password != password.strip():
        raise HTTPException(400, "Use at least 12 characters without leading or trailing spaces.")
    email = text_field(payload, "email", 320).strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Enter a valid email address.")
    try:
        user = UserInput(
            username=text_field(payload, "username", 40).strip(),
            first_name=text_field(payload, "first_name", 100),
            last_name=text_field(payload, "last_name", 100),
            email=email, password=password,
        )
    except ValidationError:
        raise HTTPException(400, "Check the supplied fields.") from None
    limit(store, "register", request)
    try:
        token = store.register(user, token_from(request))
    except UserConflictError:
        raise HTTPException(409, "Registration is unavailable with these details.") from None
    background.add_task(store.notify_registrations,web_origin())
    return issue_cookie(token, 201)


@router.post("/login")
def login(request: Request, payload: dict = Depends(json_body),
          store: BrowserStore = Depends(get_browser_store)):
    if set(payload) != {"identifier", "password"}:
        raise HTTPException(400, "Check the supplied fields.")
    identifier = text_field(payload, "identifier", 320).strip().lower()
    password = text_field(payload, "password", 200)
    if not identifier:
        raise HTTPException(400, "Enter your username or email.")
    limit(store, "login", request, identifier)
    token = store.login(identifier, password, token_from(request))
    if token is None:
        raise HTTPException(401, "Invalid username/email or password.")
    return issue_cookie(token)


def authenticated_user_id(request: Request, store: BrowserStore = Depends(get_browser_store)) -> int:
    token = token_from(request)
    user_id = store.session_user_id(token) if token else None
    if user_id is None:
        raise HTTPException(401, "Sign in to continue.")
    return user_id


def current_user_id(user_id: int = Depends(authenticated_user_id),
                    store: BrowserStore = Depends(get_browser_store)) -> int:
    if store.access_status(user_id)["state"]!="approved":
        raise HTTPException(403,"Account approval required.")
    return user_id


def administrator(user_id: int = Depends(current_user_id),
                  store: BrowserStore = Depends(get_browser_store)) -> int:
    if not store.access_status(user_id)["admin"]:
        raise HTTPException(403,"Administrator access required.")
    return user_id


@router.get("/session")
def session(user_id: int = Depends(authenticated_user_id),
            store: BrowserStore = Depends(get_browser_store)):
    access=store.access_status(user_id)
    if access["state"]!="approved":
        return {"access":access["state"],"verified":access["verified"],
                "mail_available":recovery.mail_enabled()}
    data=store.dashboard(user_id)
    if hasattr(data,"model_dump"):
        data=data.model_dump()
    return {**data,"access":"approved","admin":access["admin"]}


@router.get("/admin/content")
def content_overview(offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
                     actor: int = Depends(administrator),
                     store: BrowserStore = Depends(get_browser_store)):
    with Lessons(store.store).transaction(actor) as (conn, _):
        Accounts._admin(conn, actor)
        coverage = conn.execute(
            """SELECT t.name AS topic, count(DISTINCT p.subtopic_id) AS covered,
                      count(p.revision_id) AS available,
                      count(*) FILTER (WHERE p.difficulty=2) AS starter
               FROM topics t LEFT JOIN lesson_pool p ON p.topic_id=t.id
               WHERE t.is_active GROUP BY t.id ORDER BY t.name"""
        ).fetchall()
        items = conn.execute(
            """WITH reports AS (
                   SELECT w.revision_id, count(*) AS total,
                          string_agg(DISTINCT f.reason, ', ' ORDER BY f.reason) AS reasons
                   FROM content_report f JOIN web_learning_attempts w ON w.id=f.attempt_id
                   GROUP BY w.revision_id)
               SELECT r.id,r.question_id,r.prompt,r.revision,r.difficulty,s.state,
                      coalesce(f.total,0) AS reports, f.reasons
               FROM content_revision r JOIN content_status s ON s.id=r.id
               LEFT JOIN reports f ON f.revision_id=r.id
               WHERE r.language='en'
               ORDER BY (s.state IN ('retired','rejected')), reports DESC,r.id DESC
               LIMIT 21 OFFSET %s""", (offset,)
        ).fetchall()
        return {"coverage": coverage, "items": items[:20], "more": len(items)>20}


@router.post("/admin/content/{revision_id}")
def moderate_content(revision_id: Annotated[int, ApiPath(ge=1, le=9223372036854775807)],
                     payload: dict = Depends(json_body), actor: int = Depends(administrator),
                     store: BrowserStore = Depends(get_browser_store)):
    if set(payload) != {"action", "reason"} or payload["action"] not in ("retire", "reject"):
        raise HTTPException(400, "Invalid moderation action.")
    reason = text_field(payload, "reason", 500).strip()
    if not reason:
        raise HTTPException(400, "Give a reason for this decision.")
    with Lessons(store.store).transaction(actor) as (conn, _):
        Accounts._admin(conn, actor)
        conn.execute("SELECT id FROM content_revision WHERE id=%s FOR UPDATE", (revision_id,))
        row = conn.execute("SELECT state FROM content_status WHERE id=%s", (revision_id,)).fetchone()
        allowed = ("approved",) if payload["action"] == "retire" else ("draft", "validated")
        if not row or row["state"] not in allowed:
            raise HTTPException(409, "Revision unavailable. Refresh and retry.")
        conn.execute(
            """INSERT INTO content_decision(revision_id, actor, action, reason)
               VALUES (%s,%s,%s,%s)""",
            (revision_id, f"account-{actor}", payload["action"], reason),
        )
        return {"ok": True}


@router.get("/admin/accounts")
def admin_accounts(offset: Annotated[int, Query(ge=0,le=100000)] = 0,
                   actor: int = Depends(administrator),
                   store: BrowserStore = Depends(get_browser_store)):
    return Accounts(store.store).listing(actor,offset)


@router.post("/admin/accounts/{target}")
def admin_decide(target: Annotated[int,ApiPath(ge=1,le=2147483647)],
                 payload: dict = Depends(json_body),
                 actor: int = Depends(administrator),
                 store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"state"} or payload["state"] not in ("approved","blocked"):
        raise HTTPException(400,"Invalid account decision.")
    return Accounts(store.store).decide(actor,target,payload["state"])


@router.get("/admin/resources/{resource}")
def admin_resource(resource: str, offset: Annotated[int, Query(ge=0,le=1000000)] = 0,
                   search: Annotated[str,Query(max_length=100)] = "",
                   actor: int = Depends(administrator),
                   store: BrowserStore = Depends(get_browser_store)):
    return Admin(store.store).listing(actor,resource,offset,search)


@router.post("/admin/resources/{resource}/{action}")
def admin_mutation(resource: str,action: str,actor: int = Depends(administrator),
                   payload: dict = Depends(json_body),
                   store: BrowserStore = Depends(get_browser_store)):
    return Admin(store.store).mutate(actor,resource,action,payload)


@router.post("/admin/notifications/retry")
def admin_retry(background: BackgroundTasks,payload: dict = Depends(json_body),
                actor: int = Depends(administrator),
                store: BrowserStore = Depends(get_browser_store)):
    if payload:
        raise HTTPException(400,"Unexpected fields.")
    if not recovery.mail_enabled():
        raise HTTPException(503,"Email delivery is not configured.")
    background.add_task(store.notify_registrations,web_origin())
    return {"ok":True}


@router.get("/learning")
def learning(user_id: int = Depends(current_user_id),
             store: BrowserStore = Depends(get_browser_store)):
    return store.learning_overview(user_id)


@router.post("/topics/{topic_id}")
def change_subscription(
    topic_id: Annotated[int, ApiPath(ge=1, le=9223372036854775807)],
    payload: dict = Depends(json_body),
    user_id: int = Depends(current_user_id),
    store: BrowserStore = Depends(get_browser_store),
):
    if set(payload) != {"subscribed"} or type(payload["subscribed"]) is not bool:
        raise HTTPException(400, "Supply a subscription state.")
    store.set_subscription(user_id, topic_id, payload["subscribed"])
    return {"ok": True}


@router.post("/lesson/start")
def start_lesson(payload: dict = Depends(json_body),
                 user_id: int = Depends(current_user_id),
                 store: BrowserStore = Depends(get_browser_store)):
    if set(payload)-{"mode"} or payload.get("mode","adaptive") not in ("adaptive","review"):
        raise HTTPException(400,"Invalid learning mode.")
    return Lessons(store.store).start(user_id,payload.get("mode","adaptive"))


@router.post("/lesson/{attempt_id}/report")
def report_question(attempt_id: UUID, payload: dict = Depends(json_body),
                    user_id: int = Depends(current_user_id),
                    store: BrowserStore = Depends(get_browser_store)):
    if set(payload) != {"reason"} or payload["reason"] not in (
        "unclear", "incorrect", "difficulty", "coding", "language"
    ):
        raise HTTPException(400, "Select a report reason.")
    return Lessons(store.store).report(user_id, attempt_id, payload["reason"])


@router.post("/lesson/{attempt_id}/skip")
def skip_lesson(attempt_id: UUID, payload: dict = Depends(json_body),
                user_id: int = Depends(current_user_id),
                store: BrowserStore = Depends(get_browser_store)):
    if payload:
        raise HTTPException(400, "Unexpected fields.")
    return Lessons(store.store).skip(user_id,attempt_id)


@router.post("/lesson/{attempt_id}/evaluate")
def evaluate_lesson(attempt_id: UUID, payload: dict = Depends(json_body),
                    user_id: int = Depends(current_user_id),
                    store: BrowserStore = Depends(get_browser_store)):
    if set(payload)-{"text","language"} or "text" not in payload or payload.get("language") not in (None,"en","bg"):
        raise HTTPException(400, "Supply only the answer text and optional language.")
    answer = text_field(payload,"text",4000).strip()
    if not answer:
        raise HTTPException(400, "Write an answer first.")
    return Lessons(store.store).submit(user_id,attempt_id,answer,"en")


@router.post("/preferences")
def preferences(payload: dict = Depends(json_body),
                user_id: int = Depends(current_user_id),
                store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"daily_goal"} or type(payload["daily_goal"]) is not int or not 1<=payload["daily_goal"]<=10:
        raise HTTPException(400,"Daily goal must be between 1 and 10.")
    store.set_goal(user_id,payload["daily_goal"])
    return {"ok":True}


@router.post("/lesson/{attempt_id}/tutor")
def tutor(attempt_id: UUID, payload: dict = Depends(json_body),
          user_id: int = Depends(current_user_id),
          store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"mode","language","text","context"} or payload["mode"] not in (
        "hint","ask","explain","exercise") or payload["language"] not in ("en","bg"):
        raise HTTPException(400,"Invalid tutor request.")
    for key in ("text","context"):
        if not isinstance(payload[key],str) or len(payload[key])>2500 or "\x00" in payload[key]:
            raise HTTPException(400,"Tutor text too long or invalid.")
        if payload[key]:
            text_field(payload,key,2500)
    if payload["mode"] == "ask" and not payload["text"].strip():
        raise HTTPException(400,"Enter your question.")
    return Lessons(store.store).tutor(user_id,attempt_id,payload["mode"],"en",payload["text"],payload["context"])


@router.get("/account/profile")
def profile(user_id: int = Depends(current_user_id),
            store: BrowserStore = Depends(get_browser_store)):
    access=store.access_status(user_id)
    return {k:access[k] for k in ("username","first_name","last_name","email","verified","admin")} | {
        "verification_available":recovery.mail_enabled() and not access["verified"]}


@router.post("/account/password")
def change_password(request: Request, payload: dict = Depends(json_body),
                    user_id: int = Depends(current_user_id),
                    store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"current_password","new_password"}:
        raise HTTPException(400,"Check the supplied fields.")
    current=text_field(payload,"current_password",200)
    new=text_field(payload,"new_password",200)
    if len(new)<12 or new!=new.strip() or new==current:
        raise HTTPException(400,"Choose a different password of at least 12 characters without leading or trailing spaces.")
    limit(store,"password_change",request,str(user_id))
    if not store.change_password(user_id,token_from(request),current,new):
        raise HTTPException(401,"Current password is incorrect or session expired.")
    name,secure=cookie_settings()
    response=JSONResponse({"ok":True})
    response.delete_cookie(name,path="/",secure=secure,httponly=True,samesite="strict")
    return response


@router.get("/account/email")
def email_status(user_id: int = Depends(authenticated_user_id),
                 store: BrowserStore = Depends(get_browser_store)):
    return recovery.Recovery(store.store).status(user_id)


def account_language(payload):
    language=payload.get("language","en")
    if language not in ("en","bg"):
        raise HTTPException(400,"Invalid language.")
    return language


@router.post("/account/verify/request")
def verify_request(request: Request, background: BackgroundTasks,
                   payload: dict = Depends(json_body),
                   user_id: int = Depends(authenticated_user_id),
                   store: BrowserStore = Depends(get_browser_store)):
    if set(payload)-{"language"}:
        raise HTTPException(400,"Unexpected fields.")
    language=account_language(payload)
    limit(store,"verify_request",request,str(user_id))
    if not recovery.mail_enabled():
        raise HTTPException(503,"Email delivery is not configured.")
    issued=recovery.Recovery(store.store).request_verify(user_id)
    if issued:
        background.add_task(recovery.send_account_email,issued[0],"verify",issued[1],web_origin(),language)
    return {"ok":True}


@router.post("/account/reset/request")
def reset_request(request: Request, background: BackgroundTasks,
                  payload: dict = Depends(json_body),
                  store: BrowserStore = Depends(get_browser_store)):
    if set(payload)-{"email","language"} or "email" not in payload:
        raise HTTPException(400,"Supply your email address.")
    email=text_field(payload,"email",320).strip().lower()
    language=account_language(payload)
    if not recovery.EMAIL.fullmatch(email):
        raise HTTPException(400,"Enter a valid email address.")
    limit(store,"reset_request",request,email)
    if not recovery.mail_enabled():
        raise HTTPException(503,"Email delivery is not configured.")
    issued=recovery.Recovery(store.store).request_reset(email)
    if issued:
        background.add_task(recovery.send_account_email,issued[0],"reset",issued[1],web_origin(),language)
    # Identical response for an unknown, unverified or verified email.
    return {"ok":True}


def account_token(payload):
    token=text_field(payload,"token",43)
    if not TOKEN.fullmatch(token):
        raise HTTPException(400,"Invalid or expired link.")
    return token


@router.post("/account/verify/confirm")
def verify_confirm(request: Request, payload: dict = Depends(json_body),
                   store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"token"}:
        raise HTTPException(400,"Invalid link.")
    token=account_token(payload)
    limit(store,"verify_consume",request,token)
    if not recovery.Recovery(store.store).consume(token,"verify"):
        raise HTTPException(400,"Invalid or expired link.")
    return {"ok":True}


@router.post("/account/reset/confirm")
def reset_confirm(request: Request, payload: dict = Depends(json_body),
                  store: BrowserStore = Depends(get_browser_store)):
    if set(payload)!={"token","password"}:
        raise HTTPException(400,"Invalid request.")
    token=account_token(payload)
    password=text_field(payload,"password",200)
    if len(password)<12 or password!=password.strip():
        raise HTTPException(400,"Use at least 12 characters without leading or trailing spaces.")
    limit(store,"reset_consume",request,token)
    if not recovery.Recovery(store.store).consume(token,"reset",password):
        raise HTTPException(400,"Invalid or expired link.")
    name,secure=cookie_settings()
    response=JSONResponse({"ok":True})
    response.delete_cookie(name,path="/",secure=secure,httponly=True,samesite="strict")
    return response


@router.post("/logout")
def logout(request: Request, _payload: dict = Depends(json_body),
           store: BrowserStore = Depends(get_browser_store)):
    token = token_from(request)
    if token:
        store.logout(token)
    name, secure = cookie_settings()
    response = JSONResponse({"ok": True})
    response.delete_cookie(name, path="/", secure=secure, httponly=True, samesite="strict")
    return response


def install_browser(app: FastAPI) -> None:
    app.include_router(router)
    class PortalAssets(StaticFiles):
        async def get_response(self,path,scope):
            if path not in {"logo.svg","style.css","app.js","preferences.js","account.js","profile.js"}:
                return JSONResponse({"detail":"Not found"},status_code=404)
            return await super().get_response(path,scope)

    app.mount("/portal-assets", PortalAssets(directory=ASSETS), name="portal-assets")

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/portal-assets/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.scheme=="https":
            response.headers["Strict-Transport-Security"]="max-age=31536000"
        return response

    @app.get("/", include_in_schema=False)
    @app.get("/login", include_in_schema=False)
    @app.get("/register", include_in_schema=False)
    @app.get("/app", include_in_schema=False)
    def portal():
        return portal_file("index.html")

    @app.get("/profile",include_in_schema=False)
    def profile_portal(user_id: int = Depends(current_user_id)):
        return portal_file("profile.html")

    @app.get("/admin",include_in_schema=False)
    def admin_portal(actor: int = Depends(administrator)):
        return portal_file("admin.html")

    @app.get("/admin-assets/admin.js",include_in_schema=False)
    def admin_script(actor: int = Depends(administrator)):
        return FileResponse(ASSETS / "admin.js",media_type="application/javascript",
                            headers={"Cache-Control":"no-store"})

    @app.get("/forgot-password",include_in_schema=False)
    @app.get("/reset-password",include_in_schema=False)
    @app.get("/verify-email",include_in_schema=False)
    def account_portal():
        return portal_file("account.html")

    def portal_file(filename):
        return FileResponse(ASSETS / filename, headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
        })
