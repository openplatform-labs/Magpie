import hashlib
import hmac
import os
import re
import secrets
import time
from cryptography.fernet import Fernet
from fastapi import HTTPException


def valid_bootstrap_token(value: str) -> bool:
    """Reject the public example credential as well as missing/short values."""
    return 32 <= len(value) <= 512 and value != 'replace-with-a-random-token-at-least-32-characters'


def cipher() -> Fernet:
    try:
        return Fernet(os.environ["MAGPIE_ENCRYPTION_KEY"].encode())
    except (KeyError, ValueError):
        raise HTTPException(503, "Secret encryption is not configured") from None


def encrypt_secret(value: str) -> str:
    return cipher().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    return cipher().decrypt(value.encode()).decode()


def new_client_key() -> str:
    return "mgp_" + secrets.token_urlsafe(32)


def hash_key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


LOGIN_DEVICE_COOKIE = 'magpie_login_device'
LOGIN_DEVICE_SECONDS = 90 * 24 * 3600


def _login_device_signature(username: str, stored_password: str, body: str) -> str | None:
    secret = os.environ.get('MAGPIE_ENCRYPTION_KEY', '')
    if not secret:
        return None
    key = hmac.digest(secret.encode(), b'magpie-login-device-v1', 'sha256')
    return hmac.new(key, f'{username}\0{stored_password}\0{body}'.encode(), hashlib.sha256).hexdigest()


def new_login_device(username: str, stored_password: str) -> str | None:
    """Mark a browser that has completed a password login for this account.

    The value is not a credential: it only selects a separate login counter, so
    failures sent by others cannot lock out a browser that has signed in before.
    It is bound to the stored password hash, so changing the password ends it.
    """
    body = f'{secrets.token_hex(16)}.{int(time.time()) + LOGIN_DEVICE_SECONDS}'
    signature = _login_device_signature(username, stored_password, body)
    return f'{body}.{signature}' if signature else None


def login_device(username: str, stored_password: str, value: str | None) -> str | None:
    """Return the device identifier if the value was issued for this account and password."""
    match = re.fullmatch(r'(([0-9a-f]{32})\.([0-9]{1,12}))\.([0-9a-f]{64})', value or '', re.ASCII)
    if not match or int(match[3]) < time.time():
        return None
    signature = _login_device_signature(username, stored_password, match[1])
    return match[2] if signature and hmac.compare_digest(signature, match[4]) else None


def password_hash(password: str) -> str:
    """Scrypt is memory-hard; the random salt and parameters are stored with the hash."""
    import base64
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
    return 'scrypt$16384$8$1$' + base64.urlsafe_b64encode(salt).decode() + '$' + base64.urlsafe_b64encode(derived).decode()


def password_verify(password: str, stored: str) -> bool:
    import base64
    try:
        algorithm, n, r, p, salt, expected = stored.split('$')
        if (algorithm, n, r, p) != ('scrypt', '16384', '8', '1'):
            return False
        derived = hashlib.scrypt(password.encode(), salt=base64.urlsafe_b64decode(salt), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(derived, base64.urlsafe_b64decode(expected))
    except (ValueError, TypeError):
        return False
