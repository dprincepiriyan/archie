"""Claude: reads the free text (analyze) and writes the plan around the rule-based skeleton (details)."""
from functools import cache

import anthropic
from pydantic import ValidationError

from .models import Analysis, AnalyzeRequest, Design, DesignRequest, Details

MODEL = "claude-opus-5-5"

SYSTEM = """You are Archie, a principal systems architect who designs production systems sized to real numbers.
Recommend real, named products. Prefer managed services. Never over-engineer: add complexity only when a number calls for it.
"""
TONE = {
    "founder": "The user is an early-stage founder. Use plain language, explain jargon in a few words, and favour the cheapest, simplest option a small team can run.",
    "cto": "The user is a CTO or tech lead with an existing system. Be technical and concise. Focus on bottlenecks, risk and a safe migration order.",
}


class LLMError(Exception):
    pass


@cache
def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()  # credentials from ANTHROPIC_API_KEY or `ant auth login`


def _ask(prompt: str, schema, mode: str, effort: str):
    try:
        resp = _client().beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM + TONE[mode],
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": effort},
            # if a safety classifier declines, the API retries on a fallback model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except ValidationError:  # parse() raises this for a cut-off answer or a number outside our limits
        raise LLMError("Claude's answer was cut off or out of range. Try again, or shorten the description.")
    if resp.stop_reason == "refusal":
        raise LLMError("Claude declined to answer this request.")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise LLMError("Claude's answer was cut off. Try a shorter description.")
    return resp.parsed_output


def analyze(req: AnalyzeRequest) -> Analysis:
    stack = f"\n\nTheir current system:\n<current_stack>\n{req.current_stack}\n</current_stack>" if req.mode == "cto" else ""
    return _ask(f"""Read this application description and turn it into inputs for a sizing engine.

<description>
{req.description}
</description>{stack}

- features: true only when the description states or clearly implies the feature.
- requirements: use numbers the user gave. Estimate the rest realistically for what is described
  ({'the current system today' if req.mode == 'cto' else 'launch and the first year'}); don't inflate them.
  Pick the cloud the user names, otherwise aws.
- current: {'map their current system onto the component keys it already has.' if req.mode == 'cto' else 'leave empty.'}
- assumptions: one short line per guessed number or feature.""", Analysis, req.mode, "medium")


def details(req: DesignRequest, d: Design) -> Details:
    comps = "\n".join(f"- [{c.layer}] {c.name}: {c.product} (${c.monthly_usd:,.0f}/mo). {c.why}" for c in d.components)
    m = d.metrics
    cto = (f"\n\nCurrent system:\n<current_stack>\n{req.current_stack}\n</current_stack>\n"
           f"To add: {', '.join(d.add) or 'nothing'}. To keep: {', '.join(d.keep) or 'nothing'}. To remove: {', '.join(d.remove) or 'nothing'}.\n"
           "phases must be a migration plan from the current system to the target, safest and highest-impact steps first."
           if req.mode == "cto" else "\n\nphases must be a build plan starting with an MVP.")
    return _ask(f"""A rules engine has sized the architecture below. Write the rest of the design around it.

<description>
{req.description}
</description>

Numbers: {req.requirements.dau:,} DAU, peak {m.peak_rps:,.0f} req/s ({m.peak_reads:,.0f} reads, {m.peak_writes:,.0f} writes),
p95 {req.requirements.p95_ms} ms, uptime {req.requirements.uptime}%, about {m.storage_gb_year:,.0f} GB new data a year,
budget {f'${m.budget:,.0f}/month' if m.budget else 'not set'}, team of {req.requirements.team_size}, cloud {req.requirements.cloud}.

Architecture (estimated ${d.total_usd:,.0f}/month):
{comps}

Warnings: {' '.join(d.warnings) or 'none'}{cto}

Keep to this architecture. If you would change part of it, put that in suggestions with the reason; don't change it silently.
The data model and API should cover the core features described, not every possible one.""", Details, req.mode, "high")
