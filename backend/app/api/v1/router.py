"""All /api/v1 routes. Everything except /health requires an X-API-Key header."""

from fastapi import APIRouter, Depends

from ...core.security import verify_api_key
from .endpoints import benchmarks, health, local_review

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(benchmarks.router, dependencies=[Depends(verify_api_key)])
api_router.include_router(local_review.router, dependencies=[Depends(verify_api_key)])
