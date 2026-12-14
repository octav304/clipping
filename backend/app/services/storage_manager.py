"""Disk usage report and *safe* cleanup.

Safe means: the original videos, their preview proxies, approved/pending clip renders, assets in use and
anything the database still points at are never touched. Cleanup only removes things that can be recreated
(renders of rejected clips, old export ZIPs, temp files) or that nothing refers to (orphans). Every cleanup
can be previewed first (dry run) and reports exactly what it removed.
"""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..storage import get_storage

S = get_settings()
CATEGORIES = ("sources", "clips", "exports", "assets")
KINDS = ("tmp", "orphans", "rejected_renders", "old_exports")
TMP_MIN_AGE_S = 3600


def path_size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    total = 0
    for root, _dirs, files in _walk(p):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


def _walk(p: Path):
    import os
    return os.walk(p) if p.exists() else iter(())


def _id_dirs(category: str) -> dict[int, Path]:
    base = get_storage().local_path(category)
    out: dict[int, Path] = {}
    if base.is_dir():
        for d in base.iterdir():
            if d.name.isdigit():
                out[int(d.name)] = d
    return out


def usage(db: Session) -> dict:
    sizes = {c: {i: path_size(p) for i, p in _id_dirs(c).items()} for c in CATEGORIES}
    by_cat = {c: sum(v.values()) for c, v in sizes.items()}
    tmp = path_size(S.tmp_dir)
    dbf = S.data_dir / "clipfactory.db"
    db_size = sum(path_size(f) for f in S.data_dir.glob("clipfactory.db*") if f.is_file()) if dbf.exists() else 0
    camps = []
    for c in db.scalars(select(m.Campaign).order_by(m.Campaign.id)):
        vids = [v.id for v in db.scalars(select(m.SourceVideo).where(m.SourceVideo.campaign_id == c.id))]
        clip_ids = [x.id for x in db.scalars(select(m.Clip).where(m.Clip.campaign_id == c.id))]
        exp_ids = [x.id for x in db.scalars(select(m.Export).where(m.Export.campaign_id == c.id))]
        camps.append({
            "campaign_id": c.id, "name": c.name,
            "sources": sum(sizes["sources"].get(i, 0) for i in vids),
            "clips": sum(sizes["clips"].get(i, 0) for i in clip_ids),
            "exports": sum(sizes["exports"].get(i, 0) for i in exp_ids),
        })
        camps[-1]["total"] = camps[-1]["sources"] + camps[-1]["clips"] + camps[-1]["exports"]
    du = shutil.disk_usage(S.data_dir)
    return {
        "categories": {**by_cat, "tmp": tmp, "database": db_size},
        "app_total": sum(by_cat.values()) + tmp + db_size,
        "campaigns": camps,
        "disk": {"total": du.total, "free": du.free, "used": du.used},
        "data_dir": str(S.data_dir),
        "reclaimable": {k: v["bytes"] for k, v in plan(db, KINDS).items()},
    }


@dataclass
class Item:
    kind: str
    label: str
    bytes: int
    action: tuple = field(default_factory=tuple)   # (op, arg…) — executed by apply()


def plan(db: Session, kinds, older_than_days: int = 30) -> dict[str, dict]:
    """What cleanup *would* remove, per kind. Nothing is deleted here."""
    out: dict[str, dict] = {}
    for kind in kinds:
        items: list[Item] = []
        if kind == "tmp":
            running = {f"job{j}" for j in db.scalars(select(m.Job.id).where(m.Job.status == "running"))}
            now = time.time()
            for p in (S.tmp_dir.iterdir() if S.tmp_dir.is_dir() else []):
                if p.name in running or now - p.stat().st_mtime < TMP_MIN_AGE_S:
                    continue
                items.append(Item(kind, f"tmp/{p.name}", path_size(p), ("rm", str(p))))
        elif kind == "orphans":
            known = {
                "sources": set(db.scalars(select(m.SourceVideo.id))),
                "clips": set(db.scalars(select(m.Clip.id))),
                "exports": set(db.scalars(select(m.Export.id))),
                "assets": set(db.scalars(select(m.Asset.id))),
            }
            for cat in CATEGORIES:
                for i, p in _id_dirs(cat).items():
                    if i not in known[cat]:
                        items.append(Item(kind, f"{cat}/{i} (no database record)", path_size(p), ("rm", str(p))))
        elif kind == "rejected_renders":
            for c in db.scalars(select(m.Clip).where(m.Clip.approval == "rejected", m.Clip.output_key.is_not(None))):
                size = path_size(get_storage().local_path(f"clips/{c.id}"))
                if size:
                    items.append(Item(kind, f"clip #{c.number:03d} · {c.title[:50]}", size, ("clip", c.id)))
        elif kind == "old_exports":
            cutoff = datetime.utcnow() - timedelta(days=max(0, older_than_days))
            for e in db.scalars(select(m.Export).where(m.Export.created_at < cutoff, m.Export.status.in_(("ready", "failed")))):
                items.append(Item(kind, f"export #{e.id} · {e.filename}", path_size(get_storage().local_path(f"exports/{e.id}")), ("export", e.id)))
        else:
            raise ValueError(f"Unknown cleanup kind '{kind}'. Use: {', '.join(KINDS)}")
        out[kind] = {"bytes": sum(i.bytes for i in items), "count": len(items), "items": items}
    return out


def apply(db: Session, kinds, older_than_days: int = 30) -> dict:
    """Delete what `plan` lists. Returns what was removed, and what failed (a failure never aborts the rest)."""
    planned = plan(db, kinds, older_than_days)
    storage = get_storage()
    freed, removed, errors = 0, [], []
    for kind, p in planned.items():
        for it in p["items"]:
            try:
                op = it.action
                if op[0] == "rm":
                    path = Path(op[1])
                    shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
                elif op[0] == "clip":
                    c = db.get(m.Clip, op[1])
                    storage.delete_prefix(f"clips/{c.id}")
                    c.output_key = c.thumbnail_key = c.render_hash = None
                    c.out_duration = c.out_width = c.out_height = c.out_size = c.qc = None
                    c.status, c.error = "cancelled", "Render files were removed to free disk space. Press Render to create them again."
                    db.commit()
                elif op[0] == "export":
                    e = db.get(m.Export, op[1])
                    storage.delete_prefix(f"exports/{e.id}")
                    db.delete(e)
                    db.commit()
                freed += it.bytes
                removed.append({"kind": kind, "label": it.label, "bytes": it.bytes})
            except Exception as ex:  # noqa: BLE001
                db.rollback()
                errors.append({"kind": kind, "label": it.label, "error": str(ex)})
    return {"freed": freed, "removed": removed, "errors": errors}
