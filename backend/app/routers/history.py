import csv
import io
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload

from ..database import get_db
from ..models import FilamentDeduction, PrintJob, Printer, utcnow
from ..schemas import (
    ConfirmPendingDeductionRequest,
    FilamentDeductionOut,
    HistoryKpisOut,
    PrintJobOut,
    ReassignDeductionRequest,
)
from ..services.print_tracker import calculate_weight_from_length_mm
from ..services.reassignment import reassign_or_adjust_deduction
from ..services.spoolman import SpoolmanError
from ..services.ws_manager import ws_manager
from .deps import get_spoolman_client

router = APIRouter(prefix="/api/history", tags=["history"])


def _serialize_job(job: PrintJob) -> PrintJobOut:
    out = PrintJobOut.model_validate(job)
    out.printer_name = job.printer.name if job.printer else f"Printer #{job.printer_id}"
    return out


@router.get("/active", response_model=Optional[PrintJobOut])
def get_active_print(printer_id: Optional[int] = None, db: Session = Depends(get_db)):
    q = (
        db.query(PrintJob)
        .options(
            joinedload(PrintJob.printer),
            joinedload(PrintJob.deductions).joinedload(FilamentDeduction.adjustments),
        )
        .filter(PrintJob.status == "printing")
    )
    if printer_id is not None:
        q = q.filter(PrintJob.printer_id == printer_id)
    job = q.order_by(PrintJob.started_at.desc()).first()
    return _serialize_job(job) if job else None


@router.get("", response_model=list[PrintJobOut])
def list_print_history(
    printer_id: Optional[int] = None,
    days: int = 30,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    q = db.query(PrintJob).options(
        joinedload(PrintJob.printer),
        joinedload(PrintJob.deductions).joinedload(FilamentDeduction.adjustments),
    )
    if printer_id is not None:
        q = q.filter(PrintJob.printer_id == printer_id)
    if days > 0:
        cutoff = utcnow() - timedelta(days=days)
        q = q.filter(PrintJob.started_at >= cutoff)

    jobs = q.order_by(PrintJob.started_at.desc()).limit(limit).all()
    return [_serialize_job(j) for j in jobs]


@router.get("/kpis", response_model=HistoryKpisOut)
def get_history_kpis(
    printer_id: Optional[int] = None,
    days: int = 30,
    db: Session = Depends(get_db),
):
    q = db.query(PrintJob).options(joinedload(PrintJob.deductions))
    if printer_id is not None:
        q = q.filter(PrintJob.printer_id == printer_id)
    if days > 0:
        cutoff = utcnow() - timedelta(days=days)
        q = q.filter(PrintJob.started_at >= cutoff)

    jobs = q.all()
    total_grams = 0.0
    completed = 0
    canceled = 0
    auto_refill = 0
    total_deds = 0
    synced_deds = 0
    pending_deds = 0

    for job in jobs:
        if job.status == "completed":
            completed += 1
        elif job.status in ("canceled", "failed"):
            canceled += 1
        if job.auto_refill_occurred:
            auto_refill += 1
        for d in job.deductions:
            # Active printing jobs haven't finalized yet; don't count them as pending confirmation
            if job.status == "printing":
                continue
            total_deds += 1
            if d.status in ("synced", "adjusted"):
                synced_deds += 1
                total_grams += float(d.deducted_grams or 0.0)
            elif d.status == "pending_confirmation":
                pending_deds += 1

    synced_pct = round((synced_deds / total_deds) * 100.0, 1) if total_deds > 0 else 100.0
    return HistoryKpisOut(
        total_grams_30d=round(total_grams, 1),
        prints_tracked_30d=len(jobs),
        completed_count=completed,
        canceled_count=canceled,
        synced_percent=synced_pct,
        pending_confirmations=pending_deds,
        auto_refill_events=auto_refill,
    )


@router.get("/deductions/{deduction_id}/preview-weight")
async def preview_reassigned_weight(
    deduction_id: int,
    new_spoolman_spool_id: int,
    db: Session = Depends(get_db),
):
    """Preview the density-adjusted weight when reassigning a history deduction to another spool."""
    ded = db.query(FilamentDeduction).filter(FilamentDeduction.id == deduction_id).first()
    if not ded:
        raise HTTPException(status_code=404, detail="Deduction not found")

    spoolman = get_spoolman_client(db)
    if not spoolman.configured:
        raise HTTPException(status_code=400, detail="Spoolman URL not configured")

    try:
        spool = await spoolman.get_spool(new_spoolman_spool_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Spoolman error: {exc}")

    fil = spool.get("filament") or {}
    new_density = float(fil.get("density") or 1.24)
    new_diameter = float(fil.get("diameter") or 1.75)

    recalculated = (
        calculate_weight_from_length_mm(ded.deducted_mm, new_density, new_diameter)
        if ded.deducted_mm > 0
        else ded.deducted_grams
    )
    density_changed = (
        ded.deducted_mm > 0
        and (
            abs(new_density - ded.density_snapshot) > 0.005
            or abs(new_diameter - ded.diameter_snapshot) > 0.01
        )
    )
    return {
        "original_grams": ded.deducted_grams,
        "deducted_mm": ded.deducted_mm,
        "old_density": ded.density_snapshot,
        "new_density": new_density,
        "new_diameter": new_diameter,
        "recalculated_grams": round(recalculated, 2),
        "density_changed": density_changed,
    }


@router.post("/deductions/{deduction_id}/reassign", response_model=FilamentDeductionOut)
async def reassign_deduction(
    deduction_id: int,
    req: ReassignDeductionRequest,
    db: Session = Depends(get_db),
):
    ded = (
        db.query(FilamentDeduction)
        .options(
            joinedload(FilamentDeduction.print_job),
            joinedload(FilamentDeduction.adjustments),
        )
        .filter(FilamentDeduction.id == deduction_id)
        .first()
    )
    if not ded:
        raise HTTPException(status_code=404, detail="Filament deduction not found")

    spoolman = get_spoolman_client(db)
    if not spoolman.configured:
        raise HTTPException(status_code=400, detail="Spoolman URL not configured")

    try:
        updated = await reassign_or_adjust_deduction(db, ded, req, spoolman)
        db.commit()
        db.refresh(updated)
    except SpoolmanError as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))

    await ws_manager.broadcast("history_updated", {"print_job_id": updated.print_job_id, "deduction_id": updated.id})
    return updated


@router.post("/deductions/{deduction_id}/confirm", response_model=FilamentDeductionOut)
async def confirm_pending_deduction(
    deduction_id: int,
    req: ConfirmPendingDeductionRequest,
    db: Session = Depends(get_db),
):
    """Confirm a deduction held in Pending Confirmation and apply it to Spoolman."""
    reassign_req = ReassignDeductionRequest(
        new_spoolman_spool_id=req.spoolman_spool_id,
        override_grams=req.override_grams,
        use_density_recalculation=True,
        also_update_live_slot=req.also_update_live_slot,
        note="Confirmed from Pending Review queue",
    )
    return await reassign_deduction(deduction_id, reassign_req, db)


@router.get("/export.csv")
def export_history_csv(printer_id: Optional[int] = None, days: int = 30, db: Session = Depends(get_db)):
    q = db.query(PrintJob).options(joinedload(PrintJob.printer), joinedload(PrintJob.deductions))
    if printer_id is not None:
        q = q.filter(PrintJob.printer_id == printer_id)
    if days > 0:
        cutoff = utcnow() - timedelta(days=days)
        q = q.filter(PrintJob.started_at >= cutoff)

    jobs = q.order_by(PrintJob.started_at.desc()).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Print ID",
            "Started At",
            "Printer",
            "Filename",
            "Status",
            "Progress %",
            "Slot",
            "Spoolman ID",
            "Spool Name",
            "Material",
            "Deducted (g)",
            "Deducted (mm)",
            "Deduction Status",
            "Auto-Refill",
        ]
    )
    for job in jobs:
        pname = job.printer.name if job.printer else f"Printer #{job.printer_id}"
        for d in job.deductions:
            writer.writerow(
                [
                    job.id,
                    job.started_at.isoformat() if job.started_at else "",
                    pname,
                    job.filename,
                    job.status,
                    job.progress_percent,
                    d.slot_label,
                    d.spoolman_spool_id or "",
                    d.spool_name_snapshot,
                    d.material_snapshot,
                    d.deducted_grams,
                    d.deducted_mm,
                    d.status,
                    "Yes" if d.is_auto_refill_part else "No",
                ]
            )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=bambu_spoolbridge_history.csv"},
    )
