import os
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from database import get_connection

router = APIRouter(prefix="/api/auth", tags=["GitHub Authentication"])

COOKIE_NAME = "devguardian_session"
SESSION_DAYS = 7


def _config():
    client_id = os.getenv("GITHUB_CLIENT_ID")
    client_secret = os.getenv("GITHUB_CLIENT_SECRET")
    callback = os.getenv("GITHUB_CALLBACK_URL")
    frontend = os.getenv("FRONTEND_URL", "http://localhost:5173")
    key = os.getenv("DEVGUARDIAN_TOKEN_ENCRYPTION_KEY")

    if not all([client_id, client_secret, callback, key]):
        raise HTTPException(500, "GitHub OAuth configuration is incomplete.")

    try:
        Fernet(key.encode())
    except Exception:
        raise HTTPException(500, "Token encryption configuration is invalid.")

    return client_id, client_secret, callback, frontend, Fernet(key.encode())


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc)


def _save_account(user, access_token, scope, cipher):
    encrypted = cipher.encrypt(access_token.encode()).decode()
    connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO github_accounts (
                github_user_id, login, display_name, avatar_url,
                encrypted_access_token, token_scope
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(github_user_id) DO UPDATE SET
                login=excluded.login,
                display_name=excluded.display_name,
                avatar_url=excluded.avatar_url,
                encrypted_access_token=excluded.encrypted_access_token,
                token_scope=excluded.token_scope,
                updated_at=CURRENT_TIMESTAMP
            """,
            (
                str(user["id"]),
                user["login"],
                user.get("name"),
                user.get("avatar_url"),
                encrypted,
                scope,
            ),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id FROM github_accounts WHERE github_user_id=?",
            (str(user["id"]),),
        ).fetchone()
        return row["id"]
    finally:
        connection.close()


def _create_session(account_id):
    raw_token = secrets.token_urlsafe(48)
    expires = (_now() + timedelta(days=SESSION_DAYS)).isoformat()

    connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO auth_sessions (
                session_token_hash, github_account_id, expires_at
            ) VALUES (?, ?, ?)
            """,
            (_hash(raw_token), account_id, expires),
        )
        connection.commit()
    finally:
        connection.close()

    return raw_token


def _get_session(request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, "Please connect your GitHub account.")

    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT s.github_account_id, a.login, a.display_name,
                   a.avatar_url, a.encrypted_access_token
            FROM auth_sessions s
            JOIN github_accounts a ON a.id=s.github_account_id
            WHERE s.session_token_hash=? AND s.expires_at > ?
            """,
            (_hash(token), _now().isoformat()),
        ).fetchone()

        if not row:
            raise HTTPException(401, "Your session expired. Connect GitHub again.")

        return dict(row)
    finally:
        connection.close()


def _get_access_token(account):
    _, _, _, _, cipher = _config()
    try:
        return cipher.decrypt(
            account["encrypted_access_token"].encode()
        ).decode()
    except Exception:
        raise HTTPException(500, "Could not decrypt the GitHub access token.")


@router.get("/github/start")
def github_start():
    client_id, _, callback, _, _ = _config()
    state = secrets.token_urlsafe(32)

    connection = get_connection()
    try:
        connection.execute(
            "DELETE FROM oauth_states WHERE expires_at <= ?",
            (_now().isoformat(),),
        )
        connection.execute(
            "INSERT INTO oauth_states (state_hash, expires_at) VALUES (?, ?)",
            (_hash(state), (_now() + timedelta(minutes=10)).isoformat()),
        )
        connection.commit()
    finally:
        connection.close()

    params = urlencode({
        "client_id": client_id,
        "redirect_uri": callback,
        "scope": "read:user user:email repo",
        "state": state,
    })

    return RedirectResponse(
        f"https://github.com/login/oauth/authorize?{params}",
        status_code=302,
    )


@router.get("/github/callback")
def github_callback(code: str = "", state: str = "", error: str = ""):
    _, _, _, frontend, cipher = _config()

    if error or not code or not state:
        return RedirectResponse(f"{frontend}/?github=cancelled")

    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT state_hash FROM oauth_states
            WHERE state_hash=? AND expires_at > ?
            """,
            (_hash(state), _now().isoformat()),
        ).fetchone()

        if not row:
            return RedirectResponse(f"{frontend}/?github=invalid_state")

        connection.execute(
            "DELETE FROM oauth_states WHERE state_hash=?",
            (_hash(state),),
        )
        connection.commit()
    finally:
        connection.close()

    client_id, client_secret, callback, _, _ = _config()

    try:
        token_response = requests.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": callback,
                "state": state,
            },
            timeout=20,
        )
        token_response.raise_for_status()
        token_data = token_response.json()

        access_token = token_data.get("access_token")
        if not access_token:
            return RedirectResponse(f"{frontend}/?github=token_error")

        user_response = requests.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=20,
        )
        user_response.raise_for_status()
        user = user_response.json()

        account_id = _save_account(
            user, access_token, token_data.get("scope", ""), cipher
        )
        session = _create_session(account_id)

    except requests.RequestException:
        return RedirectResponse(f"{frontend}/?github=connection_error")

    response = RedirectResponse(f"{frontend}/?github=connected")
    response.set_cookie(
        COOKIE_NAME,
        session,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "true" if os.getenv("GITHUB_CALLBACK_URL", "").startswith("https://") else "false").lower() == "true",
        samesite=os.getenv("COOKIE_SAMESITE", "none" if os.getenv("GITHUB_CALLBACK_URL", "").startswith("https://") else "lax").lower(),
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )
    return response


@router.get("/me")
def github_me(request: Request):
    account = _get_session(request)
    return {
        "connected": True,
        "login": account["login"],
        "name": account["display_name"],
        "avatar_url": account["avatar_url"],
    }


@router.get("/github/repositories")
def github_repositories(request: Request):
    account = _get_session(request)
    token = _get_access_token(account)

    repositories = []
    page = 1

    while page <= 10:
        try:
            response = requests.get(
                "https://api.github.com/user/repos",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                params={
                    "visibility": "all",
                    "affiliation": "owner,collaborator,organization_member",
                    "sort": "updated",
                    "per_page": 100,
                    "page": page,
                },
                timeout=20,
            )
            response.raise_for_status()
            batch = response.json()
            repositories.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        except requests.RequestException:
            raise HTTPException(502, "Could not retrieve GitHub repositories.")

    return {
        "total": len(repositories),
        "repositories": [
            {
                "id": repo["id"],
                "full_name": repo["full_name"],
                "private": repo["private"],
                "default_branch": repo["default_branch"],
                "html_url": repo["html_url"],
                "description": repo.get("description"),
            }
            for repo in repositories
        ],
    }


@router.post("/logout")
def github_logout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        connection = get_connection()
        try:
            connection.execute(
                "DELETE FROM auth_sessions WHERE session_token_hash=?",
                (_hash(token),),
            )
            connection.commit()
        finally:
            connection.close()

    response = RedirectResponse(
        os.getenv("FRONTEND_URL", "http://localhost:5173"),
        status_code=303,
    )
    response.delete_cookie(COOKIE_NAME, path="/")
    return response
