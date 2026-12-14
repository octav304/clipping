"""Disk usage and safe cleanup."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import storage_manager as sm

router = APIRouter(prefix="/api/storage", tags=["storage"])


class CleanupIn(BaseModel):
    kinds: list[Literal["tmp", "orphans", "rejected_renders", "old_exports"]] = Field(min_length=1)
    older_than_days: int = Field(30, ge=0, le=3650)  # only used by old_exports
    dry_run: bool = True  # preview by default; send false to really delete


def _public(plan: dict) -> dict:
    return {k: {"bytes": v["bytes"], "count": v["count"], "items": [{"label": i.label, "bytes": i.bytes} for i in v["items"]][:200]}
            for k, v in plan.items()}


@router.get("")
def storage_usage(db: Session = Depends(get_db)):
    return sm.usage(db)


@router.post("/cleanup")
def cleanup(body: CleanupIn, db: Session = Depends(get_db)):
    kinds = list(dict.fromkeys(body.kinds))
    try:
        if body.dry_run:
            return {"dry_run": True, "plan": _public(sm.plan(db, kinds, body.older_than_days))}
        return {"dry_run": False, **sm.apply(db, kinds, body.older_than_days)}
    except ValueError as e:
        raise HTTPException(422, str(e))
