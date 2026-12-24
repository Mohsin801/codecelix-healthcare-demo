import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.redis_client import get_redis
from app.services.booking import BookingError, BookingService
from app.services.pms import Booking, MockPMS, NewBooking, RowId, SlotInfo
from app.services.slot_lock import SlotLock

router = APIRouter(prefix="/api/v1/pms", tags=["pms"])


class ReserveRequest(BaseModel):
    slot_id: RowId
    session_id: uuid.UUID


class ReserveResponse(BaseModel):
    slot_id: int
    expires_in_seconds: int


def get_booking_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> BookingService:
    return BookingService(MockPMS(session), SlotLock(redis))


Service = Annotated[BookingService, Depends(get_booking_service)]


async def booking_error_response(request: Request, error: BookingError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": error.code, "message": error.message}}, status_code=error.status_code
    )


@router.get("/slots")
async def list_slots(
    service: Service,
    specialty_id: Annotated[RowId, Query()],
    branch_id: Annotated[RowId, Query()],
) -> list[SlotInfo]:
    return await service.list_free_slots(specialty_id, branch_id)


@router.post("/reserve")
async def reserve_slot(service: Service, body: ReserveRequest) -> ReserveResponse:
    seconds_left = await service.reserve(body.slot_id, body.session_id)
    return ReserveResponse(slot_id=body.slot_id, expires_in_seconds=seconds_left)


@router.post("/booking", status_code=status.HTTP_201_CREATED)
async def book_slot(service: Service, body: NewBooking) -> Booking:
    return await service.book(body)
