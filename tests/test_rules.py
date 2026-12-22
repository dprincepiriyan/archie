from fastapi.testclient import TestClient

from engine import llm
from engine.handoff import handoff
from engine.main import app
from engine.models import DesignRequest, Features, Requirements
from engine.rules import P, design, metrics, tiered


def keys(d):
    return {c.key for c in d.components}


def req(**kw):
    return Requirements(**{"dau": 1000, "req_per_user": 50, "peak_multiplier": 3, "read_write_ratio": 4,
                           "p95_ms": 500, "uptime": 99.5, "team_size": 2, **kw})


def test_metrics_math():
    m = metrics(Requirements(dau=86400, req_per_user=10, peak_multiplier=3, read_write_ratio=9,
                             mb_per_user_month=1024, mrr=1000, budget_pct=10, uptime=99.9), Features())
    assert m.avg_rps == 10 and m.peak_rps == 30
    assert abs(m.peak_writes - 3) < 1e-9 and m.storage_gb_year == 1_036_800
    assert m.budget == 100 and abs(m.downtime_min_month - 43.2) < 1e-6


def test_tiny_app_gets_one_managed_service():  # R1
    k = keys(design(req(), Features()))
    assert "app_platform" in k and not k & {"load_balancer", "cache", "multi_az", "read_replicas"}
    assert {"postgres", "auth", "monitoring", "ci_cd", "secrets", "backups"} <= k


def test_mid_traffic_gets_lb_and_servers():  # R2
    d = design(req(dau=200_000, req_per_user=100), Features())  # peak ~694 rps
    k = keys(d)
    assert {"load_balancer", "app_servers"} <= k and "orchestration" not in k
    assert "3 stateless instances" in next(c.why for c in d.components if c.key == "app_servers")


def test_high_traffic_orchestration_k8s_only_for_big_teams():  # R3
    big = dict(dau=2_000_000, req_per_user=200)
    small_team = next(c for c in design(req(**big), Features()).components if c.key == "orchestration")
    big_team = next(c for c in design(req(**big, team_size=12), Features()).components if c.key == "orchestration")
    assert "Kubernetes" not in small_team.product and "EKS" in big_team.product


def test_spiky_traffic_goes_serverless():  # R4
    assert "serverless" in keys(design(req(peak_multiplier=20), Features()))


def test_write_heavy_and_read_heavy_data():  # R6, R7, R8
    k = keys(design(req(dau=5_000_000, req_per_user=200, read_write_ratio=1, mb_per_user_month=5), Features()))
    assert {"distributed_db", "partitioning"} <= k
    assert "read_replicas" in keys(design(req(dau=500_000, req_per_user=100, read_write_ratio=20), Features()))


def test_feature_rules():  # R9, R11, R12, R13, R14, R18
    f = Features(files_media=True, search=True, realtime=True, payments=True, region="India")
    d = design(req(), f)
    assert {"object_storage", "cdn", "search", "queue_workers", "realtime", "payments"} <= keys(d)
    assert next(c for c in d.components if c.key == "payments").product == "Razorpay"
    assert next(c for c in d.components if c.key == "search").product == "Postgres full-text search"


def test_latency_and_uptime():  # R10, R15, R16
    k = keys(design(req(dau=100_000, p95_ms=100, uptime=99.99), Features()))
    assert {"cache", "multi_az", "multi_region"} <= k
    assert not keys(design(req(uptime=99.9), Features())) & {"multi_region"}


def test_budget_and_compliance_warnings():  # R17, R18
    w = " ".join(design(req(mrr=100, uptime=99.9), Features(health_data=True, eu_users=True)).warnings)
    assert "R17" in w and "HIPAA" in w and "eu-central-1" in w
    assert not design(req(mrr=0), Features()).warnings  # no MRR means no budget check


def test_cto_diff():
    d = design(req(), Features(), "cto", ["postgres", "cache", "app_platform"])
    assert "postgres" in d.keep and "cache" in d.remove and "auth" in d.add


def test_api_design_endpoint():
    r = TestClient(app).post("/api/design", json={"description": "a todo app", "requirements": {"dau": 500}})
    assert r.status_code == 200
    body = r.json()
    assert body["design"]["total_usd"] > 0 and "## Your task" in body["prompt"]
    assert TestClient(app).post("/api/design", json={"requirements": {"dau": -5}}).status_code == 422


def test_prompts_do_not_invent_a_zero_budget(monkeypatch):
    monkeypatch.setattr(llm, "_ask", lambda prompt, *_: prompt)
    for mrr, expected in ((0, "not set"), (5000, "$500/month")):
        r = DesignRequest(requirements=req(mrr=mrr))
        d = design(r.requirements, r.features)
        assert f"budget {expected}" in llm.details(r, d)
        assert ("No infrastructure budget set" in handoff(r, d)) == (mrr == 0)
        assert "budget $0" not in handoff(r, d)


def test_auth_price_tiers():
    t = P["auth_tiers"]
    assert [tiered(10_000, t[c]) for c in t] == [0, 0, 0]  # free tiers
    assert round(tiered(225_000, t["gcp"])) == 850  # the worked example on Google's pricing page
    assert round(tiered(3_000_000, t["aws"])) == 495 + 4140 + 6500
    assert round(tiered(60_000, t["azure"])) == 300
