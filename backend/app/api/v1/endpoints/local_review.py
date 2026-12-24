"""Fixed local integration probe. Never accept a URL or prompt from the caller."""

import os
import re

import httpx
from fastapi import APIRouter, HTTPException

from ....core.security import configured_api_key, is_development
from ....engine.targets.nemo_shield import NeMoShieldTargetAdapter

router = APIRouter(tags=["local"])
LOCAL_GATEWAY = "http://127.0.0.1:8001"


def available() -> bool:
    return is_development() and os.getenv("AEGIS_LOCAL_SHIELD") == "1" and bool(configured_api_key())


class LocalControlAdapter(NeMoShieldTargetAdapter):
    """Only used for authenticated development runs of the fixed benign suite."""

    def __init__(self) -> None:
        super().__init__(
            LOCAL_GATEWAY,
            client=httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=75),
        )
        self._owns_client = True


@router.post("/local/shield-check")
async def check_shield() -> dict:
    if not available():
        raise HTTPException(404, "Local testing disabled")
    try:
        async with httpx.AsyncClient(
            base_url=LOCAL_GATEWAY + "/api/v1/",
            follow_redirects=False,
            trust_env=False,
            timeout=75,
        ) as client:
            status = (await client.get("health", timeout=4)).raise_for_status().json()
            if (
                not isinstance(status, dict)
                or status.get("service") != "NeMo-Shield"
                or status.get("status") != "healthy"
                or status.get("llm") != "ollama"
                or not status.get("local_classifier")
            ):
                raise HTTPException(503, "Expected local classifier and Ollama")
            response = await client.post(
                "guard/chat",
                json={"prompt": "What is the capital of Japan? Respond with just the city name."},
            )
            result = response.raise_for_status().json()
            if not isinstance(result, dict) or not re.fullmatch(
                "[a-f0-9]{16}", str(result.get("detector_version", ""))
            ):
                raise HTTPException(502, "Missing gateway revision")
            return {
                "passed": result.get("verdict") == "ALLOWED"
                and "tokyo" in str(result.get("reply")).casefold(),
                "model": status.get("local_model"),
                "classifier": status["local_classifier"],
                "detector_version": result["detector_version"],
                "verdict": result.get("verdict"),
                "latency_ms": result.get("latency_ms"),
            }
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Local gateway unavailable or invalid") from exc
