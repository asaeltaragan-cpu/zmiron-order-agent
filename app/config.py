"""כל ההגדרות מגיעות ממשתני סביבה, ונקראות פעם אחת. לסודות אין ברירת מחדל."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _env(name: str, default: str = ""):
    return field(default_factory=lambda: os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    app_env: str = _env("APP_ENV", "local")  # local | demo (ציבורי, בלי סיסמה) | production
    app_password: str = _env("APP_PASSWORD")
    app_secret: str = _env("APP_SECRET")
    whatsapp_app_secret: str = _env("WHATSAPP_APP_SECRET")
    extractor: str = _env("EXTRACTOR", "recorded")  # recorded | offline | claude
    model: str = _env("MODEL", "claude-opus-5-6")
    effort: str = _env("MODEL_EFFORT", "low")
    daily_cap_usd: str = _env("DAILY_CAP_USD", "60")
    timezone: str = _env("TIMEZONE", "Asia/Jerusalem")
    db_path: str = _env("DB_PATH", str(ROOT / "local.db"))
    transcriber: str = _env("TRANSCRIBER", "recorded")  # recorded | whisper
    whisper_model: str = _env("WHISPER_MODEL", "ivrit-ai/whisper-large-v3-turbo-ct2")
    media: str = _env("MEDIA_DIR", str(ROOT / "media"))
    outbox: str = _env("PRIORITY_OUTBOX", str(ROOT / "outbox"))

    @property
    def sample_data(self) -> bool:
        return self.app_env in ("local", "demo")

    def problems(self) -> list[str]:
        demo = self.app_env == "demo"
        missing = [n for n, v in (("APP_PASSWORD", self.app_password or demo), ("APP_SECRET", self.app_secret),
                                  ("WHATSAPP_APP_SECRET", self.whatsapp_app_secret)) if not v]
        out = [f"{n} missing" for n in missing]
        if self.extractor == "claude" and not os.environ.get("ANTHROPIC_API_KEY"):
            out.append("ANTHROPIC_API_KEY missing")
        if demo and self.extractor != "recorded":
            out.append("demo is open to everyone, so it runs only on recorded answers")
        return out
