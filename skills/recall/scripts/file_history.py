"""ファイル逆引き係（DES-107 §3.6・§4.6・§7.5、DES-106 M-21・M-22）。

指定したファイルを扱ったツール呼び出し記録を、新しい順に返す。

Created by k2moons
"""

import datetime
import os

import locations
import records
from detail import make_diff
from overview import start_info
from session import CHANGE_TOOLS, READ_TOOLS, Session, local_iso, parse_ts, tool_path


def _under(path, root):
    try:
        return bool(root) and os.path.commonpath([path, root]) == root
    except ValueError:
        return False


class Target:
    """指定したファイル（§7.5 の判定の 1）。"""

    def __init__(self, file_arg, git):
        self.path = os.path.normpath(os.path.abspath(file_arg))
        resolved = git.resolve(self.path)
        self.main_root, self.top = resolved if resolved else (None, None)
        self.relative = os.path.relpath(self.path, self.top) if self.top and _under(self.path, self.top) else None


def record_top(call, sess, git):
    """記録の作業ツリーの最上位（§7.5 の判定の 3）。cwd が今は無ければ、セッションの代表の作業ディレクトリ。"""
    if call.cwd and os.path.isdir(call.cwd):
        resolved = git.resolve(call.cwd)
        return resolved[1] if resolved else None
    return sess.first_cwd


def same_file(call, path, sess, target, git):
    if target.main_root and sess.repo_key == target.main_root and target.relative is not None:
        top = record_top(call, sess, git)
        if top and _under(path, os.path.normpath(top)):
            return os.path.relpath(path, os.path.normpath(top)) == target.relative
    return path == target.path


def operation(call):
    if call.name == "Write":
        result = (call.result or {}).get("tool_use_result")
        return "create" if isinstance(result, dict) and result.get("type") == "create" else "edit"
    if call.name in CHANGE_TOOLS:
        return "edit"
    return "read"


def line_counts(call, op):
    """追加・削除した行数（§7.5 の判定の 5）。"""
    result = (call.result or {}).get("tool_use_result")
    patch = result.get("structuredPatch") if isinstance(result, dict) else None
    if isinstance(patch, list) and patch:
        lines = [str(l) for h in patch if isinstance(h, dict) for l in (h.get("lines") or [])]
        return sum(l.startswith("+") for l in lines), sum(l.startswith("-") for l in lines)
    if op == "create":
        content = call.input.get("content")
        return (len(content.splitlines()) if isinstance(content, str) else 0), 0
    diff = make_diff(call)
    if diff is None:
        return None, None
    lines = [l for l in diff.splitlines() if not l.startswith("@@")]
    return sum(l.startswith("+") for l in lines), sum(l.startswith("-") for l in lines)


def run(args, ctx):
    import log_reader
    since, until = log_reader.period_of(args, ctx)
    target = Target(args.file, ctx.git)
    targets, label = locations.sessions_in_scope(args.all_repos, ctx.skipped, ctx.git,
                                                 since.timestamp() if since else None)
    excluded = log_reader.excluded_session(args, ctx)
    targets = log_reader.without_session(targets, excluded)
    conditions = {"repo_log": label, "excluded_session": excluded, "file": target.path, "include_reads": bool(args.include_reads),
                  "since": local_iso(since), "until": local_iso(until)}
    tools = dict(CHANGE_TOOLS)
    if args.include_reads:
        tools.update(READ_TOOLS)
    found = []
    # ツールの入力のパスは、絶対でも相対でもファイル名を含むので、ファイル名を含まないセッションは読まずに除く（§5.5）
    needles = [records.needle_forms(os.path.basename(target.path))]
    for files, key in targets:
        if not records.files_may_contain(files.content_paths(), needles):
            continue
        sess = Session(files, ctx.skipped, key)
        ctx.notes.extend("%s: %s" % (sess.session_id, n) for n in sess.notes)
        for call in sess.all_tool_calls():
            if call.name not in tools or call.status != "ok":
                continue
            path = tool_path(call)
            if path is None or not same_file(call, path, sess, target, ctx.git):
                continue
            moment = parse_ts(call.event_timestamp)
            if (since and (moment is None or moment < since)) or (until and (moment is None or moment > until)):
                continue
            op = operation(call)
            item = {"session_id": sess.session_id, "section": call.section, "timestamp": local_iso(moment),
                    "agent": sess.subagents[call.agent_id].info() if call.agent_id else None,
                    "operation": op, "path": path}
            if op != "read":
                item["added"], item["removed"] = line_counts(call, op)
            section = sess.section(call.section)
            item["start"] = start_info(section) if section else None
            found.append((moment, call.id, item))
    epoch = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    found.sort(key=lambda x: (x[0] or epoch, x[1] or ""), reverse=True)
    items = [f[2] for f in found]
    return {"status": "ok", "conditions": conditions, "items": items, "item_ids": [f[1] for f in found],
            "quantity": {"items": len(items), "sections": len({(i["session_id"], i["section"]) for i in items})}}
