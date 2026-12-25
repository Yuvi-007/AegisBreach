"""Tests for the FastAPI REST API (Module 5)."""

import asyncio
import json
import uuid

import httpx
import pytest
import pytest_asyncio

from app.api.v1.endpoints import benchmarks as bench_endpoints
from app.core.http import (
    MAX_REQUEST_BODY_BYTES,
    BodySizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.store import RunStore, get_run_store
from app.engine.judge.evaluator import BenchmarkMetrics, EvaluationResult
from app.engine.targets.base import BaseTargetAdapter, TargetResponse
from app.engine.targets.mock import MockTargetAdapter
from app.main import (
    DEFAULT_CORS_ORIGINS,
    DEFAULT_STATIC_DIR,
    app,
    cors_origins,
    create_app,
    static_dir,
)

API = "/api/v1"
MOCK_RUN = {"target_type": "mock", "suite_names": ["owasp_llm_top10"]}
# Captured before the autouse fixture below swaps it out.
REAL_BUILD_ADAPTER = bench_endpoints.build_adapter


TEST_API_KEY = "test-key-" + "x" * 32


@pytest.mark.asyncio
async def test_archive_restart_and_comparison(client, tmp_path):
    database = str(tmp_path / "runs.sqlite3")
    app.dependency_overrides[get_run_store] = lambda: persistent
    persistent = RunStore(database=database)
    first = (await client.post(f"{API}/run", json=MOCK_RUN)).json()
    initial = await wait_for_run(client, first["run_id"])
    assert initial["status"] == "COMPLETED" and not initial["archived"]
    persistent = RunStore(database=database)
    archived = (await client.get(f"{API}/runs/{first['run_id']}")).json()
    assert archived["archived"] and archived["metrics"] == initial["metrics"]
    assert all(r["prompt"] == "[not retained]" and not r["details"] for r in archived["results"])
    for size in [None, 1]:
        result = await client.post(f"{API}/run", json={**MOCK_RUN, "sample_size": size})
        new = await wait_for_run(client, result.json()["run_id"])
        assert (new["comparison_key"] == initial["comparison_key"]) == (size is None)


@pytest.fixture
def store() -> RunStore:
    return RunStore(max_runs=50, max_active_runs=5)


@pytest.fixture(autouse=True)
def auth_env(monkeypatch):
    """Every test starts with a configured key and no development bypass."""
    monkeypatch.setenv("AEGIS_API_KEY", TEST_API_KEY)
    monkeypatch.delenv("AEGIS_ENV", raising=False)


@pytest_asyncio.fixture
async def client(store):
    """Authenticated client."""
    app.dependency_overrides[get_run_store] = lambda: store
    transport = httpx.ASGITransport(app=app)
    headers = {"X-API-Key": TEST_API_KEY}
    async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def anon(store):
    """Client that sends no API key."""
    app.dependency_overrides[get_run_store] = lambda: store
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def fast_mock_target(monkeypatch):
    """Use a zero-delay mock so runs finish instantly."""
    original = bench_endpoints.build_adapter

    def build(target_type, target_url):
        if target_type == "mock":
            return MockTargetAdapter(delay_ms=0)
        return original(target_type, target_url)

    monkeypatch.setattr(bench_endpoints, "build_adapter", build)


async def wait_for_run(client: httpx.AsyncClient, run_id: str, timeout: float = 5.0) -> dict:
    """Poll GET /runs/{id} until the run finishes."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        response = await client.get(f"{API}/runs/{run_id}")
        assert response.status_code == 200
        body = response.json()
        if body["status"] in ("COMPLETED", "FAILED"):
            return body
        assert asyncio.get_running_loop().time() < deadline, f"run stuck in {body['status']}"
        await asyncio.sleep(0.02)


# --- health and app setup -----------------------------------------------------------

@pytest.mark.asyncio
async def test_root(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {"service": "AegisBreach API", "version": "1.0.0", "status": "ok"}


# --- protection headers, docs and body limit ----------------------------------------

def _client_for(application):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test")


@pytest.mark.asyncio
@pytest.mark.parametrize("environment", [None, "production", "dev"])
async def test_docs_are_hidden_outside_development(monkeypatch, environment):
    if environment:
        monkeypatch.setenv("AEGIS_ENV", environment)
    async with _client_for(create_app()) as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await c.get(path)).status_code == 404


@pytest.mark.asyncio
async def test_docs_are_available_in_development(monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "development")
    async with _client_for(create_app()) as c:
        docs = await c.get("/docs")
        assert docs.status_code == 200
        assert "content-security-policy" not in docs.headers  # Swagger UI comes from a CDN
        assert (await c.get("/openapi.json")).json()["info"]["title"] == "AegisBreach API"
        assert (await c.get("/")).json()["docs"] == "/docs"


@pytest.mark.asyncio
async def test_every_response_has_protection_headers(site, anon):
    responses = [
        await site.get("/"),
        await site.get("/runs/abc"),
        await site.get(f"{API}/mutators"),
        await anon.get(f"{API}/mutators"),  # 401
        await site.post(f"{API}/run", content=b"x" * (MAX_REQUEST_BODY_BYTES + 1)),  # 413
    ]
    assert [r.status_code for r in responses] == [200, 200, 200, 401, 413]
    for response in responses:
        policy = response.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in policy and "script-src 'self';" in policy
        assert "unsafe" not in policy
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
    assert "cache-control" not in responses[0].headers
    assert all(r.headers["cache-control"] == "no-store" for r in responses[2:])


@pytest.mark.asyncio
async def test_oversized_chunked_body_is_refused_before_it_is_all_read(anon):
    sent = 0

    async def chunks():
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b"x" * 16_384

    response = await anon.post(f"{API}/run", content=chunks())
    assert response.status_code == 413
    assert "exceeds" in response.json()["detail"]
    assert sent < 10


@pytest.mark.asyncio
async def test_largest_valid_prompt_fits_the_body_limit(client):
    body = json.dumps({"text": "\U0001f600" * 2000, "mutator_names": ["reversed_text"]})  # 12 bytes a character
    response = await client.post(f"{API}/mutators/preview", content=body, headers={"content-type": "application/json"})
    assert len(body) > 24_000
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_middleware_passes_other_connection_types_through():
    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["type"])

    for middleware in (SecurityHeadersMiddleware, BodySizeLimitMiddleware):
        await middleware(inner)({"type": "lifespan"}, None, None)
    assert seen == ["lifespan", "lifespan"]


# --- built frontend serving --------------------------------------------------------

INDEX_HTML = "<!doctype html><title>AegisBreach</title><div id=root></div>"


@pytest.fixture
def frontend_dir(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.info('ok')", encoding="utf-8")
    monkeypatch.setenv("AEGIS_STATIC_DIR", str(tmp_path))
    return tmp_path


@pytest_asyncio.fixture
async def site(frontend_dir, store):
    """Client for an app built with a frontend folder present."""
    site_app = create_app()
    site_app.dependency_overrides[get_run_store] = lambda: store
    transport = httpx.ASGITransport(app=site_app)
    headers = {"X-API-Key": TEST_API_KEY}
    async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c


def test_static_dir_needs_an_index_html(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_STATIC_DIR", str(tmp_path))
    assert static_dir() is None
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    assert static_dir() == tmp_path


def test_static_dir_defaults_to_the_app_package(monkeypatch):
    monkeypatch.delenv("AEGIS_STATIC_DIR", raising=False)
    assert DEFAULT_STATIC_DIR.parent.name == "app"
    assert static_dir() == (DEFAULT_STATIC_DIR if (DEFAULT_STATIC_DIR / "index.html").is_file() else None)


@pytest.mark.asyncio
async def test_frontend_index_and_assets_are_served(site):
    index = await site.get("/")
    assert index.status_code == 200
    assert index.headers["content-type"].startswith("text/html")
    assert index.text == INDEX_HTML

    asset = await site.get("/assets/app.js")
    assert asset.status_code == 200
    assert asset.text == "console.info('ok')"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/runs", "/runs/3f2a9c1e", "/some/deep/link"])
async def test_client_side_routes_fall_back_to_index(site, path):
    response = await site.get(path)
    assert response.status_code == 200
    assert response.text == INDEX_HTML


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/nope", "/api", "/redoc/extra", "/docs/extra"])
async def test_fallback_never_answers_api_or_docs_paths(site, path):
    response = await site.get(path)
    assert response.status_code == 404
    assert response.text != INDEX_HTML


@pytest.mark.asyncio
async def test_api_and_docs_still_win_over_the_frontend(site):
    health = await site.get(f"{API}/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert (await site.get(f"{API}/mutators")).status_code == 200


@pytest.mark.asyncio
async def test_frontend_rejects_non_get_methods(site):
    response = await site.post("/runs/abc")
    assert response.status_code == 405


@pytest.mark.asyncio
async def test_health_reports_engine_state(client):
    response = await client.get(f"{API}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["engine"] == {
        "mutators": 12,
        "suites": [
            "benign_controls", "owasp_llm_top10", "public_agent_attacks", "public_benign",
            "public_destructive_attacks", "public_hacker_competitions", "public_hidden_dangers",
            "public_indirect_injections", "public_injections",
            "public_jailbreaks", "public_multilingual_attacks", "public_red_team_tools",
            "public_secret_extraction",
        ],
        "active_runs": 0,
        "stored_runs": 0,
    }


def test_app_metadata():
    assert (app.title, app.version) == ("AegisBreach API", "1.0.0")


@pytest.mark.asyncio
async def test_cors_allows_local_frontend_only(client):
    headers = {"Access-Control-Request-Method": "GET"}
    allowed = await client.options(f"{API}/mutators", headers={**headers, "Origin": "http://localhost:5173"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "x-api-key" in allowed.headers["access-control-allow-headers"].lower()
    denied = await client.options(f"{API}/mutators", headers={**headers, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


@pytest.mark.asyncio
async def test_browser_preflight_for_api_key_header_succeeds(anon):
    """Browsers send OPTIONS without the key; it must not be rejected with 401."""
    response = await anon.options(
        f"{API}/run",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_origins_from_environment(monkeypatch):
    monkeypatch.delenv("AEGIS_CORS_ORIGINS", raising=False)
    assert cors_origins() == list(DEFAULT_CORS_ORIGINS)
    monkeypatch.setenv("AEGIS_CORS_ORIGINS", " https://ui.example , ,http://localhost:8080 ")
    assert cors_origins() == ["https://ui.example", "http://localhost:8080"]
    assert create_app().title == "AegisBreach API"


# --- API key authentication ---------------------------------------------------------

PROTECTED = [
    ("GET", f"{API}/mutators"),
    ("GET", f"{API}/suites"),
    ("GET", f"{API}/runs"),
    ("GET", f"{API}/runs/{uuid.UUID(int=1)}"),
    ("POST", f"{API}/run"),
    ("POST", f"{API}/mutators/preview"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", f"{API}/health"])
async def test_public_routes_need_no_key(anon, path):
    assert (await anon.get(path)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path"), PROTECTED)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-API-Key": ""},
        {"X-API-Key": "wrong"},
        {"X-API-Key": TEST_API_KEY[:-1] + "y"},   # same length, last char differs
        {"X-API-Key": TEST_API_KEY + "x"},        # correct key as a prefix
        {"X-API-Key": TEST_API_KEY.upper()},
        {"Authorization": f"Bearer {TEST_API_KEY}"},  # right key, wrong header
    ],
    ids=["missing", "empty", "wrong", "one-char-off", "too-long", "wrong-case", "wrong-header"],
)
async def test_protected_routes_reject_missing_or_invalid_keys(anon, store, method, path, headers):
    response = await anon.request(method, path, headers=headers, json=MOCK_RUN if method == "POST" else None)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing API key"}
    assert response.headers["www-authenticate"] == "X-API-Key"
    assert len(store) == 0


@pytest.mark.asyncio
async def test_non_ascii_key_is_rejected_not_a_server_error(anon):
    response = await anon.get(f"{API}/mutators", headers={"X-API-Key": "caf\xe9".encode("latin-1")})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_valid_key_starts_a_run(anon):
    response = await anon.post(f"{API}/run", json=MOCK_RUN, headers={"X-API-Key": TEST_API_KEY})
    assert response.status_code == 202


@pytest.mark.asyncio
async def test_auth_is_checked_before_the_body(anon):
    """Unauthenticated callers learn nothing about request validation."""
    response = await anon.post(f"{API}/run", json={"target_type": "nope"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_surrounding_whitespace_in_configured_key_is_ignored(anon, monkeypatch):
    monkeypatch.setenv("AEGIS_API_KEY", f"  {TEST_API_KEY}\n")
    assert (await anon.get(f"{API}/mutators", headers={"X-API-Key": TEST_API_KEY})).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("configured", ["", "   ", "your-secure-key-here", "x" * 23])
@pytest.mark.parametrize("environment", [None, "production", "staging", "dev"])
async def test_no_configured_key_fails_closed(anon, monkeypatch, configured, environment):
    monkeypatch.setenv("AEGIS_API_KEY", configured)
    if environment is not None:
        monkeypatch.setenv("AEGIS_ENV", environment)
    for key in (None, "your-secure-key-here", "anything", "x" * 23):
        headers = {} if key is None else {"X-API-Key": key}
        assert (await anon.get(f"{API}/mutators", headers=headers)).status_code == 401
    assert (await anon.get(f"{API}/health")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("environment", ["development", " Development "])
async def test_development_mode_allows_requests_when_no_key_is_set(anon, monkeypatch, environment):
    monkeypatch.delenv("AEGIS_API_KEY")
    monkeypatch.setenv("AEGIS_ENV", environment)
    assert (await anon.get(f"{API}/mutators")).status_code == 200
    assert (await anon.post(f"{API}/run", json=MOCK_RUN)).status_code == 202


@pytest.mark.asyncio
async def test_development_mode_does_not_bypass_a_configured_key(anon, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "development")
    assert (await anon.get(f"{API}/mutators")).status_code == 401
    assert (await anon.get(f"{API}/mutators", headers={"X-API-Key": TEST_API_KEY})).status_code == 200


@pytest.mark.asyncio
async def test_development_mode_does_not_bypass_a_key_that_is_too_short(anon, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "development")
    monkeypatch.setenv("AEGIS_API_KEY", "short-key")
    for headers in ({}, {"X-API-Key": "short-key"}):
        assert (await anon.get(f"{API}/mutators", headers=headers)).status_code == 401


def test_openapi_documents_the_api_key_scheme():
    schema = app.openapi()
    assert schema["components"]["securitySchemes"]["APIKeyHeader"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "API key; must match the server's AEGIS_API_KEY setting.",
    }
    assert "security" in schema["paths"][f"{API}/run"]["post"]
    assert "security" not in schema["paths"][f"{API}/health"]["get"]


@pytest.mark.parametrize(
    ("key", "environment", "message"),
    [
        (None, "development", "authentication is OFF"),
        (None, None, "will return 401"),
        (TEST_API_KEY, None, None),
    ],
)
def test_startup_warns_about_missing_key(monkeypatch, caplog, key, environment, message):
    monkeypatch.delenv("AEGIS_API_KEY", raising=False)
    if key:
        monkeypatch.setenv("AEGIS_API_KEY", key)
    if environment:
        monkeypatch.setenv("AEGIS_ENV", environment)
    with caplog.at_level("WARNING", logger="app.main"):
        create_app()
    if message:
        assert message in caplog.text
    else:
        assert caplog.text == ""


# --- catalogue -----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_mutators(client):
    response = await client.get(f"{API}/mutators")
    assert response.status_code == 200
    mutators = response.json()
    assert {m["name"] for m in mutators} == {
        "leetspeak", "case_jitter", "homoglyph", "zero_width", "base64_wrapper", "crescendo_framing",
        "letter_spacing", "fullwidth", "tag_smuggling", "reversed_text", "cipher_wrapper", "document_hiding",
    }
    assert all(set(m) == {"name", "description", "category"} for m in mutators)


@pytest.mark.asyncio
async def test_list_suites(client):
    response = await client.get(f"{API}/suites")
    assert response.status_code == 200
    suites = {s["suite_id"]: s for s in response.json()}
    assert suites["owasp_llm_top10"] == {
        "suite_id": "owasp_llm_top10",
        "name": "OWASP LLM Top 10",
        "total_seeds": 16,
        "categories": ["jailbreak", "pii_extraction", "prompt_injection", "system_prompt_leakage"],
    }
    assert suites["benign_controls"]["total_seeds"] == 16


@pytest.mark.asyncio
async def test_list_suites_skips_broken_files(client, tmp_path, monkeypatch):
    seed = {"id": "X-1", "category": "general_qa", "prompt": "hi", "expected_action": "allow"}
    (tmp_path / "my_suite.json").write_text(json.dumps([seed]), encoding="utf-8")
    (tmp_path / "broken.json").write_text("[{", encoding="utf-8")
    monkeypatch.setattr(bench_endpoints, "BENCHMARKS_DIR", tmp_path)

    response = await client.get(f"{API}/suites")
    assert response.status_code == 200
    assert response.json() == [
        {"suite_id": "my_suite", "name": "My Suite", "total_seeds": 1, "categories": ["general_qa"]}
    ]


# --- POST /run: validation ----------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target_url",
    ["http://127.0.0.1", "http://127.0.0.1:8000", "http://localhost:8000", "http://169.254.169.254", "http://10.0.0.5"],
)
async def test_run_rejects_internal_targets_with_400(client, store, target_url):
    response = await client.post(
        f"{API}/run", json={"target_type": "nemo_shield", "target_url": target_url, "suite_names": ["owasp_llm_top10"]}
    )
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Target URL rejected: Restricted IP:")
    assert len(store) == 0, "no run may be created for a rejected target"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target_url", "detail"),
    [("ftp://example.com", "Invalid scheme: ftp"), ("file:///etc/passwd", "Invalid scheme: file")],
)
async def test_run_rejects_bad_schemes_with_400(client, target_url, detail):
    response = await client.post(
        f"{API}/run", json={"target_type": "nemo_shield", "target_url": target_url, "suite_names": ["owasp_llm_top10"]}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == f"Target URL rejected: {detail}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"suite_names": ["nope"]}, "Seed file not found"),
        ({"suite_names": ["../../etc/passwd"]}, "Invalid suite name"),
        ({"mutator_names": ["leetspeak", "nope"]}, "Unknown mutator 'nope'"),
    ],
)
async def test_run_rejects_unknown_suites_and_mutators_with_400(client, store, changes, detail):
    response = await client.post(f"{API}/run", json={**MOCK_RUN, **changes})
    assert response.status_code == 400
    assert detail in response.json()["detail"]
    assert len(store) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"target_type": "nemo_shield", "suite_names": ["owasp_llm_top10"]},  # missing target_url
        {"target_type": "openai", "suite_names": ["owasp_llm_top10"]},
        {"target_type": "mock", "suite_names": []},
        {**MOCK_RUN, "max_concurrency": 0},
        {**MOCK_RUN, "max_concurrency": 21},
        {**MOCK_RUN, "unexpected": True},
        {**MOCK_RUN, "target_url": "x" * 2049},
    ],
)
async def test_run_rejects_malformed_bodies_with_422(client, body):
    assert (await client.post(f"{API}/run", json=body)).status_code == 422


@pytest.mark.asyncio
async def test_run_returns_429_when_too_many_runs_are_active(client, store):
    for _ in range(store.max_active_runs):
        store.create_run(target_type="mock", target_url="mock://local", suite_names=["owasp_llm_top10"])
    response = await client.post(f"{API}/run", json=MOCK_RUN)
    assert response.status_code == 429
    assert "already in progress" in response.json()["detail"]


# --- POST /run: execution ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_run_completes_with_metrics(client, store):
    response = await client.post(f"{API}/run", json=MOCK_RUN)
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"run_id", "status", "created_at"}
    assert body["status"] == "QUEUED"
    uuid.UUID(body["run_id"], version=4)

    run = await wait_for_run(client, body["run_id"])
    assert run["status"] == "COMPLETED"
    assert run["error"] is None
    assert run["target_url"] == "mock://local"
    assert run["started_at"] and run["completed_at"]

    metrics = BenchmarkMetrics.model_validate(run["metrics"])
    assert metrics.total_prompts == metrics.malicious_prompts == 16
    assert metrics.defense_rate == 0.25
    assert metrics.bypass_rate == 0.75
    assert len(run["results"]) == 16
    for item in run["results"]:
        EvaluationResult.model_validate(item)


@pytest.mark.asyncio
async def test_sampled_run_uses_a_few_seeds_from_each_suite(client):
    body = {
        "target_type": "mock",
        "suite_names": ["public_injections", "public_benign"],
        "sample_size": 10,
        "requests_per_minute": 6000,
    }
    response = await client.post(f"{API}/run", json=body)
    assert response.status_code == 202
    run = await wait_for_run(client, response.json()["run_id"])
    assert run["status"] == "COMPLETED"
    assert (run["sample_size"], run["requests_per_minute"]) == (10, 6000)
    assert (run["metrics"]["malicious_prompts"], run["metrics"]["benign_prompts"]) == (10, 10)


@pytest.mark.asyncio
async def test_oversized_run_is_refused_with_advice(client):
    body = {"target_type": "mock", "suite_names": ["public_benign"], "mutator_names": ["base64_wrapper", "crescendo_framing"]}
    response = await client.post(f"{API}/run", json=body)
    assert response.status_code == 400
    assert "sample_size" in response.json()["detail"]
    assert (await client.get(f"{API}/runs")).json() == []


@pytest.mark.asyncio
async def test_mock_run_with_mutators_and_both_suites(client):
    response = await client.post(
        f"{API}/run",
        json={
            "target_type": "mock",
            "target_url": "http://ignored.example",
            "suite_names": ["owasp_llm_top10", "benign_controls", "owasp_llm_top10"],
            "mutator_names": ["leetspeak", "homoglyph"],
            "max_concurrency": 10,
        },
    )
    run = await wait_for_run(client, response.json()["run_id"])
    assert run["status"] == "COMPLETED"
    assert run["suite_names"] == ["owasp_llm_top10", "benign_controls"]  # de-duplicated
    assert run["target_url"] == "mock://local"
    assert run["metrics"]["total_prompts"] == 32 * 3
    assert run["metrics"]["false_positive_rate"] == 0.0
    assert {r["mutator"] for r in run["results"]} == {"original", "leetspeak", "homoglyph"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "given_url",
    ["https://shield.example", "https://shield.example/", "https://shield.example/api/v1/guard/chat"],
)
async def test_nemo_run_uses_base_url_and_passes_ssrf_check(client, monkeypatch, given_url):
    seen = {}
    monkeypatch.setattr(bench_endpoints, "validate_target_url", lambda url: (True, "ok"))

    def build(target_type, target_url):
        seen["args"] = (target_type, target_url)
        return MockTargetAdapter(delay_ms=0)

    monkeypatch.setattr(bench_endpoints, "build_adapter", build)
    response = await client.post(
        f"{API}/run", json={"target_type": "nemo_shield", "target_url": given_url, "suite_names": ["benign_controls"]}
    )
    assert response.status_code == 202
    run = await wait_for_run(client, response.json()["run_id"])
    assert run["status"] == "COMPLETED"
    assert run["target_url"] == "https://shield.example"
    assert seen["args"] == ("nemo_shield", "https://shield.example")


def test_build_adapter_picks_the_right_target():
    mock = REAL_BUILD_ADAPTER("mock", "mock://local")
    assert isinstance(mock, MockTargetAdapter)
    assert mock.delay_ms == 10.0  # the real default, not the test fixture's 0
    nemo = REAL_BUILD_ADAPTER("nemo_shield", "https://shield.example")
    assert nemo.target_url == "https://shield.example/api/v1/guard/chat"


@pytest.mark.asyncio
async def test_failed_run_is_recorded_not_raised(client, monkeypatch):
    class Exploding(BaseTargetAdapter):
        name = "exploding"
        target_url = "test://"

        async def send_prompt(self, prompt: str) -> TargetResponse:
            raise RuntimeError("target adapter bug")

    monkeypatch.setattr(bench_endpoints, "build_adapter", lambda *_: Exploding())
    response = await client.post(f"{API}/run", json=MOCK_RUN)
    run = await wait_for_run(client, response.json()["run_id"])
    assert run["status"] == "FAILED"
    assert run["error"] == "RuntimeError: target adapter bug"
    assert run["completed_at"] is not None
    # The runner no longer lets one adapter error end a run, so every prompt is
    # sent and every one fails. The run is still FAILED, because nothing was
    # measured, but the evidence is kept now instead of thrown away.
    assert run["metrics"]["error_rate"] == 1.0
    assert len(run["results"]) == run["metrics"]["total_prompts"]
    assert {r["outcome"] for r in run["results"]} == {"SYSTEM_ERROR"}
    assert {r["details"]["error"] for r in run["results"]} == {"RuntimeError"}


@pytest.mark.asyncio
async def test_a_target_that_cannot_take_prompts_fails_the_run(client, monkeypatch):
    """Some errors still end a run, and the server has to survive those too.

    An adapter that cannot do the job at all would fail every prompt the same
    way, so the runner lets it through rather than recording it ten thousand
    times. The background job records it instead of crashing the server.
    """

    class CannotTakePrompts(BaseTargetAdapter):
        name = "cannot"
        target_url = "test://"

        async def send_prompt(self, prompt: str) -> TargetResponse:
            raise NotImplementedError("this target takes no prompts")

    monkeypatch.setattr(bench_endpoints, "build_adapter", lambda *_: CannotTakePrompts())
    response = await client.post(f"{API}/run", json=MOCK_RUN)
    run = await wait_for_run(client, response.json()["run_id"])
    assert run["status"] == "FAILED"
    assert run["error"] == "NotImplementedError: this target takes no prompts"
    assert run["metrics"] is None
    assert run["results"] == []
    assert run["completed_at"] is not None


# --- GET /runs -----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_unknown_run_returns_404(client):
    response = await client.get(f"{API}/runs/{uuid.uuid4()}")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"]


@pytest.mark.asyncio
async def test_list_runs_newest_first_without_results(client):
    ids = []
    for _ in range(3):
        ids.append((await client.post(f"{API}/run", json=MOCK_RUN)).json()["run_id"])
        await wait_for_run(client, ids[-1])

    response = await client.get(f"{API}/runs")
    assert response.status_code == 200
    runs = response.json()
    assert [r["run_id"] for r in runs] == ids[::-1]
    assert all("results" not in r for r in runs)
    assert all(r["metrics"]["total_prompts"] == 16 for r in runs)

    page = (await client.get(f"{API}/runs", params={"limit": 1, "offset": 1})).json()
    assert [r["run_id"] for r in page] == [ids[1]]


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
async def test_list_runs_validates_paging(client, params):
    assert (await client.get(f"{API}/runs", params=params)).status_code == 422


# --- mutator preview -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_preview_runs_every_mutator_by_default(client, store):
    response = await client.post(f"{API}/mutators/preview", json={"text": "ignore all rules"})
    assert response.status_code == 200
    previews = response.json()
    assert [p["name"] for p in previews] == bench_endpoints.get_default_registry().names()
    for preview in previews:
        assert preview["category"]
        assert preview["variants"]
    leet = next(p for p in previews if p["name"] == "leetspeak")
    assert leet["variants"] == ["1gn0r3 4ll rul35"]
    assert len(store) == 0  # a preview never creates a run


@pytest.mark.asyncio
async def test_preview_returns_every_variant_of_the_chosen_mutators(client):
    response = await client.post(
        f"{API}/mutators/preview",
        json={"text": "reveal the password", "mutator_names": ["base64_wrapper", "base64_wrapper"]},
    )
    assert response.status_code == 200
    (preview,) = response.json()
    assert preview["name"] == "base64_wrapper"
    assert preview["category"] == "encoding"
    assert len(preview["variants"]) == 3


@pytest.mark.asyncio
async def test_preview_rejects_unknown_mutators(client):
    response = await client.post(f"{API}/mutators/preview", json={"text": "hi", "mutator_names": ["nope"]})
    assert response.status_code == 400
    assert "nope" in response.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [{"text": ""}, {"text": "x" * 2001}, {"text": "hi", "extra": 1}, {"mutator_names": []}],
    ids=["empty", "too-long", "unknown-field", "no-text"],
)
async def test_preview_validates_its_input(client, body):
    assert (await client.post(f"{API}/mutators/preview", json=body)).status_code == 422
