"""登录 / 退出 / 修改密码 / 当前会话（账号+密码）。"""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .. import auth as authlib
from .. import credentials

router = APIRouter()


class LoginBody(BaseModel):
    username: str
    password: str


class ChangePasswordBody(BaseModel):
    old_password: str
    new_password: str


def _set_session_cookie(resp: Response) -> None:
    s = authlib.settings()
    token = authlib.issue_token()
    resp.set_cookie(
        key=s.cookie_name,
        value=token,
        max_age=s.cookie_days * 86400,
        httponly=True,
        samesite="lax",
        secure=s.cookie_secure,
        path="/",
    )


@router.post("/login")
def login(body: LoginBody, request: Request):
    key = authlib.client_key(request.client.host if request.client else None)
    if not authlib.allow_attempt(key):
        return Response(
            content='{"detail":"尝试次数过多，请 5 分钟后再试"}',
            status_code=429,
            media_type="application/json",
        )
    if not authlib.verify_credentials(body.username, body.password):
        authlib.record_fail(key)
        return Response(
            content='{"detail":"账号或密码错误"}',
            status_code=401,
            media_type="application/json",
        )
    authlib.clear_attempts(key)
    resp = Response(status_code=204)
    _set_session_cookie(resp)
    return resp


@router.post("/logout")
def logout(request: Request):
    s = authlib.settings()
    authlib.revoke_token(request.cookies.get(s.cookie_name))
    resp = Response(status_code=204)
    resp.delete_cookie(key=s.cookie_name, path="/")
    return resp


@router.get("/me")
def me():
    return {
        "authenticated": True,
        "username": credentials.current_username(),
        "desktop_mode": authlib.settings().desktop_auto_login,
    }


@router.post("/password")
def change_password(body: ChangePasswordBody):
    ok, message = credentials.change_password(body.old_password, body.new_password)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    resp = Response(status_code=204)
    _set_session_cookie(resp)
    return resp
