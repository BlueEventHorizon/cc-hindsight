"""作業区間詳細係（DES-107 §3.4・§4.4・§7.3、DES-106 M-17・M-18）。

指定した起点区切りの作業区間の記録を、記録の順に項目として並べる。ファイルの変更は差分にする。

Created by k2moons
"""

import copy
import difflib
import json

import paging
import records
import starts
from overview import find_and_build
from search import ANSWER_TOOL, excerpt, has_words, split_keywords
from session import CHANGE_TOOLS, AGENT_TOOLS, blocks

# 差分を作れたときに入力から外す項目（同じ内容を 2 度出さない）
DIFF_INPUT_KEYS = ("old_string", "new_string", "edits", "content")
# 会話だけの指定で返す項目の種類（このほかに、質問への回答の記録を返す）
TALK_KINDS = ("start", "subagent_prompt", "queued_prompt", "response")


def patch_to_diff(patch):
    """structuredPatch のハンクを unified diff の形にする（ログ仕様 §6.4）。作れなければ None。"""
    if not isinstance(patch, list) or not patch:
        return None
    out = []
    for hunk in patch:
        if not isinstance(hunk, dict):
            return None
        out.append("@@ -%s,%s +%s,%s @@" % (hunk.get("oldStart"), hunk.get("oldLines"),
                                            hunk.get("newStart"), hunk.get("newLines")))
        out.extend(str(line) for line in hunk.get("lines") or [])
    return "\n".join(out)


def _unified(old, new):
    if not isinstance(old, str) or not isinstance(new, str):
        return None
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=3))
    return "\n".join(lines[2:])  # 先頭の ---・+++ の行は、ファイル名が無いので外す


def make_diff(call):
    """変更のツールの差分（§7.3 の 2）。作れなければ None。"""
    if call.name not in CHANGE_TOOLS:
        return None
    result = (call.result or {}).get("tool_use_result")
    if isinstance(result, dict):
        diff = patch_to_diff(result.get("structuredPatch"))
        if diff:
            return diff
    if call.name == "Edit":
        return _unified(call.input.get("old_string"), call.input.get("new_string"))
    if call.name == "MultiEdit" and isinstance(call.input.get("edits"), list):
        parts = [_unified(e.get("old_string"), e.get("new_string")) for e in call.input["edits"] if isinstance(e, dict)]
        parts = [p for p in parts if p is not None]
        return "\n".join(parts) if parts else None
    return None


def _omit_strings(value, full, counter):
    """入力の各文字列の値を 2,000 字に省略する。"""
    if isinstance(value, dict):
        return {k: _omit_strings(v, full, counter) for k, v in value.items()}
    if isinstance(value, list):
        return [_omit_strings(v, full, counter) for v in value]
    if isinstance(value, str):
        text, omitted = paging.omit(value, paging.INPUT_LIMIT, full)
        counter[0] += omitted
        return text
    return value


def tool_item(call, full):
    """ツール呼び出し記録の項目。(項目, 省略した数)。"""
    counter = [0]
    data = copy.deepcopy(call.input)
    diff = make_diff(call)
    if diff is not None:
        for key in DIFF_INPUT_KEYS:
            data.pop(key, None)
    item = {"kind": "tool", "tool_use_id": call.id, "name": call.name, "input": _omit_strings(data, full, counter)}
    if diff is not None:
        item["diff"], omitted = paging.omit(diff, paging.DIFF_LIMIT, full)
        counter[0] += omitted
    item["status"] = call.status
    if call.status == "denied":
        item["denial_reason"] = call.denial_reason
    if call.result is not None:
        item["result"], omitted = paging.omit(call.result.get("text"), paging.RESULT_LIMIT, full)
        counter[0] += omitted
    return item, counter[0]


class _Builder:
    def __init__(self, sess, args):
        self.sess = sess
        self.full = bool(args.full)
        self.with_subagents = bool(args.subagents)
        self.items, self.ids, self.omitted = [], [], []
        # ツール呼び出し記録の、省略する前の本文。キーワードの照合に使う
        self.raw = {}
        self.calls = {}
        for call in sess.all_tool_calls():
            self.calls[(call.agent_id, call.use_uuid, call.block_index)] = call
        self.launched = {}
        for sub in sess.subagents.values():
            if sub.launch_tool_use_id:
                self.launched.setdefault(sub.launch_tool_use_id, []).append(sub)
        self.seq = 0

    def add(self, section, item, item_id, omitted=0, agent=None):
        entry = {"section": section.number, "seq": self.seq}
        if agent is not None:
            entry["agent"] = agent.info()
        entry.update(item)
        self.seq += 1
        self.items.append(entry)
        self.ids.append(item_id)
        self.omitted.append(omitted)

    def records(self, section, recs, indexes, agent=None):
        prefix = agent.id if agent else "main"
        responses = {}
        for index in indexes:
            rec = recs[index]
            uuid = rec.get("uuid")
            kind = rec.get("type")
            if kind == "user":
                text = starts.body_text((rec.get("message") or {}).get("content"))
                if agent is None and uuid and uuid == section.start_uuid:
                    self.add(section, {"kind": "start", "start_kind": section.start_kind,
                                       "command": section.start_command, "text": text},
                             "%s:%s:0" % (prefix, uuid))
                elif agent is not None and index == agent.prompt_index:
                    self.add(section, {"kind": "subagent_prompt", "text": agent.prompt_text},
                             "%s:%s:0" % (prefix, uuid), agent=agent)
                elif rec.get("isCompactSummary"):
                    self.add(section, {"kind": "compact_summary", "text": text}, "%s:%s:0" % (prefix, uuid),
                             agent=agent)
            elif kind == records.QUEUED:
                self.add(section, {"kind": "queued_prompt", "input_kind": starts.queued_kind(rec),
                                   "text": starts.body_text((rec.get("message") or {}).get("content"))},
                         "%s:%s:0" % (prefix, uuid), agent=agent)
            elif kind == "assistant":
                message_id = (rec.get("message") or {}).get("id") or uuid
                for block_index, block in enumerate(blocks(rec)):
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text":
                        if message_id in responses:
                            responses[message_id]["text"] += block.get("text") or ""
                        else:
                            self.add(section, {"kind": "response", "text": block.get("text") or ""},
                                     "%s:%s:%d" % (prefix, uuid, block_index), agent=agent)
                            responses[message_id] = self.items[-1]
                    elif block.get("type") == "tool_use":
                        call = self.calls.get((agent.id if agent else None, uuid, block_index))
                        if call is None:
                            continue
                        item, omitted = tool_item(call, self.full)
                        item_id = "%s:%s:%d" % (prefix, uuid, block_index)
                        self.raw[item_id] = "\n".join((json.dumps(call.input, ensure_ascii=False), make_diff(call) or "",
                                                       (call.result or {}).get("text") or ""))
                        self.add(section, item, item_id, omitted, agent=agent)
                        if self.with_subagents and call.name in AGENT_TOOLS:
                            for sub in self.launched.get(call.id, []):
                                self.records(section, sub.records, range(len(sub.records)), sub)

    def section(self, section):
        self.seq = 0
        self.records(section, self.sess.records, section.record_indexes)

    def narrow(self, talk_only, words, any_word):
        """会話だけ・キーワードの指定で項目を絞る。seq は絞る前の番号のまま残す。

        同じ応答の text ブロックをまとめ終えてから照合するので、項目を並べた後に呼ぶ。
        """
        kept = []
        for item, item_id, omitted in zip(self.items, self.ids, self.omitted):
            if talk_only and item["kind"] not in TALK_KINDS and item.get("name") != ANSWER_TOOL:
                continue
            if words:
                text = self.raw[item_id] if item["kind"] == "tool" else item.get("text") or ""
                lowered = text.lower()
                if not has_words(lowered, words, any_word):
                    continue
                word = next(w for w in words if w in lowered)
                item["excerpt"] = excerpt(text, word)
            kept.append((item, item_id, omitted))
        self.items = [k[0] for k in kept]
        self.ids = [k[1] for k in kept]
        self.omitted = [k[2] for k in kept]


def run(args, ctx):
    words = split_keywords(args.keyword)
    any_word = bool(args.any_keyword)
    conditions = {"session_id": args.session_id, "section": args.section, "neighbors": bool(args.neighbors),
                  "subagents": bool(args.subagents), "full": bool(args.full), "talk_only": bool(args.talk_only),
                  "keywords": words, "keyword_mode": "any" if any_word else "all"}
    sess = find_and_build(args.session_id, ctx)
    empty = {"status": "not_found", "conditions": conditions, "items": [], "item_ids": [],
             "quantity": {"items": 0, "sections": 0}}
    if sess is None:
        return dict(empty, frame={"session_id": None, "section": args.section, "section_count": None},
                    notes=["セッション %s はありません" % args.session_id])
    ctx.notes.extend(sess.notes)
    count = len(sess.sections)
    frame = {"session_id": sess.session_id, "section": args.section, "section_count": count}
    target = sess.section(args.section)
    if target is None:
        return dict(empty, frame=frame, notes=["起点区切りの作業区間 %s はありません（1〜%d）" % (args.section, count)])
    numbers = [args.section]
    if args.neighbors:
        numbers = [n for n in (args.section - 1, args.section, args.section + 1) if sess.section(n)]
    builder = _Builder(sess, args)
    for number in numbers:
        builder.section(sess.section(number))
    builder.narrow(args.talk_only, words, any_word)
    return {"status": "ok", "conditions": conditions, "frame": frame, "items": builder.items,
            "item_ids": builder.ids, "omitted_counts": builder.omitted,
            "quantity": {"items": len(builder.items), "sections": len(numbers)}}
