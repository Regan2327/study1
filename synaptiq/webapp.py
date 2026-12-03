"""Authenticated web application for the Synaptiq study workspace."""

from __future__ import annotations

import asyncio
import csv
import hmac
import io
import logging
import os
import secrets
import tempfile
import threading
import time
from concurrent.futures import Future
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from synaptiq.controller.import_queue import ImportJob, ImportQueue, JobState
from synaptiq.controller.study_controller import StudyController
from synaptiq.model.database import Database
from synaptiq.model.repository import Flashcard, Repository
from synaptiq.services.extractors import SUPPORTED, kind_for
from synaptiq.services.gemini_client import GeminiClient
from synaptiq.utils.exceptions import SynaptiqError

log = logging.getLogger("synaptiq.web")
STATIC_DIR = Path(__file__).with_name("static")
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_GENERATED_CARDS = 50
FINAL_JOB_STATES = {JobState.DONE, JobState.SKIPPED, JobState.FAILED}
LOGIN_WINDOW_SECONDS = 600
LOGIN_ATTEMPT_LIMIT = 10
_login_attempts: dict[str, list[float]] = {}
_login_attempts_lock = threading.Lock()


class LoginBody(BaseModel):
    password: str


class CourseBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class LectureBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)


class GenerateBody(BaseModel):
    course_id: int
    lecture_id: int | None = None
    count: int = Field(default=15, ge=1, le=MAX_GENERATED_CARDS)


class ReviewBody(BaseModel):
    recalled: bool


def _delete_import_temp(job: ImportJob) -> None:
    if job.state not in FINAL_JOB_STATES:
        return
    try:
        job.path.unlink(missing_ok=True)
        job.path.parent.rmdir()
    except OSError:
        log.warning("Could not remove temporary upload for job %s", job.id)


def _serialize_card(card: Flashcard, document_titles: dict[int, str]) -> dict[str, object]:
    state = card.state
    return {
        "id": card.id,
        "document_id": card.document_id,
        "source": document_titles.get(card.document_id, "Study deck") if card.document_id else "Study deck",
        "front": card.front,
        "back": card.back,
        "stability_days": state.stability_days,
        "difficulty": state.difficulty,
        "last_reviewed": state.last_reviewed.isoformat() if state.last_reviewed else None,
    }


def _course_exists(repo: Repository, course_id: int) -> bool:
    return any(existing_id == course_id for existing_id, _ in repo.list_courses())


def create_app() -> FastAPI:
    production = os.getenv("SYNAPTIQ_ENV") == "production"
    session_secret = os.getenv("SYNAPTIQ_SESSION_SECRET")
    if production and not session_secret:
        raise RuntimeError("SYNAPTIQ_SESSION_SECRET must be set in production.")
    if production and not os.getenv("SYNAPTIQ_PASSWORD"):
        raise RuntimeError("SYNAPTIQ_PASSWORD must be set in production.")
    session_secret = session_secret or secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db_path = Path(
            os.getenv("SYNAPTIQ_DB_PATH", Path.home() / ".synaptiq" / "synaptiq.db")
        )
        db = Database(db_path)
        try:
            repo = Repository(db)
            api_key = os.getenv("GEMINI_API_KEY")
            gemini = GeminiClient(api_key) if api_key else None
            app.state.db = db
            app.state.repo = repo
            app.state.gemini = gemini
            app.state.controller = StudyController(repo, gemini)
            app.state.imports = ImportQueue(repo, gemini, on_update=_delete_import_temp)
            yield
        finally:
            db.close()

    app = FastAPI(
        title="Synaptiq",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="synaptiq_session",
        max_age=12 * 60 * 60,
        same_site="lax",
        https_only=production,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'"
        )
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def require_login(request: Request) -> None:
        if request.session.get("authenticated") is not True:
            raise HTTPException(status_code=401, detail="Sign in to continue.")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/session")
    def session_status(request: Request) -> dict[str, bool]:
        return {
            "authenticated": request.session.get("authenticated") is True,
            "gemini_configured": request.app.state.gemini is not None,
        }

    @app.post("/api/login")
    def login(body: LoginBody, request: Request) -> dict[str, bool]:
        expected = os.getenv("SYNAPTIQ_PASSWORD")
        if not expected:
            raise HTTPException(status_code=503, detail="Site access is not configured.")
        address = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with _login_attempts_lock:
            recent = [
                attempt
                for attempt in _login_attempts.get(address, [])
                if now - attempt < LOGIN_WINDOW_SECONDS
            ]
            if len(recent) >= LOGIN_ATTEMPT_LIMIT:
                _login_attempts[address] = recent
                raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try later.")
        if not hmac.compare_digest(body.password.encode("utf-8"), expected.encode("utf-8")):
            with _login_attempts_lock:
                _login_attempts[address] = recent + [now]
            raise HTTPException(status_code=401, detail="Incorrect password.")
        with _login_attempts_lock:
            _login_attempts.pop(address, None)
        request.session.clear()
        request.session["authenticated"] = True
        return {"authenticated": True}

    @app.post("/api/logout")
    def logout(request: Request) -> dict[str, bool]:
        request.session.clear()
        return {"authenticated": False}

    @app.get("/api/library", dependencies=[Depends(require_login)])
    def library(request: Request) -> dict[str, object]:
        repo: Repository = request.app.state.repo
        courses = []
        for course_id, name in repo.list_courses():
            lectures = repo.list_lectures(course_id)
            documents = repo.list_documents(course_id=course_id)
            courses.append({
                "id": course_id,
                "name": name,
                "lectures": [
                    {"id": lecture.id, "number": lecture.number, "title": lecture.title}
                    for lecture in lectures
                ],
                "documents": [
                    {
                        "id": document.id,
                        "title": document.title,
                        "kind": document.kind,
                        "lecture_id": document.lecture_id,
                    }
                    for document in documents
                ],
            })
        return {"courses": courses}

    @app.post("/api/courses", dependencies=[Depends(require_login)], status_code=201)
    def create_course(body: CourseBody, request: Request) -> dict[str, object]:
        course_id = request.app.state.repo.get_or_create_course(body.name)
        return {"id": course_id, "name": " ".join(body.name.split())}

    @app.post(
        "/api/courses/{course_id}/lectures",
        dependencies=[Depends(require_login)],
        status_code=201,
    )
    def create_lecture(course_id: int, body: LectureBody, request: Request) -> dict[str, object]:
        repo: Repository = request.app.state.repo
        if not _course_exists(repo, course_id):
            raise HTTPException(status_code=404, detail="Course not found.")
        lecture_id = repo.find_or_create_lecture(course_id, body.title)
        lecture = next(item for item in repo.list_lectures(course_id) if item.id == lecture_id)
        return {
            "id": lecture.id,
            "course_id": lecture.course_id,
            "number": lecture.number,
            "title": lecture.title,
        }

    @app.post("/api/imports", dependencies=[Depends(require_login)], status_code=202)
    async def import_files(
        request: Request,
        files: Annotated[list[UploadFile], File()],
        course_name: Annotated[str, Form(min_length=1, max_length=100)],
        lecture_title: Annotated[str, Form(min_length=1, max_length=160)],
    ) -> dict[str, object]:
        repo: Repository = request.app.state.repo
        imports: ImportQueue = request.app.state.imports
        valid_files: list[tuple[UploadFile, str]] = []
        for upload in files:
            name = Path(upload.filename or "").name
            if not name or Path(name).suffix.lower() not in SUPPORTED:
                raise HTTPException(status_code=415, detail=f"Unsupported file: {name or 'unnamed'}")
            try:
                kind_for(name)
            except SynaptiqError as exc:
                raise HTTPException(status_code=415, detail=str(exc)) from exc
            valid_files.append((upload, name))
        if not valid_files:
            raise HTTPException(status_code=400, detail="Choose at least one supported file.")

        staged_files: list[tuple[Path, str]] = []
        total_size = 0
        try:
            for upload, name in valid_files:
                temp_dir = Path(tempfile.mkdtemp(prefix="synaptiq-upload-"))
                temp_path = temp_dir / name
                try:
                    with temp_path.open("wb") as target:
                        while block := await upload.read(1024 * 1024):
                            total_size += len(block)
                            if total_size > MAX_UPLOAD_BYTES:
                                raise HTTPException(
                                    status_code=413,
                                    detail="The combined upload exceeds the 100 MB limit.",
                                )
                            target.write(block)
                    staged_files.append((temp_path, name))
                except Exception:
                    temp_path.unlink(missing_ok=True)
                    temp_dir.rmdir()
                    raise
                finally:
                    await upload.close()
        except Exception:
            for temp_path, _ in staged_files:
                temp_path.unlink(missing_ok=True)
                temp_path.parent.rmdir()
            raise

        submitted_paths: set[Path] = set()
        try:
            course_id = repo.get_or_create_course(course_name)
            lecture_id = repo.find_or_create_lecture(course_id, lecture_title)
            created_jobs = []
            for temp_path, name in staged_files:
                created_jobs.append(
                    imports.submit(temp_path, lecture_id=lecture_id, source_path=name)
                )
                submitted_paths.add(temp_path)
        except Exception:
            for temp_path, _ in staged_files:
                if temp_path not in submitted_paths:
                    temp_path.unlink(missing_ok=True)
                    temp_path.parent.rmdir()
            raise
        return {
            "course_id": course_id,
            "lecture_id": lecture_id,
            "jobs": [
                {"id": job.id, "filename": job.path.name, "state": job.state.value}
                for job in created_jobs
            ]
        }

    @app.get("/api/jobs", dependencies=[Depends(require_login)])
    def import_jobs(request: Request) -> dict[str, object]:
        jobs = request.app.state.imports.jobs()
        return {
            "jobs": [
                {
                    "id": job.id,
                    "filename": job.path.name,
                    "state": job.state.value,
                    "message": job.message,
                }
                for job in jobs
            ]
        }

    @app.post("/api/cards/generate", dependencies=[Depends(require_login)])
    async def generate_cards(body: GenerateBody, request: Request) -> dict[str, int]:
        repo: Repository = request.app.state.repo
        controller: StudyController = request.app.state.controller
        if request.app.state.gemini is None:
            raise HTTPException(
                status_code=503,
                detail="Gemini is not configured. Add GEMINI_API_KEY in the hosting settings.",
            )
        if not _course_exists(repo, body.course_id):
            raise HTTPException(status_code=404, detail="Course not found.")
        if body.lecture_id is not None:
            if not any(item.id == body.lecture_id for item in repo.list_lectures(body.course_id)):
                raise HTTPException(status_code=404, detail="Lecture not found in this course.")
            documents = repo.list_documents(lecture_id=body.lecture_id)
        else:
            documents = repo.list_documents(course_id=body.course_id)
        if not documents:
            raise HTTPException(status_code=400, detail="Import materials before generating cards.")

        result: Future[int] = Future()
        controller.generate_cards(
            [document.id for document in documents],
            body.count,
            on_done=lambda count: result.set_result(int(count)),
            on_error=lambda error: result.set_exception(error),
        )
        try:
            count = await asyncio.wrap_future(result)
        except SynaptiqError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"created": count}

    @app.get("/api/cards", dependencies=[Depends(require_login)])
    def cards(request: Request) -> dict[str, object]:
        repo: Repository = request.app.state.repo
        deck = request.app.state.controller.next_cards(limit=20)
        documents = {item.id: item.title for item in repo.list_documents()}
        return {
            "cards": [_serialize_card(card, documents) for card in deck],
            "total_count": len(repo.load_cards()),
        }

    @app.get("/api/stats", dependencies=[Depends(require_login)])
    def study_stats(request: Request) -> dict[str, object]:
        return request.app.state.repo.review_stats()

    @app.post("/api/cards/{card_id}/review", dependencies=[Depends(require_login)])
    def review_card(card_id: int, body: ReviewBody, request: Request) -> dict[str, object]:
        repo: Repository = request.app.state.repo
        card = next((item for item in repo.load_cards() if item.id == card_id), None)
        if card is None:
            raise HTTPException(status_code=404, detail="Card not found.")
        updated = request.app.state.controller.record_answer(card, body.recalled)
        return {
            "id": updated.card_id,
            "stability_days": updated.stability_days,
            "difficulty": updated.difficulty,
            "last_reviewed": updated.last_reviewed.isoformat() if updated.last_reviewed else None,
        }

    @app.get("/api/export.csv", dependencies=[Depends(require_login)])
    def export_cards(request: Request) -> StreamingResponse:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["front", "back"])
        for card in request.app.state.repo.load_cards():
            writer.writerow([card.front, card.back])
        content = io.BytesIO(output.getvalue().encode("utf-8"))
        return StreamingResponse(
            content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="synaptiq-deck.csv"'},
        )

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


app = create_app()
