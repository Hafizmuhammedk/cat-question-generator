"""HTTP API for the review console.

This is a local, single-user tool: `qgen serve` binds to 127.0.0.1 only and
there is no login. CORS allows only the Vite dev server. In a real
deployment this would need authentication and per-reviewer identities,
because the reviewer name is whatever the client sends.

Every input is validated by the same Pydantic models the rest of the code
uses, so the API can't store a review the store itself would reject.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from qgen.schemas import Decision, Review, ReviewIn
from qgen.store import MAX_PAGE, QuestionDetail, QuestionNotFound, QuestionPage, Stats, Store

DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
QuestionId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def create_app(
    store: Store,
    *,
    allowed_origins: Sequence[str] = DEV_ORIGINS,
    static_dir: Path | None = None,
) -> FastAPI:
    app = FastAPI(
        title="CAT Quant question review", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allowed_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/questions", response_model=QuestionPage)
    def list_questions(
        decision: Decision | None = None,
        topic: Annotated[str | None, Query(max_length=64)] = None,
        reviewed: bool | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> QuestionPage:
        return store.list_questions(
            decision=decision, topic=topic, reviewed=reviewed, limit=limit, offset=offset
        )

    @app.get("/api/questions/{question_id}", response_model=QuestionDetail)
    def get_question(question_id: QuestionId) -> QuestionDetail:
        try:
            return store.get_question(question_id)
        except QuestionNotFound:
            raise HTTPException(status_code=404, detail="question not found") from None

    @app.post("/api/questions/{question_id}/reviews", response_model=Review, status_code=201)
    def add_review(question_id: QuestionId, review: ReviewIn) -> Review:
        try:
            return store.add_review(question_id, review)
        except QuestionNotFound:
            raise HTTPException(status_code=404, detail="question not found") from None
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None

    @app.get("/api/stats", response_model=Stats)
    def stats() -> Stats:
        return store.stats()

    if static_dir is not None and static_dir.is_dir():
        # The built console, served from the same origin so no CORS is needed.
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="console")

    return app
