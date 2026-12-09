import uuid
from datetime import date as date_type, datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..auth import require_admin, resolve_ban_state
from ..db import get_db
from ..email_sender import send_email_best_effort
from ..enums import PoolStatus
from ..errors import fail
from ..matching import VEHICLE_RULES
from ..models import AdminAuditLog, Announcement, Pool, PoolMember, User, UserReport, utcnow
from ..push import notify_users
from ..schemas import (
    AdminOverviewOut,
    AdminPoolMemberOut,
    AdminPoolOut,
    AdminPoolUpdateIn,
    AdminReasonIn,
    AdminSuspendIn,
    AdminTransferIn,
    AdminUserDetailOut,
    AdminUserSummary,
    AdminWarnIn,
    AnnouncementIn,
    AnnouncementOut,
    AuditLogPageOut,
    Place,
    ReportOut,
    ReportResolveIn,
    TopRouteOut,
)
from ..services import (
    bookable_at,
    build_settlement,
    default_meeting_point,
    direction_of,
    get_pool_or_404,
    pool_capacity,
    publish_delete,
    publish_pool,
    refresh_derived,
    route_label,
    seats_taken,
    trip_km,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _log(
    db: Session,
    admin: User,
    action: str,
    target_type: str,
    target_id: str,
    reason: str | None = None,
    meta: dict | None = None,
) -> None:
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            reason=reason,
            meta=meta or {},
        )
    )


def _serialize_pool(pool: Pool) -> AdminPoolOut:
    cap = pool_capacity(pool)
    settlement = None
    if (
        pool.status in (PoolStatus.booked, PoolStatus.departed)
        and pool.booker is not None
        and pool.total_fare is not None
    ):
        settlement = build_settlement(pool)
    return AdminPoolOut(
        id=pool.id,
        origin=Place(name=pool.origin_name, lat=pool.origin_lat, lng=pool.origin_lng),
        destination=Place(name=pool.dest_name, lat=pool.dest_lat, lng=pool.dest_lng),
        direction=direction_of(pool.origin_lat, pool.origin_lng, pool.dest_lat, pool.dest_lng),
        distance_km=round(trip_km(pool), 1),
        window_start=pool.window_start,
        window_end=pool.window_end,
        custom_route_note=pool.custom_route_note,
        meeting_point=pool.meeting_point
        or default_meeting_point(pool.origin_name, pool.origin_lat, pool.origin_lng),
        max_seats=pool.max_seats,
        vehicle=pool.vehicle,
        vehicle_seats=cap.vehicle_seats,
        status=pool.status,
        seats_taken=cap.seats_taken,
        seats_open=cap.seats_open,
        total_fare=pool.total_fare,
        booked_via=pool.booked_via,
        booked_at=pool.booked_at,
        whatsapp_group_url=pool.whatsapp_group_url,
        transit_mode=pool.transit_mode,
        transit_code=pool.transit_code,
        transit_time=pool.transit_time,
        bookable_at=bookable_at(pool),
        creator=AdminUserSummary.model_validate(pool.creator),
        members=[
            AdminPoolMemberOut(
                user=AdminUserSummary.model_validate(m.user),
                seats=m.seats,
                is_booker=m.is_booker,
                has_paid=m.has_paid,
                joined_at=m.joined_at,
            )
            for m in pool.members
        ],
        settlement=settlement,
        created_at=pool.created_at,
    )


def _serialize_user(db: Session, user: User) -> AdminUserDetailOut:
    resolve_ban_state(user, db)
    pools_created = db.scalar(select(func.count(Pool.id)).where(Pool.creator_id == user.id)) or 0
    pools_joined = db.scalar(select(func.count(PoolMember.pool_id)).where(PoolMember.user_id == user.id)) or 0
    reports_against = (
        db.scalar(select(func.count(UserReport.id)).where(UserReport.reported_user_id == user.id)) or 0
    )
    active_pools_count = (
        db.scalar(
            select(func.count(PoolMember.pool_id))
            .join(Pool, Pool.id == PoolMember.pool_id)
            .where(
                PoolMember.user_id == user.id,
                Pool.status.in_([PoolStatus.open, PoolStatus.full, PoolStatus.booked]),
            )
        )
        or 0
    )
    past_rides_count = (
        db.scalar(
            select(func.count(PoolMember.pool_id))
            .join(Pool, Pool.id == PoolMember.pool_id)
            .where(
                PoolMember.user_id == user.id,
                Pool.status == PoolStatus.departed,
            )
        )
        or 0
    )
    return AdminUserDetailOut(
        id=user.id,
        name=user.name,
        email=user.email,
        phone=user.phone,
        is_banned=user.is_banned,
        banned_until=user.banned_until,
        ban_reason=user.ban_reason,
        warnings_count=user.warnings_count,
        created_at=user.created_at,
        batch=user.batch,
        upi_id=user.upi_id,
        avatar_url=user.avatar_url,
        oauth_provider=user.oauth_provider,
        token_version=user.token_version,
        is_admin=user.is_admin,
        pools_created=pools_created,
        pools_joined=pools_joined,
        reports_against=reports_against,
        active_pools_count=active_pools_count,
        past_rides_count=past_rides_count,
    )


def _get_user_or_404(db: Session, user_id: uuid.UUID) -> User:
    target = db.get(User, user_id)
    if target is None:
        fail(404, "USER_NOT_FOUND", "User not found")
    return target


@router.get("/overview", response_model=AdminOverviewOut)
def overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_users = db.scalar(select(func.count(User.id))) or 0
    banned_users = db.scalar(select(func.count(User.id)).where(User.is_banned.is_(True))) or 0
    open_pools = db.scalar(select(func.count(Pool.id)).where(Pool.status == PoolStatus.open)) or 0
    full_pools = db.scalar(select(func.count(Pool.id)).where(Pool.status == PoolStatus.full)) or 0
    booked_pools = db.scalar(select(func.count(Pool.id)).where(Pool.status == PoolStatus.booked)) or 0
    departed_pools = db.scalar(select(func.count(Pool.id)).where(Pool.status == PoolStatus.departed)) or 0
    open_reports = db.scalar(select(func.count(UserReport.id)).where(UserReport.status == "open")) or 0
    total_announcements = db.scalar(select(func.count(Announcement.id))) or 0

    active_pool_rows = list(
        db.scalars(
            select(Pool).where(Pool.status.in_([PoolStatus.open, PoolStatus.full, PoolStatus.booked]))
        )
    )
    total_seats = sum(p.max_seats for p in active_pool_rows)
    seats_taken_total = sum(seats_taken(p) for p in active_pool_rows)
    seat_fill_rate = round(seats_taken_total / total_seats, 4) if total_seats > 0 else 0.0

    cutoff = utcnow() - timedelta(days=7)
    recent_signups = db.scalar(select(func.count(User.id)).where(User.created_at >= cutoff)) or 0
    top_route_rows = db.execute(
        select(Pool.origin_name, Pool.dest_name, func.count(Pool.id).label("cnt"))
        .where(Pool.created_at >= cutoff)
        .group_by(Pool.origin_name, Pool.dest_name)
        .order_by(func.count(Pool.id).desc())
        .limit(5)
    ).all()
    top_routes = [
        TopRouteOut(origin=row[0], destination=row[1], count=row[2]) for row in top_route_rows
    ]

    return AdminOverviewOut(
        total_users=total_users,
        banned_users=banned_users,
        active_pools=open_pools + full_pools + booked_pools,
        open_pools=open_pools,
        full_pools=full_pools,
        booked_pools=booked_pools,
        departed_pools=departed_pools,
        open_reports=open_reports,
        total_announcements=total_announcements,
        seats_taken=seats_taken_total,
        total_seats=total_seats,
        seat_fill_rate=seat_fill_rate,
        top_routes=top_routes,
        recent_signups=recent_signups,
    )


@router.get("/pools", response_model=list[AdminPoolOut])
def list_pools(
    q: str = "",
    status: str = "",
    date: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(Pool).order_by(Pool.window_start.desc())
    term = q.strip()
    if term:
        like = f"%{term}%"
        stmt = stmt.where(
            or_(
                Pool.origin_name.ilike(like),
                Pool.dest_name.ilike(like),
                Pool.meeting_point.ilike(like),
                Pool.transit_code.ilike(like),
            )
        )
    if status.strip():
        try:
            pool_status = PoolStatus(status.strip())
        except ValueError:
            fail(400, "INVALID_STATUS", "Invalid pool status")
        stmt = stmt.where(Pool.status == pool_status)
    if date.strip():
        try:
            parsed = date_type.fromisoformat(date.strip())
        except ValueError:
            fail(400, "INVALID_DATE", "Invalid date format, expected YYYY-MM-DD")
        start_dt = datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)
        stmt = stmt.where(Pool.window_start >= start_dt, Pool.window_start < start_dt + timedelta(days=1))
    return [_serialize_pool(p) for p in db.scalars(stmt)]


@router.patch("/pools/{pool_id}", response_model=AdminPoolOut)
def update_pool(
    pool_id: uuid.UUID,
    body: AdminPoolUpdateIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    pool = get_pool_or_404(db, pool_id, lock=True)
    fields = body.model_fields_set
    new_vehicle = body.vehicle if body.vehicle is not None else pool.vehicle
    new_max_seats = body.max_seats if body.max_seats is not None else pool.max_seats
    taken = seats_taken(pool)
    if new_max_seats < taken:
        fail(409, "SEATS_TAKEN", f"Already {taken} seats taken")
    max_allowed = VEHICLE_RULES[new_vehicle].seats
    if new_max_seats > max_allowed:
        fail(400, "TOO_MANY_SEATS", f"Max seats for {new_vehicle.value} is {max_allowed}")

    if body.origin_name is not None:
        pool.origin_name = body.origin_name
    if body.dest_name is not None:
        pool.dest_name = body.dest_name
    if body.window_start is not None or body.window_end is not None:
        new_start = (
            (body.window_start if body.window_start.tzinfo else body.window_start.replace(tzinfo=timezone.utc))
            if body.window_start is not None
            else pool.window_start
        )
        new_end = (
            (body.window_end if body.window_end.tzinfo else body.window_end.replace(tzinfo=timezone.utc))
            if body.window_end is not None
            else pool.window_end
        )
        if new_end <= new_start:
            fail(400, "INVALID_WINDOW", "Window end must be after window start")
        pool.window_start = new_start
        pool.window_end = new_end
    pool.vehicle = new_vehicle
    pool.max_seats = new_max_seats
    if "meeting_point" in fields:
        pool.meeting_point = body.meeting_point or default_meeting_point(
            pool.origin_name, pool.origin_lat, pool.origin_lng
        )
    if "custom_route_note" in fields:
        pool.custom_route_note = body.custom_route_note
    if "whatsapp_group_url" in fields:
        pool.whatsapp_group_url = body.whatsapp_group_url
    if "total_fare" in fields:
        pool.total_fare = body.total_fare
    if "booked_via" in fields:
        pool.booked_via = body.booked_via
    if body.status is not None:
        pool.status = body.status
    refresh_derived(pool)
    _log(
        db,
        admin,
        "pool.update",
        "pool",
        str(pool.id),
        body.reason,
        {"fields": sorted(fields - {"reason"})},
    )
    db.commit()
    db.refresh(pool)
    publish_pool(pool)
    return _serialize_pool(pool)


@router.post("/pools/{pool_id}/cancel")
def cancel_pool(
    pool_id: uuid.UUID,
    body: AdminReasonIn = Body(default_factory=AdminReasonIn),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    pool = get_pool_or_404(db, pool_id, lock=True)
    member_ids = [m.user_id for m in pool.members]
    member_emails = [m.user.email for m in pool.members if m.user and m.user.email]
    route = route_label(pool)
    db.delete(pool)
    _log(
        db,
        admin,
        "pool.cancel",
        "pool",
        str(pool_id),
        body.reason,
        {"route": route, "member_count": len(member_ids)},
    )
    db.commit()
    publish_delete(pool_id)
    reason_suffix = f" Reason: {body.reason}" if body.reason else ""
    msg = f"Your {route} pool was cancelled by an admin.{reason_suffix}"
    notify_users(db, member_ids, "Ride cancelled", msg, "/")
    for email in member_emails:
        send_email_best_effort(email, f"Ride cancelled: {route}", msg, f"<p>{msg}</p>")
    return {"ok": True}


@router.post("/pools/{pool_id}/kick/{user_id}", response_model=AdminPoolOut)
def kick_member(
    pool_id: uuid.UUID,
    user_id: uuid.UUID,
    body: AdminReasonIn = Body(default_factory=AdminReasonIn),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    pool = get_pool_or_404(db, pool_id, lock=True)
    if user_id == pool.creator_id:
        fail(409, "CANNOT_KICK_CREATOR", "Transfer pool ownership before removing the creator")
    member = pool.member(user_id)
    if member is None:
        fail(404, "MEMBER_NOT_FOUND", "User is not a member of this pool")
    kicked_email = member.user.email if member.user else None
    route = route_label(pool)
    db.delete(member)
    db.flush()
    db.refresh(pool)
    refresh_derived(pool)
    _log(
        db,
        admin,
        "pool.kick",
        "pool",
        str(pool.id),
        body.reason,
        {"kicked_user_id": str(user_id)},
    )
    db.commit()
    db.refresh(pool)
    publish_pool(pool)
    reason_suffix = f" Reason: {body.reason}" if body.reason else ""
    msg = f"You were removed from {route}.{reason_suffix}"
    notify_users(db, [user_id], "Removed from ride pool", msg, "/")
    if kicked_email:
        send_email_best_effort(kicked_email, f"Removed from pool: {route}", msg, f"<p>{msg}</p>")
    return _serialize_pool(pool)


@router.post("/pools/{pool_id}/transfer", response_model=AdminPoolOut)
def transfer_pool(
    pool_id: uuid.UUID,
    body: AdminTransferIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    pool = get_pool_or_404(db, pool_id, lock=True)
    if pool.member(body.new_creator_id) is None:
        fail(400, "NOT_A_MEMBER", "New creator must be an active member of this pool")
    old_creator_id = pool.creator_id
    pool.creator_id = body.new_creator_id
    _log(
        db,
        admin,
        "pool.transfer",
        "pool",
        str(pool.id),
        body.reason,
        {"from_user_id": str(old_creator_id), "to_user_id": str(body.new_creator_id)},
    )
    db.commit()
    db.refresh(pool)
    publish_pool(pool)
    return _serialize_pool(pool)


@router.get("/users", response_model=list[AdminUserDetailOut])
def list_users(
    q: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(User).order_by(User.created_at.desc())
    term = q.strip()
    if term:
        like = f"%{term}%"
        stmt = stmt.where(
            or_(User.name.ilike(like), User.email.ilike(like), User.phone.ilike(like))
        )
    users = list(db.scalars(stmt))
    if not users:
        return []
    user_ids = [u.id for u in users]

    created_map = dict(
        db.execute(
            select(Pool.creator_id, func.count(Pool.id))
            .where(Pool.creator_id.in_(user_ids))
            .group_by(Pool.creator_id)
        ).all()
    )
    joined_map = dict(
        db.execute(
            select(PoolMember.user_id, func.count(PoolMember.pool_id))
            .where(PoolMember.user_id.in_(user_ids))
            .group_by(PoolMember.user_id)
        ).all()
    )
    reports_map = dict(
        db.execute(
            select(UserReport.reported_user_id, func.count(UserReport.id))
            .where(UserReport.reported_user_id.in_(user_ids))
            .group_by(UserReport.reported_user_id)
        ).all()
    )
    active_map = dict(
        db.execute(
            select(PoolMember.user_id, func.count(PoolMember.pool_id))
            .join(Pool, Pool.id == PoolMember.pool_id)
            .where(
                PoolMember.user_id.in_(user_ids),
                Pool.status.in_([PoolStatus.open, PoolStatus.full, PoolStatus.booked]),
            )
            .group_by(PoolMember.user_id)
        ).all()
    )
    past_map = dict(
        db.execute(
            select(PoolMember.user_id, func.count(PoolMember.pool_id))
            .join(Pool, Pool.id == PoolMember.pool_id)
            .where(
                PoolMember.user_id.in_(user_ids),
                Pool.status == PoolStatus.departed,
            )
            .group_by(PoolMember.user_id)
        ).all()
    )

    out: list[AdminUserDetailOut] = []
    for u in users:
        resolve_ban_state(u, db)
        out.append(
            AdminUserDetailOut(
                id=u.id,
                name=u.name,
                email=u.email,
                phone=u.phone,
                is_banned=u.is_banned,
                banned_until=u.banned_until,
                ban_reason=u.ban_reason,
                warnings_count=u.warnings_count,
                created_at=u.created_at,
                batch=u.batch,
                upi_id=u.upi_id,
                token_version=u.token_version,
                pools_created=created_map.get(u.id, 0),
                pools_joined=joined_map.get(u.id, 0),
                reports_against=reports_map.get(u.id, 0),
                active_pools_count=active_map.get(u.id, 0),
                past_rides_count=past_map.get(u.id, 0),
            )
        )
    return out


@router.get("/users/{user_id}", response_model=AdminUserDetailOut)
def get_user(
    user_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return _serialize_user(db, _get_user_or_404(db, user_id))


@router.post("/users/{user_id}/ban", response_model=AdminUserDetailOut)
def ban_user(
    user_id: uuid.UUID,
    body: AdminSuspendIn = Body(default_factory=AdminSuspendIn),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id:
        fail(400, "CANNOT_BAN_SELF", "You cannot ban your own account")
    target = _get_user_or_404(db, user_id)
    if body.permanent or body.banned_until is None:
        target.is_banned = True
        target.banned_until = None
        target.ban_reason = body.reason
    else:
        until = (
            body.banned_until
            if body.banned_until.tzinfo
            else body.banned_until.replace(tzinfo=timezone.utc)
        )
        target.is_banned = True
        target.banned_until = until
        target.ban_reason = body.reason
    target.token_version += 1
    _log(
        db,
        admin,
        "user.ban",
        "user",
        str(user_id),
        body.reason,
        {
            "permanent": target.banned_until is None,
            "banned_until": target.banned_until.isoformat() if target.banned_until else None,
        },
    )
    db.commit()
    db.refresh(target)
    return _serialize_user(db, target)


@router.post("/users/{user_id}/unban", response_model=AdminUserDetailOut)
def unban_user(
    user_id: uuid.UUID,
    body: AdminReasonIn = Body(default_factory=AdminReasonIn),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_user_or_404(db, user_id)
    target.is_banned = False
    target.banned_until = None
    target.ban_reason = None
    _log(db, admin, "user.unban", "user", str(user_id), body.reason)
    db.commit()
    db.refresh(target)
    return _serialize_user(db, target)


@router.post("/users/{user_id}/warn", response_model=AdminUserDetailOut)
def warn_user(
    user_id: uuid.UUID,
    body: AdminWarnIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_user_or_404(db, user_id)
    target.warnings_count += 1
    _log(
        db,
        admin,
        "user.warn",
        "user",
        str(user_id),
        body.reason,
        {"warnings_count": target.warnings_count, "send_email": body.send_email},
    )
    db.commit()
    db.refresh(target)
    if body.send_email:
        send_email_best_effort(
            target.email,
            "TravelTrack account warning",
            f"You received a warning from TravelTrack admin:\n\n{body.reason}",
            f"<p>You received a warning from TravelTrack admin:</p><p>{body.reason}</p>",
        )
    return _serialize_user(db, target)


@router.post("/users/{user_id}/force-logout", response_model=AdminUserDetailOut)
def force_logout(
    user_id: uuid.UUID,
    body: AdminReasonIn = Body(default_factory=AdminReasonIn),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_user_or_404(db, user_id)
    target.token_version += 1
    _log(
        db,
        admin,
        "user.force_logout",
        "user",
        str(user_id),
        body.reason,
        {"token_version": target.token_version},
    )
    db.commit()
    db.refresh(target)
    return _serialize_user(db, target)


@router.get("/reports", response_model=list[ReportOut])
def list_reports(
    status: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(UserReport).order_by(UserReport.created_at.desc())
    if status.strip():
        stmt = stmt.where(UserReport.status == status.strip())
    return list(db.scalars(stmt))


@router.post("/reports/{report_id}/resolve", response_model=ReportOut)
def resolve_report(
    report_id: uuid.UUID,
    body: ReportResolveIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    report = db.get(UserReport, report_id)
    if report is None:
        fail(404, "REPORT_NOT_FOUND", "Report not found")
    report.status = body.status
    report.admin_notes = body.admin_notes
    report.resolved_by = admin.id
    report.resolved_at = utcnow()
    _log(
        db,
        admin,
        f"report.{body.status}",
        "report",
        str(report_id),
        body.admin_notes,
        {"reported_user_id": str(report.reported_user_id)},
    )
    db.commit()
    db.refresh(report)
    return report


@router.get("/announcements", response_model=list[AnnouncementOut])
def list_admin_announcements(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return list(db.scalars(select(Announcement).order_by(Announcement.created_at.desc()).limit(50)))


@router.post("/announcements", response_model=AnnouncementOut, status_code=201)
def create_announcement(
    body: AnnouncementIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if body.pool_id is not None:
        get_pool_or_404(db, body.pool_id)
    ann = Announcement(
        admin_id=admin.id,
        pool_id=body.pool_id,
        title=body.title,
        body=body.body,
    )
    db.add(ann)
    db.flush()
    _log(
        db,
        admin,
        "announcement.create",
        "announcement",
        str(ann.id),
        body.title,
        {"pool_id": str(body.pool_id) if body.pool_id else None},
    )
    db.commit()
    db.refresh(ann)
    if body.send_push or body.send_email:
        if body.pool_id is not None:
            recipients = list(
                db.scalars(
                    select(User)
                    .join(PoolMember, PoolMember.user_id == User.id)
                    .where(PoolMember.pool_id == body.pool_id, User.is_banned.is_(False))
                )
            )
        else:
            recipients = list(db.scalars(select(User).where(User.is_banned.is_(False))))
        if body.send_push:
            url = f"/pools/{body.pool_id}" if body.pool_id else "/"
            notify_users(db, [u.id for u in recipients], body.title, body.body, url)
        if body.send_email:
            for u in recipients:
                send_email_best_effort(u.email, body.title, body.body, f"<p>{body.body}</p>")
    return ann


@router.get("/audit-logs", response_model=AuditLogPageOut)
def list_audit_logs(
    page: int = 1,
    limit: int = 25,
    offset: int | None = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    limit = max(1, min(limit, 100))
    resolved_offset = max(0, offset) if offset is not None else (max(1, page) - 1) * limit
    total = db.scalar(select(func.count(AdminAuditLog.id))) or 0
    items = list(
        db.scalars(
            select(AdminAuditLog)
            .order_by(AdminAuditLog.created_at.desc())
            .offset(resolved_offset)
            .limit(limit)
        )
    )
    return AuditLogPageOut(items=items, total=total, limit=limit, offset=resolved_offset)
