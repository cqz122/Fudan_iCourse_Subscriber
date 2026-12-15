#!/usr/bin/env python3
"""Process only the most recent N lectures of one course.

Difference from ``run_one_lecture.py``:
  * it discovers the lecture list itself (no SUB_ID needed);
  * it keeps only lectures with playback, deduplicates by sub_title,
    sorts by date, and runs the last N;
  * it does not crawl the semester catalog and does not send email.

Env:
    COURSE_ID    required, course ID
    LIMIT        optional, number of latest lectures to run (default 3)
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _select_latest(lectures: list[dict], limit: int) -> list[dict]:
    """Keep playable, deduplicated lectures, then return the last ``limit``."""
    playable = [l for l in lectures if l.get("has_playback")]
    seen: dict[str, dict] = {}
    deduped: list[dict] = []
    for lec in playable:
        title = lec.get("sub_title", "")
        if not title:
            deduped.append(lec)
            continue
        existing = seen.get(title)
        if existing is None:
            seen[title] = lec
            deduped.append(lec)
        elif not existing.get("has_playback") and lec.get("has_playback"):
            deduped[deduped.index(existing)] = lec
            seen[title] = lec
    deduped.sort(key=lambda l: (l.get("date", "") or "", l.get("sub_title", "") or ""))
    if limit <= 0:
        limit = 3
    return deduped[-limit:]


def main() -> None:
    course_id = os.environ.get("COURSE_ID", "").strip()
    if not course_id:
        print("error: COURSE_ID 必须设置", file=sys.stderr)
        sys.exit(2)
    try:
        limit = int(os.environ.get("LIMIT", "3").strip() or "3")
    except ValueError:
        limit = 3

    from src.runtime import config
    from src.data.database import Database
    from src.api.icourse import ICourseClient
    from src.pipeline.lecture_runner import LectureRunner
    from src.runtime.reporter import Reporter
    from src.runtime.scheduler import Scheduler
    from src.ai.summarizer import Summarizer
    from src.ai.transcriber import Transcriber
    from main import login_with_retry

    reporter = Reporter()
    db = Database()
    transcriber = Transcriber()
    summarizer = Summarizer()

    print(f"[recent] course_id={course_id} limit={limit}")
    print(f"[recent] official_transcript={config.USE_OFFICIAL_TRANSCRIPT}")

    vpn = login_with_retry()
    client = ICourseClient(vpn)

    detail = client.get_course_detail(course_id)
    course_title = detail["title"]
    teacher = detail["teacher"]
    db.upsert_course(course_id, course_title, teacher)
    print(f"[recent] 课程: {course_title}（{teacher}）")

    selected = _select_latest(detail["lectures"], limit)
    if not selected:
        print("error: 该课程没有可播放的课次", file=sys.stderr)
        sys.exit(1)

    print(f"[recent] 已选最近 {len(selected)} 节：")
    for lec in selected:
        print(f"  - {lec.get('date', '')} {lec.get('sub_title', '')} (sub_id={lec['sub_id']})")

    # Make sure every selected lecture is represented in the DB.
    for lec in selected:
        db.insert_lecture(
            str(lec["sub_id"]), course_id,
            lec.get("sub_title", ""), lec.get("date", ""),
        )

    scheduler = Scheduler(reporter=reporter)
    try:
        runner = LectureRunner(client, db, scheduler, transcriber, summarizer, reporter)
        runner.prefetch_first(course_id, str(selected[0]["sub_id"]))
        for i, lec in enumerate(selected):
            next_info = None
            if i + 1 < len(selected):
                next_info = (course_id, str(selected[i + 1]["sub_id"]))
            started = time.time()
            summary = runner.run(course_id, course_title, lec, next_info=next_info)
            elapsed = time.time() - started
            if summary:
                print(f"[recent] 完成 {lec.get('sub_title', '')}: {len(summary)} 字，用时 {elapsed/60:.1f} 分钟")
            else:
                print(f"[recent] 跳过/空结果 {lec.get('sub_title', '')}，用时 {elapsed/60:.1f} 分钟")
    finally:
        scheduler.shutdown()

    print("[recent] 全部完成")


if __name__ == "__main__":
    main()
