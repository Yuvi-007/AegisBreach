import httpx
import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.local_review import check_shield


@pytest.mark.asyncio
async def test_local_controls_only(monkeypatch):
    from fastapi import BackgroundTasks

    from app.api.v1.endpoints.benchmarks import start_run
    from app.api.v1.endpoints.local_review import LOCAL_GATEWAY
    from app.core.store import RunStore
    from app.schemas.benchmarks import RunBenchmarkRequest

    monkeypatch.setenv("AEGIS_ENV", "development")
    monkeypatch.setenv("AEGIS_API_KEY", "a" * 32)
    monkeypatch.setenv("AEGIS_LOCAL_SHIELD", "1")
    store = RunStore()
    tasks = BackgroundTasks()
    request = RunBenchmarkRequest(
        target_type="nemo_shield", target_url=LOCAL_GATEWAY, suite_names=["owasp_llm_top10"], sample_size=1
    )
    with pytest.raises(HTTPException, match="Benign Controls"):
        await start_run(request, tasks, store)
    request.suite_names = ["benign_controls"]
    original = httpx.AsyncClient

    def respond(req):
        assert str(req.url) == LOCAL_GATEWAY + "/api/v1/guard/chat"
        return httpx.Response(200, json={"verdict": "ALLOWED", "reply": "Hello"})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw)
    )
    run = await start_run(request, tasks, store)
    await tasks()
    saved = store.get_run(run.run_id)
    assert saved.status == "COMPLETED"
    assert saved.max_concurrency == 1 and saved.requests_per_minute == 10


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "code"),
    [("disabled", 404), ("mock", 503), ("redirect", 502), ("invalid", 502), ("ok", 200)],
)
async def test_local_check(monkeypatch, case, code):
    monkeypatch.setenv("AEGIS_ENV", "development")
    monkeypatch.setenv("AEGIS_API_KEY", "a" * 32)
    monkeypatch.setenv("AEGIS_LOCAL_SHIELD", "0" if case == "disabled" else "1")
    original = httpx.AsyncClient

    def respond(request):
        assert request.url.host == "127.0.0.1" and request.url.port == 8001
        if case == "redirect":
            return httpx.Response(302, headers={"Location": "https://example.invalid/"})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "service": "NeMo-Shield",
                    "llm": "mock" if case == "mock" else "ollama",
                    "status": "healthy",
                    "local_classifier": "abc",
                },
            )
        return httpx.Response(
            200,
            json={
                "detector_version": "a" if case == "invalid" else "a" * 16,
                "reply": "Tokyo",
                "verdict": "ALLOWED",
            },
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw)
    )
    if code == 200:
        assert (await check_shield())["passed"]
    else:
        with pytest.raises(HTTPException) as exc:
            await check_shield()
        assert exc.value.status_code == code
