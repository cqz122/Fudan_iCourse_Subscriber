#!/usr/bin/env python3
"""只处理**一个**指定课次（course_id + sub_id），不枚举整门课、不发邮件。

和 main.py 的区别：
  * 不做学期目录爬取（那一步会拉几千门课的目录，很慢）；
  * 只处理 SUB_ID 指定的那一讲，其余课次完全不碰；
  * 结果照常写库并 mark_processed，下次 `check` 不会重复处理。

Env:
    COURSE_ID             必填，课程 ID
    SUB_ID                必填，课次 sub_id
    USE_OFFICIAL_TRANSCRIPT  可选，"1" 表示优先用官方字幕（拿不到/不完整会回退 ASR）
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    course_id = os.environ.get("COURSE_ID", "").strip()
    sub_id = os.environ.get("SUB_ID", "").strip()
    if not course_id or not sub_id:
        print("error: COURSE_ID / SUB_ID 必须设置", file=sys.stderr)
        sys.exit(2)

    from src.runtime import config
    from src.data.database import Database
    from src.api.icourse import ICourseClient
    from src.pipeline.lecture_runner import LectureRunner
    from src.runtime.reporter import Reporter
    from src.runtime.scheduler import Scheduler
    from src.ai.summarizer import Summarizer
    from src.ai.transcriber import Transcriber
    from src.api.webvpn import WebVPNSession
    from main import login_with_retry

    reporter = Reporter()
    db = Database()
    transcriber = Transcriber()
    summarizer = Summarizer()

    print(f"[one] course_id={course_id} sub_id={sub_id}")
    print(f"[one] official_transcript={config.USE_OFFICIAL_TRANSCRIPT}")

    vpn = login_with_retry()
    client = ICourseClient(vpn)

    detail = client.get_course_detail(course_id)
    course_title = detail["title"]
    teacher = detail["teacher"]
    db.upsert_course(course_id, course_title, teacher)
    print(f"[one] 课程: {course_title}（{teacher}）")

    target = None
    for lec in detail["lectures"]:
        if str(lec["sub_id"]) == sub_id:
            target = lec
            break
    if not target:
        print(f"error: 课程里找不到 sub_id={sub_id}", file=sys.stderr)
        sys.exit(1)
    if not target.get("has_playback"):
        print(f"error: sub_id={sub_id} 没有回放", file=sys.stderr)
        sys.exit(1)

    print(f"[one] 课次: {target.get('sub_title')}  日期: {target.get('date')}")
    db.insert_lecture(sub_id, course_id, target.get("sub_title", ""),
                      target.get("date", ""))

    scheduler = Scheduler(reporter=reporter)
    try:
        runner = LectureRunner(client, db, scheduler, transcriber, summarizer,
                               reporter)
        started = time.time()
        summary = runner.run(course_id, course_title, target, next_info=None)
        elapsed = time.time() - started
    finally:
        scheduler.shutdown()

    if summary:
        print(f"\n[one] 完成，{len(summary)} 字，用时 {elapsed/60:.1f} 分钟")
    else:
        print("\n[one] runner 返回空 —— 可能被跳过，检查上面的日志")
        sys.exit(1)


if __name__ == "__main__":
    main()
