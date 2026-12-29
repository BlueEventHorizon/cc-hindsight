#!/usr/bin/env python3
"""窓口係（DES-107 §3・§4、DES-106 M-01）。cc-hindsight の入口。

python3 log_reader.py <機能> [機能の指定] [共通の指定]

機能の係へ振り分け、結果分量係で量を数えるか切り出して、1 つの JSON を標準出力に書く。
終了コード: 0 結果を返した / 1 会話ログの置き場が読めない / 2 指定の誤り。

Created by k2moons
"""

import argparse
import datetime
import importlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import locations  # noqa: E402
import paging  # noqa: E402
import records  # noqa: E402
from locations import UsageError  # noqa: E402

# 失敗のときの出力の上限と、候補の数の上限（§3.7）
ERROR_LIMIT = 2000
CANDIDATE_LIMIT = 10

# 機能と、実現する係のモジュール
FUNCTIONS = {
    "search": "search",
    "overview": "overview",
    "detail": "detail",
    "failures": "failures",
    "file-history": "file_history",
}


class Parser(argparse.ArgumentParser):
    """指定の誤りを、終了コード 2 の JSON で返すための解釈器。"""

    def error(self, message):
        raise UsageError("bad_arguments", message)


class Context:
    """1 回の呼び出しの間に共有するもの。"""

    def __init__(self):
        self.skipped = records.SkipReport()
        self.git = locations.GitResolver()
        self.notes = []
        self.now = datetime.datetime.now().astimezone()


def _add_common(parser, period=False, repos=False, full=False):
    if repos:
        parser.add_argument("--all-repos", action="store_true")
        parser.add_argument("--exclude-current", action="store_true")
    if period:
        parser.add_argument("--since")
        parser.add_argument("--until")
    if full:
        parser.add_argument("--full", action="store_true")
    parser.add_argument("--count-only", action="store_true")
    parser.add_argument("--cursor")


def build_parser():
    parser = Parser(prog="log_reader.py", description="Claude Code の会話ログを読む（cc-hindsight）")
    sub = parser.add_subparsers(dest="function", parser_class=Parser)
    p = sub.add_parser("search")
    p.add_argument("--keyword", action="append", default=[])
    p.add_argument("--include-tools", action="store_true")
    p.add_argument("--any-keyword", action="store_true")
    p.add_argument("--session")
    _add_common(p, period=True, repos=True)
    p = sub.add_parser("overview")
    p.add_argument("session_id")
    p.add_argument("--sections")
    _add_common(p)
    p = sub.add_parser("detail")
    p.add_argument("session_id")
    p.add_argument("section", type=int)
    p.add_argument("--neighbors", action="store_true")
    p.add_argument("--subagents", action="store_true")
    p.add_argument("--talk-only", action="store_true")
    p.add_argument("--keyword", action="append", default=[])
    p.add_argument("--any-keyword", action="store_true")
    _add_common(p, full=True)
    p = sub.add_parser("failures")
    p.add_argument("--session")
    p.add_argument("--kind", choices=["denied", "error", "both"], default="both")
    p.add_argument("--tool")
    _add_common(p, period=True, repos=True)
    p = sub.add_parser("file-history")
    p.add_argument("file")
    p.add_argument("--include-reads", action="store_true")
    _add_common(p, period=True, repos=True)
    return parser


_DAYS = re.compile(r"^(\d+)d$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_moment(text, now, end):
    """期間の端を解釈する（§3.1）。end が真なら、日付だけの指定はその日の終わりにする。"""
    match = _DAYS.match(text)
    if match:
        return now - datetime.timedelta(days=int(match.group(1)))
    local = now.tzinfo
    if _DATE.match(text):
        try:
            day = datetime.datetime.strptime(text, "%Y-%m-%d")
        except ValueError:
            raise UsageError("bad_datetime", "日付を読めません: %s" % text)
        moment = day.replace(hour=23, minute=59, second=59, microsecond=999999) if end else day
        return moment.replace(tzinfo=local)
    from session import parse_ts
    value = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        parsed = parse_ts(text)
        if parsed is None:
            raise UsageError("bad_datetime", "日時を読めません（YYYY-MM-DD、ISO 8601、<N>d のいずれか）: %s" % text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=local)
    return parsed


def period_of(args, ctx):
    """(始まり, 終わり) の datetime。指定が無ければ None。"""
    since = parse_moment(args.since, ctx.now, False) if getattr(args, "since", None) else None
    until = parse_moment(args.until, ctx.now, True) if getattr(args, "until", None) else None
    if since and until and since > until:
        raise UsageError("bad_period", "期間の始まりが終わりより後です")
    return since, until


CURRENT_SESSION_ENV = "CLAUDE_CODE_SESSION_ID"


def excluded_session(args, ctx):
    """--exclude-current のとき、除く今のセッションの識別子を返す（§3.1）。

    今のセッションは環境変数 CLAUDE_CODE_SESSION_ID で知る。無いときは除かず、そのことを知らせる。
    """
    if not getattr(args, "exclude_current", False):
        return None
    session_id = os.environ.get(CURRENT_SESSION_ENV, "").strip()
    if not session_id:
        ctx.notes.append("環境変数 %s が無いので、今のセッションを除いていない" % CURRENT_SESSION_ENV)
        return None
    return session_id


def without_session(targets, session_id):
    """(SessionFiles, リポジトリ別ログ) の並びから、そのセッションを除く。"""
    if session_id is None:
        return targets
    return [t for t in targets if t[0].session_id != session_id]


def raw_conditions(args):
    """条件の要約に使う指定（--cursor と --count-only を除く）。"""
    values = dict(vars(args))
    for key in ("cursor", "count_only", "full"):
        values.pop(key, None)
    return values


def run(argv, ctx):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.function:
        raise UsageError("bad_arguments", "機能を指定してください（%s）" % "・".join(FUNCTIONS))
    module = importlib.import_module(FUNCTIONS[args.function])
    full = bool(getattr(args, "full", False))
    h = paging.condition_hash(args.function, raw_conditions(args), full)
    cursor = paging.decode_cursor(args.cursor, args.function, h) if args.cursor else None
    args.cursor_data = cursor
    result = module.run(args, ctx)
    frame = {"function": args.function, "status": result["status"], "conditions": result["conditions"]}
    frame.update(result.get("frame", {}))
    frame["quantity"] = result["quantity"]
    ctx.notes.extend(result.get("notes", []))
    ctx.notes.extend(locations.git_notes(ctx.git))
    frame["skipped"] = ctx.skipped.to_output()
    frame["notes"] = ctx.notes
    if args.count_only:
        for key in result.get("count_only_drop", []):
            frame.pop(key, None)
        frame["omitted_fields"] = 0
        return frame
    return paging.paginate(frame, result["items"], result["item_ids"], cursor, args.function, h,
                           t=result.get("t"), first_page_only=result.get("first_page_only", ()),
                           omitted_counts=result.get("omitted_counts"))


def error_output(kind, message, candidates=None, path=None):
    """失敗の出力。2,000 字以内、候補は 10 件まで（§3.7）。"""
    error = {"kind": kind, "message": message}
    if path is not None:
        error["path"] = path
    if candidates is not None:
        error["candidates"] = list(candidates)[:CANDIDATE_LIMIT]
    text = paging.dumps({"error": error})
    # 候補を減らし、それでも超えるときは文面を切る
    while len(text) > ERROR_LIMIT and error.get("candidates"):
        error["candidates"].pop()
        text = paging.dumps({"error": error})
    if len(text) > ERROR_LIMIT:
        error["message"] = error["message"][: max(0, len(error["message"]) - (len(text) - ERROR_LIMIT))]
        text = paging.dumps({"error": error})
    return text


def main(argv=None):
    ctx = Context()
    try:
        output = paging.dumps(run(sys.argv[1:] if argv is None else argv, ctx))
        code = 0
    except locations.ProjectsUnreadable as error:
        output, code = error_output("projects_unreadable", error.message, path=error.path), 1
    except UsageError as error:
        output, code = error_output(error.kind, error.message, error.candidates), 2
    sys.stdout.write(output + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
