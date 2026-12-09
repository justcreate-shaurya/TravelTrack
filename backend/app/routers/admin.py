import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..errors import fail
from ..models import User
from ..schemas import AdminUserOut

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[AdminUserOut])
def list_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return list(db.scalars(select(User).order_by(User.created_at.desc())))


@router.post("/users/{user_id}/ban", response_model=AdminUserOut)
def ban_user(user_id: uuid.UUID, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin.id:
        fail(400, "CANNOT_BAN_SELF", "You cannot ban your own account")
    target = db.get(User, user_id)
    if target is None:
        fail(404, "USER_NOT_FOUND", "User not found")
    target.is_banned = True
    db.commit()
    db.refresh(target)
    return target


@router.post("/users/{user_id}/unban", response_model=AdminUserOut)
def unban_user(user_id: uuid.UUID, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        fail(404, "USER_NOT_FOUND", "User not found")
    target.is_banned = False
    db.commit()
    db.refresh(target)
    return target

