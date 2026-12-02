import hashlib
import hmac
import json
from urllib.parse import parse_qsl


class AuthVerificationError(ValueError):
    """Raised when Telegram initData or webhook signature verification fails."""


def verify_telegram_init_data(init_data: str, bot_token: str) -> dict:
    """
    Verify Telegram Mini App initData using HMAC-SHA256 per Telegram WebApp spec.
    Returns parsed fields including decoded 'user' dict when present.
    """
    if not init_data or not bot_token:
        raise AuthVerificationError("Missing initData or bot token.")

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise AuthVerificationError("Missing hash in initData.")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    computed_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        raise AuthVerificationError("Invalid Telegram initData signature.")

    if "user" in parsed:
        try:
            parsed["user"] = json.loads(parsed["user"])
        except json.JSONDecodeError as exc:
            raise AuthVerificationError("Malformed user JSON in initData.") from exc

    return parsed
