#!/usr/bin/env python3
"""Send a test email using the same SMTP settings as the main pipeline.

Usage (locally):
    SMTP_EMAIL=... SMTP_PASSWORD=... RECEIVER_EMAIL=... python scripts/test_email.py

On GitHub Actions, run the "Test Email" workflow.  Only standard-library
modules are imported, so no pip install step is needed.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.runtime import config  # noqa: E402
from src.api.smtp_client import (  # noqa: E402
    describe_email_config,
    email_config_missing,
    open_smtp,
    parse_receivers,
    smtp_failure_hint,
)


def main() -> int:
    missing = email_config_missing()
    print(f"[Test Email] SMTP config: {describe_email_config()}")
    if missing:
        print("::error::邮件配置不完整，缺少: " + ", ".join(missing))
        return 2

    receivers = parse_receivers(config.RECEIVER_EMAIL)
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    body = (
        "这是一封 iCourse Subscriber 测试邮件。\n\n"
        "如果你收到了这封邮件，说明仓库里的 SMTP Secret "
        "（SMTP_EMAIL / SMTP_PASSWORD / RECEIVER_EMAIL）配置正确，"
        "可以正常发送课程笔记。\n\n"
        f"SMTP: {config.SMTP_HOST}:{config.SMTP_PORT} "
        f"({config.SMTP_SECURITY})\n"
        f"发送时间: {now_utc}\n\n"
        "注意：如果没在收件箱看到，请检查垃圾邮件/广告邮件文件夹。\n"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(
        "[FiCS] 测试邮件 - 定时邮件配置验证", "utf-8"
    )
    msg["From"] = formataddr(("iCourse Subscriber", config.SMTP_EMAIL))
    msg["To"] = ", ".join(receivers)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=config.SMTP_EMAIL.split("@")[-1])

    server = None
    try:
        server = open_smtp()
        server.login(config.SMTP_EMAIL, config.SMTP_PASSWORD)
        refused = server.sendmail(
            config.SMTP_EMAIL, receivers, msg.as_string()
        )
    except Exception as exc:
        print("::error::测试邮件发送失败: " + smtp_failure_hint(exc))
        return 1
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                pass

    if refused:
        print(f"::warning::部分/全部收件人被拒绝: {list(refused)}")
        return 1
    print(
        f"[Test Email] OK: 已发送到 {', '.join(receivers)}。"
        "请检查收件箱和垃圾邮件文件夹。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
