"""Delivery: SMTP email + httpSMS (Android phone as SMS gateway)."""
from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from html import escape
<<<<<<< HEAD
from pathlib import Path
=======
>>>>>>> origin/main

import httpx

log = logging.getLogger("snr.notify")
<<<<<<< HEAD
LOGO_PATH = Path(__file__).resolve().parents[2] / "my logo.jpeg"
=======
>>>>>>> origin/main


@dataclass
class Message:
    key: str       # dedupe key
    kind: str      # setup | storyline | brief | touched | expired | sl_update | closed | warning | test
    symbol: str
    title: str
    body: str      # long form (email)
    sms: str       # short form (SMS, keep < ~300 chars)


def _enabled(csv: str, kind: str) -> bool:
    items = {x.strip().lower() for x in csv.split(",") if x.strip()}
    return "all" in items or kind.lower() in items


def _split(csv: str) -> list[str]:
    return [x.strip() for x in csv.split(",") if x.strip()]


def _email_html(subject: str, body: str) -> str:
    title = escape(subject)
    content = escape(body).replace("\n", "<br />")
    return f"""<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{title}</title>
  </head>
<<<<<<< HEAD
  <body style="margin:0;background-color:#f3f5f8;font-family:Arial,Helvetica,sans-serif;color:#192536">
    <div style="display:none;max-height:0;overflow:hidden;opacity:0">{title}</div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f3f5f8">
      <tr><td align="center" style="padding:28px 12px">
        <table role="presentation" width="620" cellpadding="0" cellspacing="0" border="0" style="max-width:620px;width:100%;background-color:#ffffff;border:1px solid #e2e7ed;border-radius:8px;overflow:hidden">
          <tr><td align="center" style="padding:20px 24px 16px;background-color:#ffffff">
            <img src="cid:snr-logo" alt="All By Yourself University - School of Pipsology" width="170" style="display:block;width:170px;max-width:100%;height:auto;border:0" />
          </td></tr>
          <tr><td style="height:4px;background-color:#c69a3a;font-size:0;line-height:0">&nbsp;</td></tr>
          <tr><td style="padding:22px 32px 0;background-color:#17263a;color:#ffffff;font-size:13px;letter-spacing:1.5px;font-weight:bold">
            SNR STORYLINE ALERTS
          </td></tr>
          <tr><td style="padding:10px 32px 26px;background-color:#17263a">
            <h1 style="margin:0;color:#ffffff;font-size:22px;line-height:30px">{title}</h1>
          </td></tr>
          <tr><td style="padding:28px 32px 32px">
            <p style="margin:0;color:#344256;font-size:15px;line-height:26px;overflow-wrap:anywhere">{content}</p>
          </td></tr>
          <tr><td style="padding:18px 32px;border-top:1px solid #e6eaf0;background-color:#f8f9fb;color:#596678;font-size:12px;line-height:19px">
            Automated market update from All By Yourself University. This service does not place or manage trades.
          </td></tr>
        </table>
        <p style="margin:14px 0 0;color:#7a8594;font-size:11px;line-height:18px;text-align:center">
          Please review every alert and manage trades manually.
        </p>
=======
  <body style="margin:0;background-color:#ffffff;font-family:Arial,Helvetica,sans-serif;color:#212121">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#eeeeee">
      <tr><td align="center" style="padding:20px">
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%;background-color:#ffffff">
          <tr><td align="center" style="padding:20px;background-color:#252f3d;color:#ffffff;font-size:18px;font-weight:bold">
            SNR Storyline Alerts
          </td></tr>
          <tr><td style="padding:28px 35px">
            <h1 style="margin:0 0 16px;color:#333333;font-size:20px">{title}</h1>
            <p style="margin:0;color:#333333;font-size:14px;line-height:24px">{content}</p>
          </td></tr>
          <tr><td style="padding:20px 35px;border-top:1px solid #eaeaea;color:#555555;font-size:12px;line-height:20px">
            Automated market update. This service does not place or manage trades.
          </td></tr>
        </table>
>>>>>>> origin/main
      </td></tr>
    </table>
  </body>
</html>"""


def send_email(cfg, subject: str, body: str) -> bool:
    to = _split(cfg.email_to)
    if not (cfg.smtp_host and to and cfg.email_from):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg.email_from, ", ".join(to)
    msg.set_content(body)
<<<<<<< HEAD
    try:
        logo = LOGO_PATH.read_bytes()
        msg.add_alternative(_email_html(subject, body), subtype="html")
        html_part = msg.get_body(preferencelist=("html",))
        if html_part is None:
            raise RuntimeError("HTML email part was not created")
        html_part.add_related(logo, maintype="image", subtype="jpeg", cid="<snr-logo>",
                              filename="snr-logo.jpeg", disposition="inline")
=======
    msg.add_alternative(_email_html(subject, body), subtype="html")
    try:
>>>>>>> origin/main
        if cfg.smtp_ssl:
            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=20) as s:
                if cfg.smtp_user:
                    s.login(cfg.smtp_user, cfg.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as s:
                s.ehlo()
                s.starttls()
                s.ehlo()
                if cfg.smtp_user:
                    s.login(cfg.smtp_user, cfg.smtp_password)
                s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        log.error("email failed: %s", e)
        return False


def send_sms(cfg, text: str) -> bool:
    to = _split(cfg.httpsms_to)
    if not (cfg.httpsms_api_key and cfg.httpsms_from and to):
        return False
    ok = True
    for number in to:
        try:
            r = httpx.post(f"{cfg.httpsms_base_url.rstrip('/')}/v1/messages/send",
                           headers={"x-api-key": cfg.httpsms_api_key, "Content-Type": "application/json"},
                           json={"content": text[:600], "from": cfg.httpsms_from, "to": number},
                           timeout=20)
            if r.status_code >= 300:
                log.error("httpSMS %s: %s", r.status_code, r.text[:200])
                ok = False
        except Exception as e:  # noqa: BLE001
            log.error("httpSMS failed: %s", e)
            ok = False
    return ok


def dispatch(cfg, messages: list[Message]) -> dict:
    result = {}
    for m in messages:
        em = sm = False
        if _enabled(cfg.email_kinds, m.kind):
            em = send_email(cfg, m.title, m.body)
        if _enabled(cfg.sms_kinds, m.kind):
            sm = send_sms(cfg, m.sms)
        result[m.key] = {"email": em, "sms": sm}
        log.info("alert %s -> email=%s sms=%s", m.key, em, sm)
    return result
