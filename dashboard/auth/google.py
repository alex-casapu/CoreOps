import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import aiosqlite
import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from auth.jwt import create_token
from models.db import DB_PATH

router = APIRouter()

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"


def _cfg() -> tuple[str, str, str, str]:
    client_id = os.environ["GOOGLE_CLIENT_ID"]
    client_secret = os.environ["GOOGLE_CLIENT_SECRET"]
    redirect_uri = os.environ["DASHBOARD_URL"].rstrip("/") + "/auth/callback"
    dashboard_url = os.environ["DASHBOARD_URL"]
    return client_id, client_secret, redirect_uri, dashboard_url


@router.get("/login")
async def login():
    client_id, _, redirect_uri, _ = _cfg()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
    }
    return RedirectResponse(f"{_GOOGLE_AUTH_URL}?{urlencode(params)}")


@router.get("/callback")
async def callback(code: str):
    client_id, client_secret, redirect_uri, dashboard_url = _cfg()

    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )

    if token_resp.status_code != 200:
        raise HTTPException(400, "Token exchange failed")

    access_token = token_resp.json().get("access_token")
    if not access_token:
        raise HTTPException(400, "No access token in response")

    async with httpx.AsyncClient() as client:
        info_resp = await client.get(
            _GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )

    if info_resp.status_code != 200:
        raise HTTPException(400, "Failed to fetch user info")

    profile = info_resp.json()
    email = profile.get("email")
    name = profile.get("name", "")
    picture = profile.get("picture", "")

    if not email:
        raise HTTPException(400, "No email in Google profile")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        # First user ever → superadmin
        cur = await db.execute("SELECT COUNT(*) FROM users")
        count = (await cur.fetchone())[0]
        is_first = count == 0

        cur = await db.execute("SELECT id, role FROM users WHERE email = ?", (email,))
        existing = await cur.fetchone()

        if existing:
            user_id = existing["id"]
            role = existing["role"]
            await db.execute(
                "UPDATE users SET last_login = CURRENT_TIMESTAMP, name = ?, picture = ? WHERE id = ?",
                (name, picture, user_id),
            )
        elif is_first:
            cur = await db.execute(
                "INSERT INTO users (email, name, picture, role) VALUES (?, ?, ?, 'superadmin')",
                (email, name, picture),
            )
            user_id = cur.lastrowid
            role = "superadmin"
        else:
            # Check active invite
            cur = await db.execute(
                "SELECT id FROM invites WHERE email = ? AND used = 0 AND expires_at > CURRENT_TIMESTAMP",
                (email,),
            )
            invite = await cur.fetchone()
            if not invite:
                raise HTTPException(403, "No active invite for this email")

            cur = await db.execute(
                "INSERT INTO users (email, name, picture, role) VALUES (?, ?, ?, 'user')",
                (email, name, picture),
            )
            user_id = cur.lastrowid
            role = "user"
            await db.execute("UPDATE invites SET used = 1 WHERE id = ?", (invite["id"],))

        jwt_token = create_token(user_id, email, role)
        expires_at = datetime.now(timezone.utc) + timedelta(days=7)
        await db.execute(
            "INSERT INTO sessions (user_id, jwt_token, expires_at) VALUES (?, ?, ?)",
            (user_id, jwt_token, expires_at.isoformat()),
        )
        await db.commit()

    return RedirectResponse(f"{dashboard_url}?token={jwt_token}")
