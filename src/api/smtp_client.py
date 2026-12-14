"""Shared SMTP configuration helpers.

Only the standard library is used here so that lightweight workflows
(``Test Email``) can import this module without installing the full
ASR/OCR dependency set.
"""

from __future__ import annotations

import smtplib

from src.runtime import config


def parse_receivers(value: str) -> list[str]:
    """Split RECEIVER_EMAIL on commas/semicolons and drop empty entries."""
    return [
        addr.strip()
        for addr in (value or "").replace(";", ",").split(",")
        if addr.strip()
    ]


def email_config_missing() -> list[str]:
    """Return the names of required email env vars that are unset."""
    missing: list[str] = []
    if not (config.SMTP_EMAIL or "").strip():
        missing.append("SMTP_EMAIL")
    if not (config.SMTP_PASSWORD or "").strip():
        missing.append("SMTP_PASSWORD")
    if not parse_receivers(config.RECEIVER_EMAIL):
        missing.append("RECEIVER_EMAIL")
    return missing


def mask_email(address: str) -> str:
    """Mask an address for public Actions logs, e.g. ``ab***@qq.com``."""
    address = (address or "").strip()
    if "@" not in address:
        return address[:2] + "***" if address else "(未设置)"
    local, domain = address.split("@", 1)
    return f"{local[:2]}***@{domain}"


def describe_email_config() -> str:
    """Human-readable, secret-free summary of the SMTP configuration."""
    receivers = parse_receivers(config.RECEIVER_EMAIL)
    sender = mask_email(config.SMTP_EMAIL)
    recv = ", ".join(mask_email(r) for r in receivers) if receivers else "(未设置)"
    return (
        f"host={config.SMTP_HOST} port={config.SMTP_PORT} "
        f"security={config.SMTP_SECURITY} sender={sender} receiver={recv}"
    )


def open_smtp() -> smtplib.SMTP:
    """Open an SMTP connection according to config (no login yet)."""
    security = (config.SMTP_SECURITY or "ssl").lower()
    if security == "ssl":
        return smtplib.SMTP_SSL(
            config.SMTP_HOST, config.SMTP_PORT, timeout=config.SMTP_TIMEOUT
        )

    if security not in ("starttls", "plain", "none"):
        raise ValueError(
            f"不支持的 SMTP_SECURITY={security!r}，请使用 ssl / starttls / plain"
        )

    server = smtplib.SMTP(
        config.SMTP_HOST, config.SMTP_PORT, timeout=config.SMTP_TIMEOUT
    )
    try:
        server.ehlo()
        if security == "starttls":
            server.starttls()
            server.ehlo()
    except Exception:
        try:
            server.close()
        except Exception:
            pass
        raise
    return server


def smtp_failure_hint(exc: BaseException) -> str:
    """Map common SMTP errors to actionable Chinese hints (no secrets)."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return (
            "SMTP 认证失败：QQ 邮箱必须使用「SMTP 授权码」而不是登录密码；"
            "请确认已在 QQ 邮箱设置中开启 SMTP 服务，"
            "并且仓库 Secret SMTP_PASSWORD 填的是授权码。"
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "收件地址被服务器拒绝，请检查 RECEIVER_EMAIL 是否填写正确。"
    if isinstance(exc, (smtplib.SMTPServerDisconnected, TimeoutError, OSError)):
        return (
            "无法连接/连接中断：请检查 SMTP_HOST、SMTP_PORT、SMTP_SECURITY "
            "是否正确，或稍后重试。"
        )
    if isinstance(exc, smtplib.SMTPException):
        return f"SMTP 协议错误：{type(exc).__name__}: {exc}"
    return f"{type(exc).__name__}: {exc}"
