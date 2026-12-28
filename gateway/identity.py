"""Sign and verify short-lived agent credentials."""
import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass


MAX_TTL = 3600
IDENTIFIER = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


class InvalidIdentity(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    agent_id: str
    user_id: str


def encode_part(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def decode_part(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def issue_token(identity: Identity, secret: bytes, ttl: int = 3600) -> str:
    if len(secret) < 32 or type(ttl) is not int or not 0 < ttl <= MAX_TTL:
        raise ValueError("A 32-byte secret and token lifetime of 1–3600 seconds are required.")
    if not all(isinstance(value, str) and IDENTIFIER.fullmatch(value)
               for value in (identity.agent_id, identity.user_id)):
        raise ValueError("Invalid identity claims.")
    claims = {"agent_id": identity.agent_id, "user_id": identity.user_id,
              "exp": int(time.time()) + ttl, "aud": "toolgate"}
    payload = encode_part(json.dumps(claims, separators=(",", ":")).encode())
    signature = hmac.new(secret, payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{encode_part(signature)}"


def verify_token(token: str, secret: bytes) -> Identity:
    if len(secret) < 32 or len(token) > 4096:
        raise InvalidIdentity("Invalid credentials.")
    try:
        payload, signature = token.split(".")
        expected = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(encode_part(expected), signature):
            raise InvalidIdentity("Invalid credentials.")
        claims = json.loads(decode_part(payload))
        if (claims.get("aud") != "toolgate" or type(claims.get("exp")) is not int
                or not time.time() < claims["exp"] <= time.time() + MAX_TTL):
            raise InvalidIdentity("Expired or invalid credentials.")
        agent, user = claims.get("agent_id"), claims.get("user_id")
        if not all(isinstance(value, str) and IDENTIFIER.fullmatch(value) for value in (agent, user)):
            raise InvalidIdentity("Invalid identity claims.")
        return Identity(agent, user)
    except (ValueError, TypeError, KeyError, UnicodeError, AttributeError) as exc:
        raise InvalidIdentity("Invalid credentials.") from exc
