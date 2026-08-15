from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.medical import (
    DamagesLedgerRead,
    DamagesRead,
    DemandPackageRead,
    DemandPackageRequest,
    MedicalChronologyRead,
    MedicalGapRead,
    MedicalRecordCreate,
    MedicalRecordRead,
)
from app.services.medical import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(tags=["medical"])


@router.post("/matters/{matter_id}/medical/records", response_model=MedicalRecordRead)
async def create_medical_record(
    matter_id: UUID,
    payload: MedicalRecordCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> MedicalRecordRead:
    return await service.extract_record(
        db,
        actor,
        matter_id,
        text=payload.text,
        document_id=payload.document_id,
        record_type=payload.record_type,
    )


@router.get("/matters/{matter_id}/medical/records", response_model=list[MedicalRecordRead])
async def list_medical_records(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[MedicalRecordRead]:
    return await service.list_records(db, actor, matter_id)


@router.get(
    "/matters/{matter_id}/medical/chronology",
    response_model=list[MedicalChronologyRead],
)
async def get_medical_chronology(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[MedicalChronologyRead]:
    return await service.build_chronology(db, actor, matter_id)


@router.post("/matters/{matter_id}/medical/gaps", response_model=list[MedicalGapRead])
async def refresh_medical_gaps(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[MedicalGapRead]:
    return await service.detect_gaps(db, actor, matter_id)


@router.get("/matters/{matter_id}/medical/gaps", response_model=list[MedicalGapRead])
async def list_medical_gaps(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[MedicalGapRead]:
    return await service.list_gaps(db, actor, matter_id)


@router.get("/matters/{matter_id}/medical/ledger", response_model=list[DamagesLedgerRead])
async def get_medical_ledger(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[DamagesLedgerRead]:
    return await service.list_ledger(db, actor, matter_id)


@router.post("/matters/{matter_id}/medical/damages", response_model=DamagesRead)
async def compute_medical_damages(
    matter_id: UUID,
    payload: DemandPackageRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> DamagesRead:
    return await service.compute_damages(
        db,
        actor,
        matter_id,
        victim_age=payload.victim_age,
        monthly_income=payload.monthly_income,
        disability_percent=payload.disability_percent,
        fatal=payload.fatal,
        pain_and_suffering=payload.pain_and_suffering,
        transport=payload.transport,
        attendant=payload.attendant,
        funeral=payload.funeral,
    )


@router.post("/matters/{matter_id}/medical/demand", response_model=DemandPackageRead)
async def generate_medical_demand(
    matter_id: UUID,
    payload: DemandPackageRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> DemandPackageRead:
    return await service.generate_demand_package(
        db,
        actor,
        matter_id,
        victim_age=payload.victim_age,
        monthly_income=payload.monthly_income,
        disability_percent=payload.disability_percent,
        fatal=payload.fatal,
        pain_and_suffering=payload.pain_and_suffering,
        transport=payload.transport,
        attendant=payload.attendant,
        funeral=payload.funeral,
    )
