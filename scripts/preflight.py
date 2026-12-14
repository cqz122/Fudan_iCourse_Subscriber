#!/usr/bin/env python3
"""Validate GitHub Actions secrets / environment before a long run.

Prints only variable *names* and safe diagnostics — never secret values.
Uses ``SECRETS_CONTEXT`` (``${{ toJSON(secrets) }}``) when available and falls
back to the process environment for local runs.
"""

from __future__ import annotations

import json
import os
import sys


def _load_context() -> dict:
    raw = os.environ.get("SECRETS_CONTEXT", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        print("::warning::SECRETS_CONTEXT is not valid JSON; ignoring it.")
        return {}


def _value(ctx: dict, name: str, *fallbacks: str) -> str:
    for key in (name, *fallbacks):
        value = ctx.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
        env_value = os.environ.get(key)
        if env_value is not None and env_value.strip():
            return env_value.strip()
    return ""


def main() -> int:
    ctx = _load_context()

    required = {
        "STUID": _value(ctx, "STUID", "StuId"),
        "UISPSW": _value(ctx, "UISPSW", "UISPsw"),
        "COURSE_IDS": _value(ctx, "COURSE_IDS"),
        "SMTP_EMAIL": _value(ctx, "SMTP_EMAIL"),
        "SMTP_PASSWORD": _value(ctx, "SMTP_PASSWORD"),
        "RECEIVER_EMAIL": _value(ctx, "RECEIVER_EMAIL"),
    }
    missing = [name for name, value in required.items() if not value]

    if missing:
        print("::error::缺少必需的 Secret: " + ", ".join(missing))
        print(
            "请在仓库 Settings → Secrets and variables → Actions 中补齐以上 Secret。"
            "（STUID / UISPSW 为复旦统一身份认证；SMTP_* 为发件邮箱配置）"
        )
        return 1

    llm_keys = [
        name for name in ("DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY")
        if _value(ctx, name)
    ]
    if not llm_keys:
        print(
            "::warning::未检测到 DASHSCOPE_API_KEY / DEEPSEEK_API_KEY / "
            "GEMINI_API_KEY；如果使用默认配置，摘要生成会失败。"
        )
    else:
        print("LLM API Key 已配置: " + ", ".join(llm_keys))

    smtp_email = required["SMTP_EMAIL"].lower()
    smtp_host = _value(ctx, "SMTP_HOST")
    if smtp_host and not smtp_email.endswith("@qq.com"):
        pass
    elif not smtp_host and not smtp_email.endswith("@qq.com"):
        print(
            "::warning::SMTP_EMAIL 不是 QQ 邮箱，但未设置 SMTP_HOST；"
            "程序默认连接 smtp.qq.com。请补充 SMTP_HOST / SMTP_PORT / "
            "SMTP_SECURITY（ssl 或 starttls）Secret。"
        )

    if smtp_email.endswith("@qq.com"):
        smtp_password = required["SMTP_PASSWORD"]
        if len(smtp_password) != 16:
            print(
                "::warning::QQ 邮箱的 SMTP 授权码通常是 16 位字母；"
                "当前 SMTP_PASSWORD 长度不是 16，请确认填的是授权码而不是登录密码。"
            )
        if not smtp_host:
            print("SMTP: 使用 QQ 邮箱默认 smtp.qq.com:465 (SSL)。")

    receivers = [
        a.strip()
        for a in required["RECEIVER_EMAIL"].replace(";", ",").split(",")
        if a.strip()
    ]
    print(f"预检通过：课程订阅 {required['COURSE_IDS']}，"
          f"收件人数量 {len(receivers)}。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
