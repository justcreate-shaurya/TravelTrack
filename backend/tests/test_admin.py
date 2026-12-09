from app.config import get_settings


def _sign_in(client, email: str, name: str | None = None) -> tuple[str, str]:
    r = client.post("/auth/dev", json={"email": email, "name": name})
    assert r.status_code == 200, r.text
    data = r.json()
    return data["token"], data["user"]["id"]


def test_non_admin_forbidden(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    try:
        tok, uid = _sign_in(client, "student@plaksha.edu.in")
        headers = {"Authorization": f"Bearer {tok}"}
        assert client.get("/admin/users", headers=headers).status_code == 403
        assert client.post(f"/admin/users/{uid}/ban", headers=headers).status_code == 403
    finally:
        get_settings.cache_clear()


def test_admin_ban_and_unban_flow(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "admin@plaksha.edu.in")
    get_settings.cache_clear()
    try:
        admin_tok, admin_id = _sign_in(client, "admin@plaksha.edu.in", "Admin")
        user_tok, user_id = _sign_in(client, "bad.actor@plaksha.edu.in", "Bad Actor")

        admin_h = {"Authorization": f"Bearer {admin_tok}"}
        user_h = {"Authorization": f"Bearer {user_tok}"}

        # Cannot ban self
        r_self = client.post(f"/admin/users/{admin_id}/ban", headers=admin_h)
        assert r_self.status_code == 400
        assert r_self.json()["detail"]["code"] == "CANNOT_BAN_SELF"

        # List users shows admin flag on /me and lists both users
        me_r = client.get("/me", headers=admin_h)
        assert me_r.json()["is_admin"] is True
        users_r = client.get("/admin/users", headers=admin_h)
        assert users_r.status_code == 200
        assert len(users_r.json()) == 2

        # Ban user
        ban_r = client.post(f"/admin/users/{user_id}/ban", headers=admin_h)
        assert ban_r.status_code == 200
        assert ban_r.json()["is_banned"] is True

        # Banned user's existing JWT is rejected everywhere
        me_banned = client.get("/me", headers=user_h)
        assert me_banned.status_code == 403
        assert me_banned.json()["detail"]["code"] == "USER_BANNED"

        # Banned user cannot log back in or request OTP
        relogin = client.post("/auth/dev", json={"email": "bad.actor@plaksha.edu.in"})
        assert relogin.status_code == 403
        assert relogin.json()["detail"]["code"] == "USER_BANNED"

        otp_req = client.post("/auth/otp/request", json={"email": "bad.actor@plaksha.edu.in"})
        assert otp_req.status_code == 403
        assert otp_req.json()["detail"]["code"] == "USER_BANNED"

        # Unban restores access
        unban_r = client.post(f"/admin/users/{user_id}/unban", headers=admin_h)
        assert unban_r.status_code == 200
        assert unban_r.json()["is_banned"] is False
        assert client.get("/me", headers=user_h).status_code == 200
    finally:
        get_settings.cache_clear()

