"""Sending email (sign-in codes) through Resend's HTTP API.

Backends, chosen in config.MAIL_BACKEND:
- resend: real email (needs RESEND_API_KEY and a MAIL_FROM on a domain verified in Resend)
- log:    dev/uat without a key. Appends to <data>/dev-mail.log and prints, so testers can sign in.
- memory: tests. Messages collect in `outbox`.
- none:   production without a key. Sending fails with MailNotConfigured.
"""
from datetime import datetime

import requests
from flask import current_app

RESEND_URL = "https://api.resend.com/emails"
outbox: list[dict] = []


class MailNotConfigured(RuntimeError):
    pass


class MailFailed(RuntimeError):
    pass


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    backend = current_app.config["MAIL_BACKEND"]
    message = {"to": to, "subject": subject, "text": text}
    if backend == "memory":
        outbox.append(message)
    elif backend == "log":
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{stamp}] To: {to}\nSubject: {subject}\n\n{text}\n{'-' * 60}\n"
        folder = current_app.config["DATA_DIR"]
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "dev-mail.log").open("a", encoding="utf-8") as f:
            f.write(entry)
        print(f"\n--- moodbee dev mail ---\n{entry}", flush=True)
    elif backend == "resend":
        payload = {"from": current_app.config["MAIL_FROM"], "to": [to], "subject": subject, "text": text}
        if html:
            payload["html"] = html
        try:
            r = requests.post(
                RESEND_URL, json=payload, timeout=10,
                headers={"Authorization": f"Bearer {current_app.config['RESEND_API_KEY']}"},
            )
        except requests.RequestException as exc:
            raise MailFailed(str(exc)) from exc
        if r.status_code >= 300:
            # Only the status: Resend's reply can repeat the recipient's address, which logs must not keep.
            current_app.logger.error("Resend error %s", r.status_code)
            raise MailFailed(f"Resend returned {r.status_code}")
    else:
        raise MailNotConfigured("Email sending isn't set up (RESEND_API_KEY is missing).")


def send_login_code(to: str, code: str) -> None:
    text = (
        f"Your moodbee sign-in code is {code}\n\n"
        "It works once and expires in 10 minutes.\n"
        "If you didn't ask for it, you can ignore this email."
    )
    html = (
        '<div style="font-family:system-ui,sans-serif;color:#1f1d1a">'
        "<p>Your moodbee sign-in code is</p>"
        f'<p style="font-size:28px;font-weight:700;letter-spacing:6px">{code}</p>'
        "<p>It works once and expires in 10 minutes.<br>"
        "If you didn't ask for it, you can ignore this email.</p></div>"
    )
    send(to, f"Your moodbee code: {code}", text, html)
