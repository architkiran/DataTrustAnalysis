"""Alert delivery. Slack webhook when configured; always printed to stdout."""
from __future__ import annotations

import requests

from . import config


def send_alert(incident: dict) -> None:
    assets = ", ".join(a["name"] for a in incident.get("affected_assets", [])) or "none identified"
    text = (f"[{incident['severity'].upper()}] {incident['title']}\n"
            f"Owner: {incident.get('owner')} | Likely cause: {incident.get('likely_cause')}\n"
            f"Downstream assets affected: {assets}")
    print("ALERT:", text.replace("\n", " | "))
    hook = config.slack_webhook()
    if hook:
        try:
            requests.post(hook, json={"text": text}, timeout=10)
        except requests.RequestException as e:  # alert failure must never break the runner
            print("alert delivery failed:", e)
