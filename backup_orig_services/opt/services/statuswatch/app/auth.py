import base64
import hashlib
import hmac
import json
import os
import time

SECRET = os.environ.get("STATUSWATCH_SECRET", "dev-only-change-me")

class InvalidToken(Exception):
    pass

def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _b64u_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)

def issue_session_token(user_id: int, username: str) -> str:
    header = {"alg": "HS256", "typ": "SWT"}
    payload = {"uid": user_id, "username": username, "iat": int(time.time())}
    header_b64 = _b64u_encode(json.dumps(header).encode())
    payload_b64 = _b64u_encode(json.dumps(payload).encode())
    signing_input = f"{header_b64}.{payload_b64}".encode()
    sig = hmac.new(SECRET.encode(), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64u_encode(sig)}"

def read_session_token(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidToken("malformed token")
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64u_decode(header_b64))
        payload = json.loads(_b64u_decode(payload_b64))
    except Exception as e:
        raise InvalidToken("malformed token") from e
    if header.get("alg") != "HS256":
        raise InvalidToken("unsupported alg")
    signing_input = f"{header_b64}.{payload_b64}".encode()
    expected = hmac.new(SECRET.encode(), signing_input, hashlib.sha256).digest()
    try:
        got = _b64u_decode(sig_b64)
    except Exception as e:
        raise InvalidToken("bad signature encoding") from e
    if not hmac.compare_digest(got, expected):
        raise InvalidToken("bad signature")
    return payload
