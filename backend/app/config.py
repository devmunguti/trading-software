from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# (label, IANA timezone, hour, minute) - local times, so daylight saving is handled.
# Derived from the course's IST times (London KZ 11:30 / open 12:30, NY KZ 16:30 / open 17:30
# in summer) = 07:00 / 08:00 London local and 07:00 / 08:00 New York local. Verify and edit.
KILLZONES = [
    ("London kill zone", "Europe/London", 7, 0),
    ("London open", "Europe/London", 8, 0),
    ("New York kill zone", "America/New_York", 7, 0),
    ("New York open", "America/New_York", 8, 0),
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- security / storage
    ingest_api_key: str = ""
    database_url: str = "sqlite:///./snr.db"
    web_auth_mode: Literal["single_user", "multi_user"] = "single_user"
    web_single_user_email: str = ""
    web_single_user_password_hash: SecretStr = SecretStr("")
    web_bootstrap_admin_email: str = ""
    web_bootstrap_admin_password: SecretStr = SecretStr("")
    web_session_ttl_hours: int = 168
    web_cookie_secure: bool = False
    web_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    web_push_vapid_public_key: str = ""
    web_push_vapid_private_key: SecretStr = SecretStr("")
    web_push_vapid_subject: str = "mailto:admin@example.com"

    # --- email (SMTP)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_ssl: bool = False            # True for port 465 (implicit TLS), False = STARTTLS
    email_from: str = ""
    email_to: str = ""                # comma separated

    # --- httpSMS (https://httpsms.com)
    httpsms_api_key: str = ""
    httpsms_from: str = ""            # your Android phone number registered in httpSMS (E.164)
    httpsms_to: str = ""              # comma separated recipients (E.164)
    httpsms_base_url: str = "https://api.httpsms.com"

    # --- routing: which alert kinds go where ("all" or comma list)
    email_kinds: str = "all"
    sms_kinds: str = "setup,storyline,warning,touched,expired,sl_update,closed"

    # --- strategy parameters (course defaults; tune against your own examples)
    pip_overrides: str = '{"XAUUSD": 0.1, "GOLD": 0.1}'
    sl_pips: float = 20.0
    sl_pips_volatile: float = 25.0
    volatile_atr_pips: float = 0.0    # 0 = disabled; else H1 ATR(14) in pips that switches to the wider SL
    tp_pips: float = 100.0
    min_rr_closer_target: float = 3.0  # use a nearer obstacle as TP only if it still pays >= this R
    refine_max_pips: float = 30.0
    d1_overlap_pips: float = 15.0
    liquidity_pips: float = 60.0
    asia_hours: int = 8               # first two H4 candles of the server day
    swing_n: int = 2                  # swing size (bars each side) for storyline structure breaks
    h1_swing_n: int = 1
    storyline_sig_window: int = 2
    storyline_include_oc: bool = False
    break_window_next: bool = True
    h4_lookback: int = 150
    h1_lookback: int = 400
    weekly_alignment: str = "tag"     # off | tag | strict
    block_asia_signals: bool = True

    # --- alerts
    daily_brief: bool = True
    killzone_reminders: bool = False
    notify_expired: bool = True
    max_trades_per_day: int = 3
    max_consecutive_losses: int = 3

    def pips(self) -> dict:
        try:
            return json.loads(self.pip_overrides)
        except Exception:
            return {}


@lru_cache
def get_settings() -> Settings:
    return Settings()


def resolve_pip(symbol: str, point: float, digits: int, overrides: dict) -> float:
    s = symbol.upper()
    for k, v in overrides.items():
        if s.startswith(k.upper()):
            return float(v)
    if digits in (3, 5):
        return point * 10
    return point
