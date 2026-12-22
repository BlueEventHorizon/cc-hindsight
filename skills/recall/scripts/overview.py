"""セッション概観係（DES-107 §3.3・§4.3・§7.2、DES-106 M-15・M-16）。

識別子からセッションを探し、組み立て、作業区間ごとの概観とセッションの情報をまとめる。

Created by k2moons
"""

import locations
from session import (Session, AGENT_TOOLS, CHANGE_TOOLS, display_path, head, local_iso, tool_path)

START_HEAD = 200
ENDING_HEAD = 300


def start_info(section):
    """作業区間の起点の種類と冒頭 200 字（§4.3・§4.6）。"""
    return {"kind": section.start_kind, "head": head(section.start_text, START_HEAD)}


def find_and_build(identifier, ctx, cutoff=None):
    """識別子でセッションを探して組み立てる。無ければ None。"""
    files = locations.find_session(identifier)
    if files is None:
        return None
    key, _is_git, _cwd = locations.repo_of_dir(files.project_dir, ctx.skipped, ctx.git)
    return Session(files, ctx.skipped, key, cutoff)


def section_summary(sess, section):
    tools = {}
    changed = []
    denied = errors = 0
    subagents = []
    for call in section.tool_calls:
        tools[call.name] = tools.get(call.name, 0) + 1
        status = call.status
        if status == "denied":
            denied += 1
        elif status == "error":
            errors += 1
        if call.name in CHANGE_TOOLS and status == "ok":
            path = tool_path(call)
            if path:
                shown = display_path(path, sess.repo_key)
                if shown not in changed:
                    changed.append(shown)
        if call.name in AGENT_TOOLS:
            subagents.append({"type": call.input.get("subagent_type"), "description": call.input.get("description")})
    return {"section": section.number, "timestamp": local_iso(section.timestamp), "start": start_info(section),
            "tools": tools, "changed_files": changed, "denied": denied, "errors": errors, "subagents": subagents}


def ending(sess):
    """最後の作業区間の、メインセッションの最後の text ブロックを持つ応答の冒頭 300 字（§7.2）。"""
    if not sess.sections:
        return None
    last_id, texts = None, {}
    for index in sess.sections[-1].record_indexes:
        rec = sess.records[index]
        if rec.get("type") != "assistant":
            continue
        message_id = (rec.get("message") or {}).get("id") or rec.get("uuid")
        for block in (rec.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.setdefault(message_id, []).append(block.get("text") or "")
                last_id = message_id
    if last_id is None:
        return None
    return head("".join(texts[last_id]), ENDING_HEAD)


def run(args, ctx):
    conditions = {"session_id": args.session_id}
    sess = find_and_build(args.session_id, ctx)
    if sess is None:
        return {"status": "not_found", "conditions": conditions, "frame": {}, "items": [], "item_ids": [],
                "quantity": {"items": 0, "sections": 0},
                "notes": ["セッション %s はありません" % args.session_id]}
    ctx.notes.extend(sess.notes)
    plan = locations.read_plan(sess.slug, ctx.skipped)
    info = {
        "session_id": sess.session_id,
        "repo_log": sess.repo_key,
        "period": sess.period(),
        "title": sess.title,
        "compactions": sess.compactions,
        "prs": sess.prs or None,
        "continued_in": sess.continued_in,
        "plan": plan,
        "ending": ending(sess),
    }
    items = [section_summary(sess, s) for s in sess.sections]
    return {"status": "ok", "conditions": conditions, "frame": {"session": info}, "items": items,
            "item_ids": [s.number for s in sess.sections],
            "quantity": {"items": len(items), "sections": len(items)},
            "first_page_only": [("session", "plan", "content")]}

