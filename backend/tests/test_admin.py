from datetime import datetime, timedelta, timezone
import uuid

from app import email_sender, push
from app.config import get_settings
from app.db import SessionLocal
from app.models import User


def _sign_in(client, email: str, name: str | None = None, phone: str | None = None) -> tuple[str, str]:
    r = client.post("/auth/dev", json={"email": email, "name": name})
    assert r.status_code == 200, r.text
    data = r.json()
    tok = data["token"]
    if phone:
        patch = client.patch("/me", json={"phone": phone, "batch": "2027"}, headers={"Authorization": f"Bearer {tok}"})
        assert patch.status_code == 200, patch.text
    return tok, data["user"]["id"]


def _future_window(hours_ahead: int = 4) -> tuple[str, str]:
    start = datetime.now(timezone.utc) + timedelta(hours=hours_ahead)
    end = start + timedelta(hours=1)
    return start.isoformat(), end.isoformat()


def _create_pool(client, headers: dict, max_seats: int = 3, vehicle: str = "auto") -> dict:
    start, end = _future_window()
    r = client.post(
        "/pools",
        headers=headers,
        json={
            "origin": {"name": "Plaksha", "lat": 30.631, "lng": 76.725},
            "destination": {"name": "Chandigarh Airport", "lat": 30.673, "lng": 76.788},
            "window_start": start,
            "window_end": end,
            "vehicle": vehicle,
            "max_seats": max_seats,
            "my_seats": 1,
            "force": True,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_non_admin_forbidden(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    try:
        tok, uid = _sign_in(client, "student@plaksha.edu.in")
        h = {"Authorization": f"Bearer {tok}"}
        fake_id = str(uuid.uuid4())
        assert client.get("/admin/overview", headers=h).status_code == 403
        assert client.get("/admin/pools", headers=h).status_code == 403
        assert client.patch(f"/admin/pools/{fake_id}", json={}, headers=h).status_code == 403
        assert client.post(f"/admin/pools/{fake_id}/cancel", json={}, headers=h).status_code == 403
        assert client.post(f"/admin/pools/{fake_id}/kick/{uid}", json={}, headers=h).status_code == 403
        assert client.post(f"/admin/pools/{fake_id}/transfer", json={"new_creator_id": uid}, headers=h).status_code == 403
        assert client.get("/admin/users", headers=h).status_code == 403
        assert client.get(f"/admin/users/{uid}", headers=h).status_code == 403
        assert client.post(f"/admin/users/{uid}/ban", headers=h).status_code == 403
        assert client.post(f"/admin/users/{uid}/unban", headers=h).status_code == 403
        assert client.post(f"/admin/users/{uid}/warn", json={"reason": "x"}, headers=h).status_code == 403
        assert client.post(f"/admin/users/{uid}/force-logout", headers=h).status_code == 403
        assert client.get("/admin/reports", headers=h).status_code == 403
        assert client.post(f"/admin/reports/{fake_id}/resolve", json={"status": "resolved"}, headers=h).status_code == 403
        assert client.post("/admin/announcements", json={"title": "Hi", "body": "All"}, headers=h).status_code == 403
        assert client.get("/admin/audit-logs", headers=h).status_code == 403
    finally:
        get_settings.cache_clear()


def test_admin_ban_unban_and_temp_suspension(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    try:
        admin_tok, admin_id = _sign_in(client, "admin@plaksha.edu.in", "Admin")
        user_tok, user_id = _sign_in(client, "bad.actor@plaksha.edu.in", "Bad Actor", phone="9876543210")
        admin_h = {"Authorization": f"Bearer {admin_tok}"}
        user_h = {"Authorization": f"Bearer {user_tok}"}

        r_self = client.post(f"/admin/users/{admin_id}/ban", headers=admin_h)
        assert r_self.status_code == 400
        assert r_self.json()["detail"]["code"] == "CANNOT_BAN_SELF"

        assert client.get("/me", headers=admin_h).json()["is_admin"] is True
        users_r = client.get("/admin/users", headers=admin_h)
        assert users_r.status_code == 200
        assert len(users_r.json()) == 2

        ban_r = client.post(
            f"/admin/users/{user_id}/ban",
            json={"permanent": True, "reason": "No-show"},
            headers=admin_h,
        )
        assert ban_r.status_code == 200
        assert ban_r.json()["is_banned"] is True
        assert ban_r.json()["ban_reason"] == "No-show"

        me_banned = client.get("/me", headers=user_h)
        assert me_banned.status_code == 401
        assert me_banned.json()["detail"]["code"] == "BAD_TOKEN"

        relogin = client.post("/auth/dev", json={"email": "bad.actor@plaksha.edu.in"})
        assert relogin.status_code == 403
        assert relogin.json()["detail"]["code"] == "USER_BANNED"

        otp_req = client.post("/auth/otp/request", json={"email": "bad.actor@plaksha.edu.in"})
        assert otp_req.status_code == 403
        assert otp_req.json()["detail"]["code"] == "USER_BANNED"

        unban_r = client.post(f"/admin/users/{user_id}/unban", json={"reason": "Appealed"}, headers=admin_h)
        assert unban_r.status_code == 200
        assert unban_r.json()["is_banned"] is False

        fresh_tok, _ = _sign_in(client, "bad.actor@plaksha.edu.in")
        fresh_h = {"Authorization": f"Bearer {fresh_tok}"}
        assert client.get("/me", headers=fresh_h).status_code == 200

        future_until = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
        temp_ban = client.post(
            f"/admin/users/{user_id}/ban",
            json={"permanent": False, "banned_until": future_until, "reason": "24h cooldown"},
            headers=admin_h,
        )
        assert temp_ban.status_code == 200
        assert temp_ban.json()["is_banned"] is True
        assert temp_ban.json()["banned_until"] is not None
        assert client.post("/auth/dev", json={"email": "bad.actor@plaksha.edu.in"}).status_code == 403

        with SessionLocal() as db:
            u = db.get(User, uuid.UUID(user_id))
            u.banned_until = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()

        detail = client.get(f"/admin/users/{user_id}", headers=admin_h).json()
        assert detail["is_banned"] is False
        assert detail["banned_until"] is None
        after_exp_tok, _ = _sign_in(client, "bad.actor@plaksha.edu.in")
        assert client.get("/me", headers={"Authorization": f"Bearer {after_exp_tok}"}).status_code == 200
    finally:
        get_settings.cache_clear()


def test_admin_warn_force_logout_and_user_search(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    sent_emails = []
    monkeypatch.setattr(email_sender, "send_email", lambda to, subj, txt, html: sent_emails.append((to, subj)))
    try:
        admin_tok, _ = _sign_in(client, "admin@plaksha.edu.in", "Admin")
        user_tok, user_id = _sign_in(client, "rider.one@plaksha.edu.in", "Rider One", phone="9111222333")
        admin_h = {"Authorization": f"Bearer {admin_tok}"}
        user_h = {"Authorization": f"Bearer {user_tok}"}

        q_res = client.get("/admin/users?q=9111222333", headers=admin_h)
        assert q_res.status_code == 200
        assert len(q_res.json()) == 1
        assert q_res.json()[0]["id"] == user_id

        assert client.get(f"/admin/users/{uuid.uuid4()}", headers=admin_h).status_code == 404

        w1 = client.post(
            f"/admin/users/{user_id}/warn",
            json={"reason": "Late to pickup", "send_email": True},
            headers=admin_h,
        )
        assert w1.status_code == 200
        assert w1.json()["warnings_count"] == 1
        assert len(sent_emails) == 1

        w2 = client.post(
            f"/admin/users/{user_id}/warn",
            json={"reason": "Second warning", "send_email": False},
            headers=admin_h,
        )
        assert w2.status_code == 200
        assert w2.json()["warnings_count"] == 2
        assert len(sent_emails) == 1

        fl = client.post(f"/admin/users/{user_id}/force-logout", json={"reason": "Security"}, headers=admin_h)
        assert fl.status_code == 200
        assert fl.json()["token_version"] == 1

        assert client.get("/me", headers=user_h).status_code == 401
        new_tok, _ = _sign_in(client, "rider.one@plaksha.edu.in")
        assert client.get("/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 200
    finally:
        get_settings.cache_clear()


def test_admin_pool_interventions(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    pushed = []
    monkeypatch.setattr(push, "notify_users", lambda db, ids, title, body, url="/": pushed.append((list(ids), title)) or 0)
    monkeypatch.setattr(email_sender, "send_email_best_effort", lambda *a, **kw: True)
    try:
        admin_tok, _ = _sign_in(client, "admin@plaksha.edu.in", "Admin")
        c_tok, c_id = _sign_in(client, "creator@plaksha.edu.in", "Creator", phone="9000000001")
        r_tok, r_id = _sign_in(client, "rider@plaksha.edu.in", "Rider", phone="9000000002")
        o_tok, o_id = _sign_in(client, "outsider@plaksha.edu.in", "Outsider", phone="9000000003")
        admin_h = {"Authorization": f"Bearer {admin_tok}"}
        c_h = {"Authorization": f"Bearer {c_tok}"}
        r_h = {"Authorization": f"Bearer {r_tok}"}

        pool = _create_pool(client, c_h, max_seats=2, vehicle="auto")
        pid = pool["id"]
        join_r = client.post(f"/pools/{pid}/join", json={"seats": 1}, headers=r_h)
        assert join_r.status_code == 200
        assert join_r.json()["status"] == "full"

        day = pool["window_start"][:10]
        listed = client.get(f"/admin/pools?q=Airport&status=full&date={day}", headers=admin_h)
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        ap = listed.json()[0]
        assert ap["creator"]["email"] == "creator@plaksha.edu.in"
        assert len(ap["members"]) == 2
        assert ap["seats_taken"] == 2
        assert ap["seats_open"] == 0

        too_small = client.patch(f"/admin/pools/{pid}", json={"max_seats": 1}, headers=admin_h)
        assert too_small.status_code == 422

        bad_cap = client.patch(f"/admin/pools/{pid}", json={"vehicle": "auto", "max_seats": 5}, headers=admin_h)
        assert bad_cap.status_code == 400

        edited = client.patch(
            f"/admin/pools/{pid}",
            json={
                "vehicle": "sedan",
                "max_seats": 4,
                "meeting_point": "Gate 2",
                "origin_name": "Plaksha Gate",
                "dest_name": "IXC Airport",
                "reason": "Bigger cab",
            },
            headers=admin_h,
        )
        assert edited.status_code == 200
        assert edited.json()["vehicle"] == "sedan"
        assert edited.json()["max_seats"] == 4
        assert edited.json()["seats_open"] == 2
        assert edited.json()["status"] == "open"
        assert edited.json()["meeting_point"] == "Gate 2"
        assert edited.json()["origin"]["name"] == "Plaksha Gate"
        assert edited.json()["destination"]["name"] == "IXC Airport"

        new_start, new_end = _future_window(6)
        bad_win = client.patch(
            f"/admin/pools/{pid}",
            json={"window_start": new_end, "window_end": new_start},
            headers=admin_h,
        )
        assert bad_win.status_code == 422

        good_win = client.patch(
            f"/admin/pools/{pid}",
            json={"window_start": new_start, "window_end": new_end},
            headers=admin_h,
        )
        assert good_win.status_code == 200

        c_detail = client.get(f"/admin/users/{c_id}", headers=admin_h)
        assert c_detail.status_code == 200
        assert c_detail.json()["active_pools_count"] == 1
        assert c_detail.json()["past_rides_count"] == 0

        shrink_err = client.patch(f"/admin/pools/{pid}", json={"max_seats": 2}, headers=admin_h)
        assert shrink_err.status_code == 200
        assert shrink_err.json()["status"] == "full"

        kick_creator = client.post(f"/admin/pools/{pid}/kick/{c_id}", json={"reason": "test"}, headers=admin_h)
        assert kick_creator.status_code == 409

        kick_missing = client.post(f"/admin/pools/{pid}/kick/{o_id}", json={}, headers=admin_h)
        assert kick_missing.status_code == 404

        kicked = client.post(f"/admin/pools/{pid}/kick/{r_id}", json={"reason": "Duplicate"}, headers=admin_h)
        assert kicked.status_code == 200
        assert kicked.json()["seats_taken"] == 1
        assert kicked.json()["seats_open"] == 1
        assert kicked.json()["status"] == "open"

        assert client.post(f"/pools/{pid}/join", json={"seats": 1}, headers=r_h).status_code == 200

        bad_transfer = client.post(
            f"/admin/pools/{pid}/transfer",
            json={"new_creator_id": o_id, "reason": "test"},
            headers=admin_h,
        )
        assert bad_transfer.status_code == 400

        transferred = client.post(
            f"/admin/pools/{pid}/transfer",
            json={"new_creator_id": r_id, "reason": "Creator left"},
            headers=admin_h,
        )
        assert transferred.status_code == 200
        assert transferred.json()["creator"]["id"] == r_id

        cancelled = client.post(f"/admin/pools/{pid}/cancel", json={"reason": "Weather"}, headers=admin_h)
        assert cancelled.status_code == 200
        assert cancelled.json() == {"ok": True}
        assert client.get(f"/pools/{pid}", headers=c_h).status_code == 404
    finally:
        get_settings.cache_clear()


def test_reports_announcements_overview_and_audit_logs(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    monkeypatch.setattr(push, "notify_users", lambda *a, **kw: 0)
    monkeypatch.setattr(email_sender, "send_email_best_effort", lambda *a, **kw: True)
    try:
        admin_tok, admin_id = _sign_in(client, "admin@plaksha.edu.in", "Admin")
        u1_tok, u1_id = _sign_in(client, "u1@plaksha.edu.in", "User One", phone="9000000011")
        u2_tok, u2_id = _sign_in(client, "u2@plaksha.edu.in", "User Two", phone="9000000012")
        admin_h = {"Authorization": f"Bearer {admin_tok}"}
        u1_h = {"Authorization": f"Bearer {u1_tok}"}
        u2_h = {"Authorization": f"Bearer {u2_tok}"}

        pool = _create_pool(client, u1_h, max_seats=3, vehicle="sedan")
        pid = pool["id"]

        rep = client.post(
            "/reports",
            json={"reported_user_id": u2_id, "pool_id": pid, "category": "no_show", "details": "Did not arrive"},
            headers=u1_h,
        )
        assert rep.status_code == 201
        rid = rep.json()["id"]
        assert rep.json()["status"] == "open"

        open_reps = client.get("/admin/reports?status=open", headers=admin_h)
        assert open_reps.status_code == 200
        assert len(open_reps.json()) == 1
        assert open_reps.json()[0]["reporter"]["email"] == "u1@plaksha.edu.in"
        assert open_reps.json()[0]["reported_user"]["email"] == "u2@plaksha.edu.in"

        ov_before = client.get("/admin/overview", headers=admin_h).json()
        assert ov_before["total_users"] == 3
        assert ov_before["active_pools"] == 1
        assert ov_before["open_pools"] == 1
        assert ov_before["open_reports"] == 1
        assert ov_before["seats_taken"] == 1
        assert ov_before["total_seats"] == 3
        assert ov_before["seat_fill_rate"] == round(1 / 3, 4)
        assert ov_before["recent_signups"] == 3
        assert ov_before["top_routes"] == [
            {"origin": "Plaksha", "destination": "Chandigarh Airport", "count": 1}
        ]

        resolved = client.post(
            f"/admin/reports/{rid}/resolve",
            json={"status": "resolved", "admin_notes": "Warned user"},
            headers=admin_h,
        )
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"
        assert resolved.json()["resolved_by"] == admin_id
        assert resolved.json()["resolved_at"] is not None

        a_global = client.post(
            "/admin/announcements",
            json={"title": "Campus Alert", "body": "Gate 1 closed", "send_push": True, "send_email": True},
            headers=admin_h,
        )
        assert a_global.status_code == 201

        a_pool = client.post(
            "/admin/announcements",
            json={"title": "Pool Note", "body": "Meet at Gate 2", "pool_id": pid, "send_push": False},
            headers=admin_h,
        )
        assert a_pool.status_code == 201

        u1_anns = client.get("/announcements", headers=u1_h).json()
        u2_anns = client.get("/announcements", headers=u2_h).json()
        assert len(u1_anns) == 2
        assert len(u2_anns) == 1
        assert u2_anns[0]["title"] == "Campus Alert"

        ov_after = client.get("/admin/overview", headers=admin_h).json()
        assert ov_after["open_reports"] == 0
        assert ov_after["total_announcements"] == 2

        logs_p1 = client.get("/admin/audit-logs?page=1&limit=2", headers=admin_h)
        assert logs_p1.status_code == 200
        page1 = logs_p1.json()
        assert page1["total"] == 3
        assert page1["limit"] == 2
        assert page1["offset"] == 0
        assert len(page1["items"]) == 2
        assert page1["items"][0]["action"] == "announcement.create"

        logs_p2 = client.get("/admin/audit-logs?offset=2&limit=2", headers=admin_h).json()
        assert logs_p2["offset"] == 2
        assert len(logs_p2["items"]) == 1
        assert logs_p2["items"][0]["action"] == "report.resolved"
        assert logs_p2["items"][0]["admin"]["email"] == "admin@plaksha.edu.in"
    finally:
        get_settings.cache_clear()
