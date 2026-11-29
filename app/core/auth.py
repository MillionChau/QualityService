import base64
import hashlib
import hmac
import json
import os
import time
from typing import Set
from fastapi import Depends, HTTPException, Request, status

JWT_SECRET = os.getenv("JwtSettings__Secret") or os.getenv("JWT_SECRET") or ""
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY") or os.getenv("ApiKey__Key") or ""


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def decode_and_verify_jwt(token: str) -> dict:
    if not JWT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET chưa được cấu hình trên máy chủ.",
        )

    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token không hợp lệ.")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    expected_sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()

    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chữ ký token không hợp lệ.")

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Xác thực chữ ký JWT thất bại.")

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Không thể giải mã payload JWT.")

    exp = payload.get("exp")
    if exp is not None and time.time() > float(exp):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Phiên đăng nhập đã hết hạn.")

    return payload


def _extract_roles(payload: dict) -> Set[str]:
    raw = (
        payload.get("roles")
        or payload.get("role")
        or payload.get("http://schemas.microsoft.com/ws/2008/06/identity/claims/role")
        or []
    )
    if isinstance(raw, str):
        return {raw.lower()}
    if isinstance(raw, list):
        return {str(r).lower() for r in raw}
    return set()


async def get_current_user(request: Request) -> dict:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Thiếu Bearer Token xác thực.")

    payload = decode_and_verify_jwt(auth_header[7:].strip())
    if not (payload.get("user_id") or payload.get("sub")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token không chứa định danh người dùng.")
    return payload


def require_admin():
    async def _dependency(request: Request) -> dict:
        payload = await get_current_user(request)
        if "admin" not in _extract_roles(payload):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Chỉ Admin mới có quyền thực hiện.")
        return payload

    return Depends(_dependency)


def require_internal_or_authenticated():
    async def _dependency(request: Request) -> dict:
        api_key = request.headers.get("X-Api-Key", "")
        if INTERNAL_API_KEY and api_key and hmac.compare_digest(INTERNAL_API_KEY.encode("utf-8"), api_key.encode("utf-8")):
            return {"internal": True}
        return await get_current_user(request)

    return Depends(_dependency)
