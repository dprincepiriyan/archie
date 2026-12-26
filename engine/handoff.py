"""The copy-paste prompt that hands a design to any LLM (Claude, ChatGPT, ...)."""
from .models import Design, DesignRequest


def handoff(req: DesignRequest, d: Design) -> str:
    r, m, x = req.requirements, d.metrics, req.details
    cto = req.mode == "cto"
    layers: dict[str, list[str]] = {}
    for c in d.components:
        layers.setdefault(c.layer, []).append(f"- {c.name}: {c.product}. {c.why}")
    out = [
        "I have a target architecture for my application. Help me "
        + ("migrate my existing system to it." if cto else "build it."),
        "", "## Application", req.description or "(not described)",
    ]
    if cto and req.current_stack:
        out += ["", "## Current system", req.current_stack]
    out += [
        "", "## Requirements",
        f"- {r.dau:,} daily active users, {r.req_per_user} requests per user per day",
        f"- Peak {m.peak_rps:,.0f} req/s ({m.peak_reads:,.0f} reads / {m.peak_writes:,.0f} writes), average {m.avg_rps:,.1f} req/s",
        f"- p95 latency under {r.p95_ms} ms; uptime {r.uptime:g}% ({m.downtime_min_month:.1f} min downtime a month)",
        f"- About {m.storage_gb_year:,.0f} GB of new data in year 1",
        f"- Team of {r.team_size}; cloud: {r.cloud.upper()}",
        (f"- Infrastructure budget ${m.budget:,.0f}/month" if m.budget else "- No infrastructure budget set")
        + f"; this design is estimated at ${d.total_usd:,.0f}/month",
        "", "## Target architecture",
    ]
    if x:
        out += [x.summary, ""]
    for layer, lines in layers.items():
        out += [f"### {layer}", *lines, ""]
    if cto:
        out += ["## Changes", f"- Add: {', '.join(d.add) or 'nothing'}", f"- Keep: {', '.join(d.keep) or 'nothing'}",
                f"- Remove: {', '.join(d.remove) or 'nothing'}", ""]
    if d.warnings:
        out += ["## Constraints and warnings", *[f"- {w}" for w in d.warnings], ""]
    if x:
        out += ["## Data model", *[f"- {e.name} in {e.store}: {e.fields}" for e in x.data_model], "",
                "## API", *[f"- {a.method} {a.path}: {a.purpose}" for a in x.api], "",
                "## Risks", *[f"- {s}" for s in x.risks], ""]
        for p in x.phases:
            out += [f"### {p.name}", *[f"- {s}" for s in p.steps], ""]
    out += [
        "## Your task",
        "Act as a senior engineer on this project. " + (
            "Work through the migration one phase at a time, starting with the first. For each phase give me the exact changes, "
            "infrastructure as code (Terraform), how to roll it out with no downtime, and how to roll it back."
            if cto else
            "Build it one phase at a time, starting with the first. For each phase give me the repository layout, "
            "infrastructure as code (Terraform), the service code, database schema and migrations, and CI/CD."),
        f"Add monitoring and alerts that check the p95 ({r.p95_ms} ms) and uptime ({r.uptime:g}%) targets. "
        "Keep to this architecture; if you think part of it is wrong, explain why and ask me before changing it.",
    ]
    return "\n".join(out)
