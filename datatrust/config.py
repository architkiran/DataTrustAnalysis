"""Runtime configuration, read from environment variables."""
import os


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    user = os.environ.get("POSTGRES_USER", "trust")
    pw = os.environ.get("POSTGRES_PASSWORD", "change_me")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    db = os.environ.get("POSTGRES_DB", "datatrust")
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


def sec_user_agent() -> str:
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua or "example.com" in ua or "Your Name" in ua:
        raise RuntimeError(
            "SEC_USER_AGENT must be set to 'ProjectName contact@email' (a real contact). "
            "The SEC blocks undeclared automated clients."
        )
    return ua


def sec_max_rps() -> float:
    return min(float(os.environ.get("SEC_MAX_RPS", "5")), 8.0)  # hard cap below SEC limit of 10


def slack_webhook() -> str:
    return os.environ.get("SLACK_WEBHOOK_URL", "").strip()
