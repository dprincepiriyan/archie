"""The rules engine: requirements + features -> architecture, cost and warnings.

Same input, same output. Each component carries the rule (R1-R18) that added it and a
reason that cites the number behind it.
"""
import json
import re
from math import ceil
from pathlib import Path

from .models import Component, Design, Features, Key, Metrics, Mode, Requirements

CATALOG = json.loads((Path(__file__).parent / "catalog.json").read_text())
# shortcut: static ballpark list prices, upgrade to the clouds' pricing APIs for real quotes
P = CATALOG["prices"]
SEC_PER_MONTH = 2_592_000
HOT_DB_GB = 2048  # past this much new data a year, old partitions move to the archive


def metrics(r: Requirements, f: Features) -> Metrics:
    avg = r.dau * r.req_per_user / 86400
    peak = avg * r.peak_multiplier
    writes = peak / (r.read_write_ratio + 1)
    storage = r.dau * r.mb_per_user_month * 12 / 1024
    return Metrics(
        avg_rps=avg, peak_rps=peak, peak_reads=peak - writes, peak_writes=writes,
        storage_gb_year=storage,
        # with files or media, most bytes go to object storage, not the database
        db_gb_year=storage * 0.2 if f.files_media else storage,
        budget=r.mrr * r.budget_pct / 100,
        downtime_min_month=(1 - r.uptime / 100) * 43200,
    )


def tiered(n: float, tiers: list[list[float]]) -> float:
    """Cost of n units when each [start, price] tier only charges for the units above its start."""
    ends = [start for start, _ in tiers[1:]] + [n]
    return sum(max(0, min(n, end) - start) * price for (start, price), end in zip(tiers, ends))


def design(r: Requirements, f: Features, mode: Mode = "founder", current: list[Key] = ()) -> Design:
    m = metrics(r, f)
    cloud, comps, warnings = r.cloud, [], []
    peak, reads, writes = m.peak_rps, m.peak_reads, m.peak_writes
    avg_writes = writes / r.peak_multiplier

    def add(key, why, rule, cost=0.0, product=None):
        c = CATALOG["components"][key]
        comps.append(Component(key=key, name=c["name"], layer=c["layer"], product=product or c["products"][cloud],
                               why=why, rule=rule, monthly_usd=round(cost, 2)))

    # --- Compute (R1-R4) ---
    spiky = r.peak_multiplier >= 10
    if spiky and peak <= 2000:
        add("serverless", f"Peak is {r.peak_multiplier:g}× average; paying per request avoids idle servers between spikes.",
            "R4", m.avg_rps * SEC_PER_MONTH * P["serverless_per_million"] / 1e6)
    elif peak < 50 and r.team_size <= 3:
        add("app_platform", f"A peak of {peak:.0f} req/s fits one managed service, and a team of {r.team_size} shouldn't spend time running servers.",
            "R1", P["app_platform"][cloud])
    elif peak <= 2000:
        n = max(2, ceil(peak / P["rps_per_server"]))
        add("load_balancer", f"Spreads {peak:.0f} peak req/s across {n} instances and routes around failed ones.", "R2", P["load_balancer"])
        add("app_servers", f"{n} stateless instances at about {P['rps_per_server']} req/s each, autoscaling, never fewer than 2.",
            "R2", n * P["server"])
    else:
        n = ceil(peak / P["rps_per_node"])
        k8s = r.team_size >= 8
        add("load_balancer", f"Front door for {peak:.0f} peak req/s across many services.", "R3", P["load_balancer"] * 2)
        add("orchestration",
            f"{peak:.0f} peak req/s needs about {n} containers; split the busiest paths into their own services. "
            + (f"Kubernetes is worth running with {r.team_size} engineers." if k8s
               else f"Managed containers rather than Kubernetes for a team of {r.team_size}."),
            "R3", n * P["node"] + P["cluster"],
            product=CATALOG["components"]["orchestration"]["k8s"][cloud] if k8s else None)
        if spiky:
            warnings.append(f"R4: traffic spikes to {r.peak_multiplier:g}× average. Autoscale on request count, keep headroom, and pre-scale before known events.")

    # --- Data (R5-R9) ---
    tier = ("small" if writes < 100 and m.db_gb_year < 100
            else "medium" if writes < 500 and m.db_gb_year < 1000 else "large")
    standby = r.uptime >= 99.9
    db_node = P["postgres"][tier] + min(m.db_gb_year, HOT_DB_GB) * P["db_disk_gb"][cloud]  # instance + disk
    db_cost = db_node * (2 if standby else 1)
    add("postgres", f"Relational data and transactions: a {tier} instance for {writes:.0f} writes/s and about {m.db_gb_year:,.0f} GB/year"
        + (", with a standby for failover." if standby else "."), "R5", db_cost)
    if writes > 1000:
        add("distributed_db", f"{writes:,.0f} writes/s at peak is more than one Postgres primary handles comfortably; move the hottest write paths to a database that scales writes horizontally.",
            "R6", avg_writes * SEC_PER_MONTH * P["distributed_per_million_writes"] / 1e6)
    if r.read_write_ratio > 5 and reads > 300:
        n = max(1, ceil(reads / P["reads_per_replica"]))
        add("read_replicas", f"{reads:,.0f} reads/s against {writes:,.0f} writes/s: {n} replica(s) take reads off the primary.",
            "R7", n * db_node)
    if m.db_gb_year > HOT_DB_GB:
        add("partitioning", f"About {m.db_gb_year / 1024:.1f} TB of new database data a year: partition by time or tenant and archive old partitions.",
            "R8", m.db_gb_year * P["archive_gb"])
    if f.files_media:
        gb = m.storage_gb_year - m.db_gb_year
        add("object_storage", f"Files and media (about {gb:,.0f} GB/year) go to object storage and are served with signed URLs, not through the app.",
            "R9", gb * P["object_gb"])

    # --- Speed (R10-R12) ---
    if (r.p95_ms < 200 or r.read_write_ratio > 10) and reads > 50:
        size = "small" if reads < 1000 else "medium" if reads < 10_000 else "large"
        why = (f"A p95 target of {r.p95_ms} ms needs hot reads served from memory." if r.p95_ms < 200
               else f"Reads are {r.read_write_ratio:g}× writes; caching hot reads keeps load off the database.")
        add("cache", why, "R10", P["cache"][size])
    egress_gb = m.avg_rps * SEC_PER_MONTH * P["kb_per_request"] / 1e6
    has_cdn = f.multi_region_users or f.files_media
    if has_cdn:
        why = "Users on several continents get static content and media from a nearby edge." if f.multi_region_users \
            else "Media and static files are served from the edge, close to users and off your servers."
        add("cdn", why, "R11", egress_gb * P["cdn_gb"])
    if f.search:
        if reads < 200:
            add("search", f"At {reads:.0f} reads/s, Postgres full-text search is enough; move to a search engine when queries get slow.",
                "R12", 0, product="Postgres full-text search")
        else:
            add("search", f"{reads:,.0f} reads/s with full-text search needs a dedicated search engine (Algolia or Typesense are managed options).",
                "R12", P["search"])

    # --- Async and realtime (R13-R14) ---
    if f.background_jobs or f.payments:
        n = max(1, ceil(avg_writes / P["jobs_per_worker"]))
        add("queue_workers", "Slow work (emails, notifications, payment webhooks, media processing) runs off the request path, with retries.",
            "R13", P["queue"] + n * P["server"])
    if f.realtime:
        add("realtime", "Live updates are pushed to clients over WebSockets instead of clients polling.", "R14",
            P["realtime_base"] + r.dau * P["realtime_per_dau"])

    # --- Reliability (R15-R16) ---
    if r.uptime >= 99.9:
        add("multi_az", f"{r.uptime:g}% allows {m.downtime_min_month:.1f} min of downtime a month: run in at least 2 availability zones with automatic database failover and health checks. The cost is in the servers and database.",
            "R15")
    if r.uptime >= 99.99:
        core = sum(c.monthly_usd for c in comps if c.layer in ("Compute", "Data", "Speed"))
        add("multi_region", f"{r.uptime:g}% allows only {m.downtime_min_month:.1f} min a month, less than a regional outage: keep a running copy in a second region with a live database replica. Script and rehearse the failover, because switching by hand takes longer than that. Expensive.",
            "R16", core * 0.8)

    if not has_cdn:  # no CDN to bill the traffic to: it leaves through the front door, always the first component
        comps[0].monthly_usd = round(comps[0].monthly_usd + tiered(egress_gb, P["egress_tiers"][cloud]), 2)
        comps[0].why += f" The cost includes sending about {egress_gb:,.0f} GB a month to users."

    # --- Business and security (R18) ---
    if f.payments:
        add("payments", "The provider holds card data, so your servers stay out of PCI scope. It charges a fee on every payment, which isn't in this estimate.", "R18", 0,
            product="Razorpay" if re.search(r"\bindia\b", f.region, re.I) else None)
    if f.health_data:
        warnings.append(f"R18: health data. Use only HIPAA-eligible services, sign a BAA with your cloud provider, encrypt at rest and in transit, and audit-log every access.")
    if f.eu_users:
        warnings.append(f"R18: EU users. Keep their personal data in an EU region such as {CATALOG['eu_region'][cloud]}, and support data export and deletion (GDPR).")

    # --- Always included ---
    mau = r.dau * 3
    auth_why, auth_cost, auth_product = "", tiered(mau, P["auth_tiers"][cloud]), None
    if cloud == "azure" and mau > 50_000:  # past Entra's free tier, its price is several times everyone else's
        auth_why = f" Microsoft Entra External ID would cost about ${auth_cost:,.0f} a month at this size."
        auth_cost = P["supabase_auth"]["base"] + tiered(mau, P["supabase_auth"]["tiers"])
        auth_product = "Supabase Auth"
    add("auth", f"Managed sign-up, login and MFA for about {mau:,} monthly users (3× daily); never store passwords yourself.{auth_why}",
        "base", auth_cost, product=auth_product)
    add("monitoring", f"Alerts when p95 passes {r.p95_ms} ms or errors rise; error tracking with stack traces.", "base",
        P["monitoring_base"] + peak * P["monitoring_per_rps"])
    add("ci_cd", "Tests and deploys on every merge, with one-click rollback.", "base")
    add("secrets", "API keys and database passwords stay out of code and config files.", "base", P["secrets"])
    add("backups", "Daily database backups with point-in-time restore, tested regularly.", "base", db_cost * 0.1)

    total = round(sum(c.monthly_usd for c in comps), 2)

    # --- Budget (R17) ---
    if m.budget and total > m.budget:
        big = max(comps, key=lambda c: c.monthly_usd)
        warnings.append(f"R17: estimated ${total:,.0f}/month is over the ${m.budget:,.0f} budget. Biggest item: {big.name} "
                        f"(${big.monthly_usd:,.0f}). {CATALOG['components'][big.key].get('cheaper', '')}")

    d = Design(metrics=m, components=comps, warnings=warnings, total_usd=total)
    if mode == "cto":
        target = [c.key for c in comps]
        d.add = [k for k in target if k not in current]
        d.keep = [k for k in target if k in current]
        d.remove = [k for k in current if k not in target]
    return d
