"""Archie API: /api/design is instant (rules only); /api/analyze and /api/details call Claude."""
import time
from pathlib import Path
from threading import Lock

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from . import llm, rules
from .handoff import handoff
from .models import AnalyzeRequest, DesignRequest

app = FastAPI(title="Archie", description="System design sized to your numbers.")

MAX_BODY = 1_000_000  # bytes; a design with a full plan is well under this


class LimitBody:
    """Counts bytes as they arrive, so a missing or false Content-Length can't get around it."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        size = 0

        async def limited():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "That request is too large.")
            return message

        await self.app(scope, limited, send)


app.add_middleware(LimitBody)

LLM_CALLS_PER_HOUR = 30  # per IP
LLM_CALLS_PER_DAY = 200  # all visitors together: this is what caps the bill
_calls: list[tuple[float, str]] = []
_calls_lock = Lock()


def _limit(request: Request) -> None:
    # shortcut: in-memory limits, reset on restart and aren't shared between processes; move to Redis when running more than one
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    with _calls_lock:
        _calls[:] = [c for c in _calls if now - c[0] < 86400]
        if len(_calls) >= LLM_CALLS_PER_DAY:
            raise HTTPException(429, "Archie has used up today's Claude calls. The architecture, costs and prompt still work.")
        if sum(who == ip and now - t < 3600 for t, who in _calls) >= LLM_CALLS_PER_HOUR:
            raise HTTPException(429, "Hourly limit reached. Try again later.")
        _calls.append((now, ip))


def _call(fn, *args):
    try:
        return fn(*args)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    except anthropic.RateLimitError:
        raise HTTPException(429, "Claude is busy right now. Try again in a minute.")
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise HTTPException(500, "The server's Claude credentials are missing or invalid.")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Couldn't reach Claude. Try again.")
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Claude returned an error ({e.status_code}). Try again.")
    except TypeError as e:
        # the SDK raises a plain TypeError when no credentials are configured
        if "authentication" not in str(e):
            raise
        raise HTTPException(500, "The server has no Claude credentials. Set ANTHROPIC_API_KEY or run `ant auth login`.")


@app.post("/api/design")
def design(req: DesignRequest):
    d = rules.design(req.requirements, req.features, req.mode, req.current)
    return {"design": d, "prompt": handoff(req, d)}


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest, request: Request):
    _limit(request)
    return _call(llm.analyze, req)


@app.post("/api/details")
def details(req: DesignRequest, request: Request):
    _limit(request)
    d = rules.design(req.requirements, req.features, req.mode, req.current)
    return _call(llm.details, req, d)


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "web", html=True), name="web")
