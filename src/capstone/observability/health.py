"""`/health` and `/version`, the same in the coordinator and the shards."""

import os

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}  # liveness only: it checks no other node


@router.get("/version")
async def version() -> dict[str, str]:
    return {"version": os.environ.get("BUILD_VERSION", "unknown")}
