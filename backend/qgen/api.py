"""HTTP API for the review console.

This is a local, single-user tool: `qgen serve` binds to 127.0.0.1 only and
there is no login. CORS allows only the Vite dev server. Binding to loopback
alone isn't enough, because a web page can rebind its own hostname to
127.0.0.1 and then call the API from the user's browser as "same origin". The
Host header check stops that: such a request still carries the page's
hostname. In a real
deployment this would need authentication and per-reviewer identities,
because the reviewer name is whatever the client sends.

Every input is validated by the same Pydantic models the rest of the code
uses, so the API can't store a review the store itself would reject.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from qgen.schemas import Decision, Review, ReviewIn
from qgen.store import (
    MAX_PAGE,
    InvalidReview,
    QuestionDetail,
    QuestionNotFound,
    QuestionPage,
    Stats,
    Store,
)

DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
LOCAL_HOSTS = ("127.0.0.1", "localhost")
# A review is a few KB even with an edited question attached.
MAX_BODY_BYTES = 256 * 1024
QuestionId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def create_app(
    store: Store,
    *,
    allowed_origins: Sequence[str] = DEV_ORIGINS,
    allowed_hosts: Sequence[str] = LOCAL_HOSTS,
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
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))

    @app.middleware("http")
    async def limit_body(request: Request, call_next) -> Response:
        if request.method == "POST":
            length = request.headers.get("content-length")
            if length is None:
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            if not length.isdigit() or int(length) > MAX_BODY_BYTES:
                return JSONResponse({"detail": "request body too large"}, status_code=413)
        return await call_next(request)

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
        except InvalidReview as error:
            raise HTTPException(status_code=422, detail=str(error)) from None

    @app.get("/api/stats", response_model=Stats)
    def stats() -> Stats:
        return store.stats()

    if static_dir is not None and static_dir.is_dir():
        # The built console, served from the same origin so no CORS is needed.
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="console")

    return app
