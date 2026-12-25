import base64
import hashlib
import hmac
import re
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_db_path, get_encryption_key
from app.logging_config import get_logger

logger = get_logger("auth")

SESSION_COOKIE_NAME = "abiye_session"

# Standard memory-hard scrypt parameters (stdlib, zero extra C deps)
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_cached_fernet: Fernet | None = None
_cached_key_source: str | None = None


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(normalize_email(email)))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, n_str, r_str, p_str, salt_hex, hash_hex = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
        )
        return hmac.compare_digest(derived.hex(), hash_hex)
    except Exception:
        return False


def generate_session_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def mask_api_key(api_key: str) -> str:
    cleaned = api_key.strip()
    if len(cleaned) <= 8:
        return "••••"
    return f"{cleaned[:4]}…{cleaned[-4:]}"


def _resolve_fernet() -> Fernet:
    global _cached_fernet, _cached_key_source
    env_key = get_encryption_key()
    source_id = env_key if env_key else f"file:{get_db_path().parent}"
    if _cached_fernet is not None and _cached_key_source == source_id:
        return _cached_fernet

    if env_key:
        try:
            fernet = Fernet(env_key.encode("utf-8"))
        except Exception:
            # Allow any strong passphrase in ENCRYPTION_KEY by deriving a 32-byte Fernet key
            digest = hashlib.sha256(env_key.encode("utf-8")).digest()
            fernet = Fernet(base64.urlsafe_b64encode(digest))
    else:
        key_file = Path(get_db_path()).parent / ".byok_key"
        key_file.parent.mkdir(parents=True, exist_ok=True)
        if key_file.is_file():
            raw = key_file.read_bytes().strip()
        else:
            raw = Fernet.generate_key()
            key_file.write_bytes(raw)
            try:
                key_file.chmod(0o600)
            except OSError:
                pass
            logger.warning(
                "ENCRYPTION_KEY is not set; generated local dev key file %s. Set ENCRYPTION_KEY in production.",
                key_file.name,
            )
        fernet = Fernet(raw)

    _cached_fernet = fernet
    _cached_key_source = source_id
    return fernet


def encrypt_secret(plaintext: str) -> str:
    return _resolve_fernet().encrypt(plaintext.strip().encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str | None:
    try:
        return _resolve_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        logger.warning("Failed to decrypt stored BYOK key (ENCRYPTION_KEY may have changed)")
        return None
