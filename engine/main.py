"""Archie API: /api/design is instant (rules only); /api/analyze and /api/details call Claude."""
import time
from pathlib import Path
from threading import BoundedSemaphore, Lock

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from . import llm, rules
from .handoff import handoff
from .models import AnalyzeRequest, DesignRequest

app = FastAPI(title="Archie", description="System design sized to your numbers.")

MAX_BODY = 1_000_000  # bytes; a design with a full plan is well under this
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_BODY)

LLM_ENABLED = False  # off for now: no Claude calls, even if an API key is set
LLM_CALLS_PER_HOUR = 30  # per IP
LLM_CALLS_PER_DAY = 200  # all visitors together: this is what caps the bill
_calls: list[tuple[float, str]] = []
_calls_lock = Lock()
_slots = BoundedSemaphore(10)  # Claude calls at once; the rest of the ~40 worker threads stay free for /api/design


def _limit(request: Request) -> None:
    if not LLM_ENABLED:
        raise HTTPException(503, "Claude features are switched off for now. The architecture, costs and prompt still work.")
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


def _call(request: Request, fn, *args):
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, "Archie is busy with other people's plans. Try again in a minute.")
    try:
        _limit(request)  # after taking a slot, so a busy refusal doesn't use up the allowance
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
    finally:
        _slots.release()


@app.post("/api/design")
def design(req: DesignRequest):
    d = rules.design(req.requirements, req.features, req.mode, req.current)
    return {"design": d, "prompt": handoff(req, d), "llm": LLM_ENABLED}


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest, request: Request):
    return _call(request, llm.analyze, req)


@app.post("/api/details")
def details(req: DesignRequest, request: Request):
    d = rules.design(req.requirements, req.features, req.mode, req.current)
    return _call(request, llm.details, req, d)


class Web(StaticFiles):
    """Without Cache-Control, browsers guess, and can mix an old page with a new script."""
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"  # keep a copy, but check it's current each time
        return response


app.mount("/", Web(directory=Path(__file__).parent.parent / "web", html=True), name="web")
