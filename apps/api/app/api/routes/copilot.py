from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.copilot import CopilotChatRead, CopilotChatRequest
from app.services.copilot import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/copilot", tags=["practice-copilot"])


@router.post("/chat", response_model=CopilotChatRead, status_code=status.HTTP_201_CREATED)
async def chat(
    payload: CopilotChatRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """One copilot turn against a matter.

    Answers from the record (or a model, when configured and opted in), and
    proposes typed actions — recorded on a run, PENDING, awaiting the same
    approval gate every other agent action uses. Nothing is executed here.
    """
    return await service.chat(
        db,
        matter_id=payload.matter_id,
        message=payload.message,
        output_language=payload.output_language,
        allow_remote=payload.allow_remote,
    )
