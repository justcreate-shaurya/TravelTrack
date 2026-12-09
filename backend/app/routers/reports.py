from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..db import get_db
from ..errors import fail
from ..models import Announcement, Pool, PoolMember, User, UserReport
from ..schemas import AnnouncementOut, ReportCreateIn, ReportOut

router = APIRouter(tags=["reports"])


@router.post("/reports", response_model=ReportOut, status_code=201)
def create_report(
    body: ReportCreateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if db.get(User, body.reported_user_id) is None:
        fail(404, "USER_NOT_FOUND", "Reported user not found")
    if body.pool_id is not None and db.get(Pool, body.pool_id) is None:
        fail(404, "POOL_NOT_FOUND", "Pool not found")
    report = UserReport(
        reporter_id=user.id,
        reported_user_id=body.reported_user_id,
        pool_id=body.pool_id,
        category=body.category,
        details=body.details,
        status="open",
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.get("/announcements", response_model=list[AnnouncementOut])
def list_announcements(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_pools = select(PoolMember.pool_id).where(PoolMember.user_id == user.id)
    stmt = (
        select(Announcement)
        .where(or_(Announcement.pool_id.is_(None), Announcement.pool_id.in_(user_pools)))
        .order_by(Announcement.created_at.desc())
        .limit(10)
    )
    return list(db.scalars(stmt))
