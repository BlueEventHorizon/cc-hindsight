"""却下エラー抽出係（DES-107 §3.5・§4.5・§7.4、DES-106 M-19・M-20）。

ツール呼び出し却下記録とツール呼び出し実行エラー記録を 1 件ずつ、新しい順に返し、直後の対処を添える。

Created by k2moons
"""

import datetime
import json

import locations
import records
from locations import UsageError
from session import Session, blocks, local_iso, parse_ts

INPUT_HEAD = 300
ERROR_HEAD = 1000
FOLLOWUP_HEAD = 200

# 実行エラー・却下の記録に必ず書かれる形（§5.5）。どれも無いファイルには、該当する記録が無い
FAILURE_MARKS = {b'"is_error":true', b'"is_error": true', b'"toolDenialKind"'}


def input_head(call):
    """入力の冒頭 300 字。Bash は command の値、それ以外は入力の JSON 文字列（§4.5）。"""
    if call.name == "Bash" and isinstance(call.input.get("command"), str):
        text = call.input["command"]
    else:
        text = json.dumps(call.input, ensure_ascii=False)
    return text[:INPUT_HEAD]


def followup(recs, after_index):
    """該当する記録より後の、最初の tool_use か text（§7.4）。無ければ None。"""
    for rec in recs[after_index + 1:]:
        if rec.get("type") != "assistant":
            continue
        for block in blocks(rec):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                head = "%s: %s" % (block.get("name"), json.dumps(block.get("input"), ensure_ascii=False))
                return {"kind": "tool", "head": head[:FOLLOWUP_HEAD]}
            if block.get("type") == "text" and (block.get("text") or "").strip():
                return {"kind": "response", "head": block["text"][:FOLLOWUP_HEAD]}
    return None


def collect(sess, args, since, until):
    """1 つのセッションの該当する記録。"""
    wanted = {"denied": ("denied",), "error": ("error",), "both": ("denied", "error")}[args.kind]
    tool = args.tool.lower() if args.tool else None
    found = []
    for call in sess.all_tool_calls():
        status = call.status
        if status not in wanted:
            continue
        if tool is not None and (call.name or "").lower() != tool:
            continue
        moment = parse_ts(call.event_timestamp)
        if (since and (moment is None or moment < since)) or (until and (moment is None or moment > until)):
            continue
        agent = sess.subagents[call.agent_id].info() if call.agent_id else None
        item = {"session_id": sess.session_id, "section": call.section, "timestamp": local_iso(moment),
                "agent": agent, "tool": call.name, "input_head": input_head(call), "kind": status}
        if status == "denied":
            item["reason"] = call.denial_reason
        else:
            item["error_text"] = (call.result.get("text") or "")[:ERROR_HEAD]
        item["followup"] = followup(sess.records_of(call.agent_id), call.result["index"])
        found.append((moment, call.id, item))
    return found


def run(args, ctx):
    import log_reader
    if args.session and args.all_repos:
        raise UsageError("bad_arguments", "--session と --all-repos は同時に指定できません")
    since, until = log_reader.period_of(args, ctx)
    conditions = {"session_id": args.session, "kind": args.kind, "tool": args.tool,
                  "since": local_iso(since), "until": local_iso(until)}
    found = []
    if args.session:
        files = locations.find_session(args.session)
        if files is None:
            conditions["repo_log"] = None
            return {"status": "not_found", "conditions": conditions, "items": [], "item_ids": [],
                    "quantity": {"items": 0, "sections": 0}, "notes": ["セッション %s はありません" % args.session]}
        key, _is_git, _cwd = locations.repo_of_dir(files.project_dir, ctx.skipped, ctx.git)
        targets, conditions["repo_log"] = [(files, key)], key
    else:
        targets, conditions["repo_log"] = locations.sessions_in_scope(
            args.all_repos, ctx.skipped, ctx.git, since.timestamp() if since else None)
    conditions["excluded_session"] = log_reader.excluded_session(args, ctx)
    targets = log_reader.without_session(targets, conditions["excluded_session"])
    for files, key in targets:
        # 実行エラーの印も却下の印も無いセッションは、読まずに除く（§5.5）
        if not records.files_may_contain(files.content_paths(), [FAILURE_MARKS]):
            continue
        sess = Session(files, ctx.skipped, key)
        ctx.notes.extend("%s: %s" % (sess.session_id, n) for n in sess.notes)
        found.extend(collect(sess, args, since, until))
    epoch = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    found.sort(key=lambda x: (x[0] or epoch, x[1] or ""), reverse=True)
    items = [f[2] for f in found]
    sections = {(i["session_id"], i["section"]) for i in items}
    return {"status": "ok", "conditions": conditions, "items": items, "item_ids": [f[1] for f in found],
            "quantity": {"items": len(items), "sections": len(sections)}}
