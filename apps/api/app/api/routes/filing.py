from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_db
from app.schemas.filing import (
    FilingArtifactCreate,
    FilingArtifactRead,
    FilingPackageCreate,
    FilingPackageDetail,
    FilingPackageRead,
    FilingPackageUpdate,
)
from app.services.drafting import filing as filing_service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/filing", tags=["filing-packages"])


@router.get("/matters/{matter_id}/packages", response_model=list[FilingPackageRead])
async def list_packages(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return [
        FilingPackageRead.model_validate(p)
        for p in await filing_service.list_packages(db, actor, matter_id)
    ]


@router.post(
    "/matters/{matter_id}/packages",
    response_model=FilingPackageDetail,
    status_code=201,
)
async def create_package(
    matter_id: UUID,
    payload: FilingPackageCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return FilingPackageDetail.model_validate(
        await filing_service.create_package(db, actor, matter_id, payload)
    )


@router.get("/packages/{package_id}", response_model=FilingPackageDetail)
async def get_package(
    package_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return FilingPackageDetail.model_validate(
        await filing_service.get_package(db, actor, package_id)
    )


@router.patch("/packages/{package_id}", response_model=FilingPackageDetail)
async def update_package(
    package_id: UUID,
    payload: FilingPackageUpdate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return FilingPackageDetail.model_validate(
        await filing_service.update_package(db, actor, package_id, payload)
    )


@router.post("/packages/{package_id}/readiness")
async def rerun_readiness(
    package_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Re-runs the deterministic checks and returns the fresh report. Nothing
    here depends on a model — the score is auditably reproducible."""
    return await filing_service.rerun_readiness(db, actor, package_id)


@router.post("/packages/{package_id}/artifacts", response_model=FilingArtifactRead, status_code=201)
async def add_artifact(
    package_id: UUID,
    payload: FilingArtifactCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return FilingArtifactRead.model_validate(
        await filing_service.add_artifact(db, actor, package_id, payload)
    )


@router.post("/packages/{package_id}/assemble")
async def assemble_package(
    package_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Builds the filing packet zip (index, dates, parties, vakalatnama,
    court fee, annexures) and returns the package with its storage key."""
    package, _path = await filing_service.assemble_package(db, actor, package_id)
    return FilingPackageDetail.model_validate(
        await filing_service.get_package(db, actor, package.id)
    )


@router.get("/packages/{package_id}/download")
async def download_package(
    package_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    package = await filing_service.get_package(db, actor, package_id)
    if not package.generated_storage_key:
        package, _ = await filing_service.assemble_package(db, actor, package_id)
    path = (settings.storage_root / package.generated_storage_key).resolve()
    if not path.exists():
        raise HTTPException(404, "Assembled filing packet is missing")
    return FileResponse(path=path, filename=f"{package.title}.zip", media_type="application/zip")
