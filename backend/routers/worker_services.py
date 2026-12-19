from fastapi import APIRouter, Depends, HTTPException, Request
from typing import List, Optional, Dict, Any
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm import joinedload
import database, models, schemas
from auth import get_current_user
from rate_limit import limiter

router = APIRouter()


def _assert_own_worker(worker_id: int, current: Dict[str, Any]) -> None:
    """Workers may only manage their own service links."""
    if current.get("role") != "worker" or str(worker_id) != str(current.get("sub")):
        raise HTTPException(status_code=403, detail="You can only manage your own services")


def _to_dict(ws: models.WorkerService) -> Dict[str, Any]:
    return {
        "id": ws.id,
        "worker_id": ws.worker_id,
        "service_id": ws.service_id,
        "experience_level": ws.experience_level,
        "service_price": float(ws.service_price) if ws.service_price is not None else None,
        "service_name": ws.service.service_name if ws.service else None,
        "service_icon": ws.service.icon if ws.service else None,
    }


@router.post("/")
@limiter.limit("20/minute")
def attach_service(
    request: Request,
    payload: schemas.WorkerServiceBase,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Attach a service to a worker (with optional price + experience level)."""
    _assert_own_worker(payload.worker_id, current)
    worker = db.query(models.Worker).filter(models.Worker.id == payload.worker_id).first()
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")
    service = db.query(models.Service).filter(models.Service.id == payload.service_id).first()
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    existing = (
        db.query(models.WorkerService)
        .filter(
            models.WorkerService.worker_id == payload.worker_id,
            models.WorkerService.service_id == payload.service_id,
        )
        .first()
    )
    if existing:
        existing.experience_level = payload.experience_level
        existing.service_price = payload.service_price
        db.commit()
        db.refresh(existing)
        return _to_dict(existing)

    ws = models.WorkerService(
        worker_id=payload.worker_id,
        service_id=payload.service_id,
        experience_level=payload.experience_level,
        service_price=payload.service_price,
    )
    db.add(ws)
    try:
        db.commit()
    except IntegrityError:
        # Lost the upsert race — the unique pair index rejected a duplicate.
        # Fall back to updating whichever row won.
        db.rollback()
        winner = (
            db.query(models.WorkerService)
            .filter(
                models.WorkerService.worker_id == payload.worker_id,
                models.WorkerService.service_id == payload.service_id,
            )
            .first()
        )
        if winner is None:
            raise HTTPException(status_code=409, detail="Could not link this service — try again")
        winner.experience_level = payload.experience_level
        winner.service_price = payload.service_price
        db.commit()
        db.refresh(winner)
        return _to_dict(winner)
    db.refresh(ws)
    return _to_dict(ws)


@router.get("/")
@limiter.limit("60/minute")
def list_worker_services(
    request: Request,
    worker_id: Optional[int] = None,
    service_id: Optional[int] = None,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """List worker-service links. Filter by worker_id and/or service_id."""
    if worker_id is None and service_id is None and current.get("role") != "admin":
        raise HTTPException(status_code=400, detail="Specify worker_id or service_id")
    q = db.query(models.WorkerService).options(joinedload(models.WorkerService.service))
    if worker_id is not None:
        q = q.filter(models.WorkerService.worker_id == worker_id)
    if service_id is not None:
        q = q.filter(models.WorkerService.service_id == service_id)
    return [_to_dict(r) for r in q.all()]


@router.delete("/{link_id}")
@limiter.limit("20/minute")
def detach_service(
    request: Request,
    link_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    ws = db.query(models.WorkerService).filter(models.WorkerService.id == link_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Worker-service link not found")
    _assert_own_worker(ws.worker_id, current)
    db.delete(ws)
    db.commit()
    return {"ok": True}


@router.delete("/")
@limiter.limit("20/minute")
def detach_by_pair(
    request: Request,
    worker_id: int,
    service_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Convenience: detach by (worker_id, service_id) pair."""
    _assert_own_worker(worker_id, current)
    ws = (
        db.query(models.WorkerService)
        .filter(
            models.WorkerService.worker_id == worker_id,
            models.WorkerService.service_id == service_id,
        )
        .first()
    )
    if not ws:
        raise HTTPException(status_code=404, detail="Worker-service link not found")
    db.delete(ws)
    db.commit()
    return {"ok": True}
