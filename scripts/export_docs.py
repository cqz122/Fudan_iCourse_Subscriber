#!/usr/bin/env python3
"""Export every summarized lecture into a browsable Markdown tree under docs/.

Layout (all paths are relative to the docs/ root):

    docs/README.md                             总索引
    docs/courses/README.md                     按课程列出的索引（与总索引一致）
    docs/courses/<course_id>_<课程名>/README.md   课程索引
    docs/courses/<course_id>_<课程名>/<课次>.md    单节课摘要

设计约束：
  * 不写任何「生成时间」之类的易变元数据，重复运行结果完全一致，避免
    GitHub Actions 每天制造无意义的 docs 提交。
  * 只包含已经生成摘要（summary 非空）的课次；不导出逐字稿。
  * 本脚本只依赖标准库，可在最小的 Actions 步骤里直接运行。
  * 只清理 docs/courses/ 下由本脚本管理的内容，不碰 docs/ 下的图片等文件。
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sqlite3
import sys
from collections import OrderedDict
from urllib.parse import quote


# ---------------------------------------------------------------------------
# 文件名 / Markdown 辅助
# ---------------------------------------------------------------------------

def _fname_safe(text: str, fallback: str = "lecture", max_len: int = 80) -> str:
    """把任意文本清洗成跨平台合法的文件名片段。"""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" ._")
    return cleaned or fallback


def _course_dirname(course_id: str, title: str) -> str:
    """稳定、唯一、可读的课程目录名：<course_id>_<课程名>。"""
    safe_id = _fname_safe(str(course_id), fallback="course", max_len=24)
    safe_title = _fname_safe(title or "", fallback="", max_len=48)
    return f"{safe_id}_{safe_title}" if safe_title else safe_id


def _demote_headings(md_text: str, levels: int = 1) -> str:
    """把摘要内的标题整体降级，避免与页面的 # 标题冲突。

    围栏代码块（``` / ~~~）内的内容原样保留，防止注释行被误改。
    """
    if not md_text:
        return ""
    out: list[str] = []
    in_fence = False
    for line in md_text.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            m = re.match(r"^(#{1,6})(\s+)", line)
            if m:
                hashes = "#" * min(6, len(m.group(1)) + levels)
                line = hashes + line[len(m.group(1)):]
        out.append(line)
    return "\n".join(out)


def _md_text(value) -> str:
    """单行 Markdown 文本：去掉换行并转义会影响表格的竖线。"""
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    return text.replace("|", "\\|")


def _link_target(name: str) -> str:
    """对单个路径片段做 URL 编码（保留中文可读性不是必须，稳定性优先）。"""
    return quote(name, safe="")


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


# ---------------------------------------------------------------------------
# 页面内容
# ---------------------------------------------------------------------------

def _render_lecture(course_title: str, teacher: str, lec: dict) -> str:
    sub_title = (lec.get("sub_title") or "").strip() or str(lec["sub_id"])
    date = (lec.get("date") or "").strip()
    meta = [
        f"课程：{course_title}",
        f"任课教师：{teacher or '未知'}",
        f"日期：{date or '未知'}",
        f"课次 ID：{lec['sub_id']}",
    ]
    summary = _demote_headings((lec.get("summary") or "").strip(), levels=1)
    return (
        f"# {sub_title}\n\n"
        + "> " + " · ".join(meta) + "\n"
        + ">\n"
        + "> [← 返回课程索引](README.md)\n\n"
        + summary + "\n"
    )


def _render_course_index(course: dict, lecture_files: list[tuple[dict, str]]) -> str:
    title = course["title"] or course["course_id"]
    teacher = course["teacher"] or "未知"
    lines = [
        f"# {title}",
        "",
        f"> 任课教师：{teacher} · 课程 ID：{course['course_id']} · "
        f"共 {len(lecture_files)} 讲",
        ">",
        "> [← 返回课程总览](../../README.md)",
        "",
        "## 课次列表",
        "",
        "| 日期 | 课次 | 笔记 |",
        "| --- | --- | --- |",
    ]
    for lec, filename in lecture_files:
        sub_title = _md_text(lec.get("sub_title") or lec["sub_id"])
        date = _md_text(lec.get("date") or "—")
        lines.append(
            f"| {date} | {sub_title} | [打开笔记]({_link_target(filename)}) |"
        )
    lines.append("")
    return "\n".join(lines)


def _render_root_index(courses: list[dict], link_prefix: str = "courses/") -> str:
    total = sum(len(c["lectures"]) for c in courses)
    lines = [
        "# iCourse 课程笔记归档",
        "",
        "> 本目录由 iCourse Subscriber 自动生成，内容为课程录播的 AI 摘要，"
        "仅供个人学习使用，请勿转发或公开传播。",
        "",
        f"共 **{len(courses)}** 门课程、**{total}** 个已整理课次。",
        "",
        "| 课程 | 教师 | 课次 | 最近一讲 | 索引 |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for course in courses:
        title = _md_text(course["title"] or course["course_id"])
        teacher = _md_text(course["teacher"] or "未知")
        latest = max(
            ((l.get("date") or "") for l in course["lectures"]), default=""
        ) or "—"
        dirname = course["dirname"]
        lines.append(
            f"| {title} | {teacher} | {len(course['lectures'])} | {latest} | "
            f"[课程索引]({link_prefix}{_link_target(dirname)}/README.md) |"
        )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 读取数据库
# ---------------------------------------------------------------------------

def _load_courses(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT c.course_id, c.title AS course_title, c.teacher,
               l.sub_id, l.sub_title, l.date, l.summary, l.summary_model
          FROM courses c
          JOIN lectures l ON l.course_id = c.course_id
         WHERE l.summary IS NOT NULL AND TRIM(l.summary) <> ''
         ORDER BY c.course_id,
                  COALESCE(NULLIF(l.date, ''), substr(l.sub_title, 1, 10)) DESC,
                  CAST(l.sub_id AS INTEGER) DESC
        """
    ).fetchall()

    grouped: "OrderedDict[str, dict]" = OrderedDict()
    for row in rows:
        course_id = str(row["course_id"])
        course = grouped.get(course_id)
        if course is None:
            course = {
                "course_id": course_id,
                "title": row["course_title"] or course_id,
                "teacher": row["teacher"] or "",
                "lectures": [],
            }
            grouped[course_id] = course
        course["lectures"].append({
            "sub_id": str(row["sub_id"]),
            "sub_title": row["sub_title"] or "",
            "date": row["date"] or "",
            "summary": row["summary"] or "",
            "summary_model": row["summary_model"] or "",
        })

    courses = list(grouped.values())
    for course in courses:
        course["dirname"] = _course_dirname(course["course_id"], course["title"])
        course["lectures"].sort(
            key=lambda l: (
                (l["date"] or l["sub_title"][:10] or ""),
                int(l["sub_id"]) if str(l["sub_id"]).isdigit() else 0,
            ),
            reverse=True,
        )

    # 最近有课的课程排在前面；确定性排序，重复运行不会抖动。
    courses.sort(
        key=lambda c: (
            max((l["date"] or "" for l in c["lectures"]), default=""),
            c["title"],
        ),
        reverse=True,
    )
    return courses


# ---------------------------------------------------------------------------
# 写文件 / 清理旧文件
# ---------------------------------------------------------------------------

def _lecture_filenames(lectures: list[dict]) -> list[str]:
    used: set[str] = set()
    names: list[str] = []
    for lec in lectures:
        raw_title = (lec.get("sub_title") or "").strip()
        date = (lec.get("date") or "").strip()
        base = _fname_safe(raw_title, fallback="", max_len=64)
        if not base:
            base = _fname_safe(date, fallback="", max_len=64) or _fname_safe(
                lec["sub_id"], fallback="lecture"
            )
        elif date and not base.startswith(date):
            base = f"{date}_{base}"
        candidate = f"{base}.md"
        if candidate.lower() in used:
            candidate = f"{base}_{_fname_safe(lec['sub_id'], fallback='id', max_len=24)}.md"
        counter = 2
        while candidate.lower() in used:
            candidate = (
                f"{base}_{_fname_safe(lec['sub_id'], fallback='id', max_len=24)}"
                f"_{counter}.md"
            )
            counter += 1
        used.add(candidate.lower())
        names.append(candidate)
    return names


def _write_docs(db_path: str, out_dir: str) -> int:
    if not os.path.isfile(db_path):
        print(f"数据库不存在: {db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        courses = _load_courses(conn)
    finally:
        conn.close()

    if not courses:
        print("数据库里还没有任何已生成摘要的课次，docs/ 保持不变。")
        return 0

    courses_root = os.path.join(out_dir, "courses")
    os.makedirs(courses_root, exist_ok=True)

    expected_dirs = {c["dirname"] for c in courses}
    lecture_total = 0
    for course in courses:
        course_dir = os.path.join(courses_root, course["dirname"])
        os.makedirs(course_dir, exist_ok=True)
        filenames = _lecture_filenames(course["lectures"])
        expected_files = {"README.md"} | set(filenames)

        for lec, filename in zip(course["lectures"], filenames):
            _write(
                os.path.join(course_dir, filename),
                _render_lecture(course["title"], course["teacher"], lec),
            )
            lecture_total += 1

        _write(
            os.path.join(course_dir, "README.md"),
            _render_course_index(
                course, list(zip(course["lectures"], filenames))
            ),
        )

        # 删除这门课目录下已经不再存在的旧笔记（例如课次被删除/重命名）。
        for name in os.listdir(course_dir):
            path = os.path.join(course_dir, name)
            if (
                os.path.isfile(path)
                and name.endswith(".md")
                and name not in expected_files
            ):
                os.remove(path)

    # 删除已经没有任何摘要的课程目录（仍只限 docs/courses/ 之下）。
    for name in os.listdir(courses_root):
        path = os.path.join(courses_root, name)
        if os.path.isdir(path) and name not in expected_dirs:
            shutil.rmtree(path)

    root_index = _render_root_index(courses)
    _write(os.path.join(out_dir, "README.md"), root_index)
    # 让直接打开 docs/courses/ 时也能看到总览，而不是空白目录列表。
    _write(
        os.path.join(courses_root, "README.md"),
        _render_root_index(courses, link_prefix=""),
    )

    print(
        f"已生成 docs: {len(courses)} 门课程、{lecture_total} 个课次摘要 "
        f"→ {out_dir}"
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export summarized course notes into docs/ (by course)."
    )
    parser.add_argument(
        "--db", default=os.environ.get("DB_PATH", "data/icourse.db"),
        help="SQLite database path (default: data/icourse.db)",
    )
    parser.add_argument(
        "--out", default="docs",
        help="Docs root directory (default: docs)",
    )
    args = parser.parse_args()
    sys.exit(_write_docs(args.db, args.out))


if __name__ == "__main__":
    main()
