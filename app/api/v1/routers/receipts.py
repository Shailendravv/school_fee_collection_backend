from fastapi import APIRouter

from app.api.v1.params import StaffOrParent
from app.core.deps import SessionDep
from app.schemas.collections import ReceiptRead
from app.schemas.common import Envelope
from app.services import receipts

router = APIRouter(prefix="/receipts", tags=["receipts"])


@router.get("/{receipt_no}")
async def get_receipt(
    receipt_no: str, session: SessionDep, actor: StaffOrParent
) -> Envelope[ReceiptRead]:
    return Envelope(data=await receipts.get(session, actor, receipt_no))
