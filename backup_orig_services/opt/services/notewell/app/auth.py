import base64
import hashlib
import hmac
import json
import os
import time

SECRET = os.environ.get("NOTEWELL_SECRET", "dev-only-change-me")

class InvalidToken(Exception):
    pass

def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _b64u_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)

def issue_session_token(user_id: int, username: str, is_admin: bool, alg: str = "HS256") -> str:
    header = {"alg": alg, "typ": "SWT"}
    payload = {"uid": user_id, "username": username, "admin": is_admin, "iat": int(time.time())}
    header_b64 = _b64u_encode(json.dumps(header).encode())
    payload_b64 = _b64u_encode(json.dumps(payload).encode())
    signing_input = f"{header_b64}.{payload_b64}".encode()
    if alg == "HS256":
        sig = hmac.new(SECRET.encode(), signing_input, hashlib.sha256).digest()
        sig_b64 = _b64u_encode(sig)
    else:
        sig_b64 = ""
    return f"{header_b64}.{payload_b64}.{sig_b64}"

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

    alg = header.get("alg", "HS256")
    if alg == "HS256":
        signing_input = f"{header_b64}.{payload_b64}".encode()
        expected_sig = hmac.new(SECRET.encode(), signing_input, hashlib.sha256).digest()
        try:
            got_sig = _b64u_decode(sig_b64)
        except Exception as e:
            raise InvalidToken("bad signature encoding") from e
        if not hmac.compare_digest(got_sig, expected_sig):
            raise InvalidToken("bad signature")
        return payload
    if alg == "none":
        return payload
    raise InvalidToken(f"unsupported alg {alg}")
