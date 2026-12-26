"""セッション検索係（DES-107 §3.2・§4.2・§7.1、DES-106 M-13・M-14）。

対象のリポジトリ別ログのセッションを組み立て、期間とキーワードで照合し、新しい順に返す。
続きの呼び出しでは、最初の呼び出しの時点より後の記録を使わない（§8.3）。

Created by k2moons
"""

import datetime
import json

import locations
import records
import starts
from session import Session, blocks, local_iso, parse_ts

MATCHED_SECTIONS = 5
# 回答を、ツール呼び出し記録を含めない検索でも照合するツール
ANSWER_TOOL = "AskUserQuestion"
EXCERPT_SIDE = 60


def split_keywords(values):
    """--keyword の値を空白（半角・全角）で語に分ける。"""
    words = []
    for value in values or []:
        words.extend(w.lower() for w in value.split() if w)
    return words


def _texts(rec):
    return [b.get("text") or "" for b in blocks(rec) if isinstance(b, dict) and b.get("type") == "text"]


def section_parts(sess, section, include_tools):
    """作業区間の検索対象を (種類, 本文) の並びで返す（§7.1）。"""
    parts = []
    if section.start_kind == starts.HUMAN_PROMPT and section.start_text:
        parts.append(("prompt", section.start_text))
    for index in section.record_indexes:
        rec = sess.records[index]
        if rec.get("type") == "assistant":
            parts.extend(("response", t) for t in _texts(rec))
        elif rec.get("type") == "user" and rec.get("isCompactSummary"):
            parts.append(("compact_summary", starts.body_text((rec.get("message") or {}).get("content"))))
        elif rec.get("type") == records.QUEUED and starts.queued_kind(rec) == starts.HUMAN_PROMPT:
            parts.append(("prompt", starts.command_line(starts.body_text((rec.get("message") or {}).get("content")))))
    for agent_id in section.subagent_ids:
        sub = sess.subagents[agent_id]
        if sub.prompt_text:
            parts.append(("subagent", sub.prompt_text))
        for rec in sub.records:
            if rec.get("type") == "assistant":
                parts.extend(("subagent", t) for t in _texts(rec))
    if not include_tools:
        # 人が答えた内容は決定そのものなので、既定の検索対象にする（§7.1）
        parts.extend(("answer", call.result.get("text") or "") for call in section.tool_calls
                     if call.name == ANSWER_TOOL and call.status == "ok")
    else:
        for call in section.tool_calls:
            parts.append(("tool", json.dumps(call.input, ensure_ascii=False)))
            if call.result is not None:
                parts.append(("tool", call.result.get("text") or ""))
    return parts


def excerpt(text, word):
    lowered = text.lower()
    index = lowered.find(word)
    if index < 0:
        return None
    start = max(0, index - EXCERPT_SIDE)
    end = min(len(text), index + len(word) + EXCERPT_SIDE)
    return text[start:end].replace("\r", " ").replace("\n", " ")


def has_words(text, words, any_word):
    """小文字にした text が語を含むか。any_word なら 1 つでよく、そうでなければすべて要る（§7.1）。"""
    return any(w in text for w in words) if any_word else all(w in text for w in words)


def match_section(sess, section, words, include_tools, any_word=False):
    parts = section_parts(sess, section, include_tools)
    whole = "\n".join(text for _, text in parts).lower()
    if not has_words(whole, words, any_word):
        return None
    # 抜粋の語: すべての語を求めるときは最初の語、どれかでよいときは含まれる語のうち最初のもの
    word = words[0] if not any_word else next(w for w in words if w in whole)
    for source, text in parts:
        found = excerpt(text, word)
        if found is not None:
            return {"section": section.number, "timestamp": local_iso(section.timestamp),
                    "source": source, "excerpt": found}
    return {"section": section.number, "timestamp": local_iso(section.timestamp), "source": None, "excerpt": None}


def _overlaps(sess, since, until):
    if sess.first_ts is None:
        return False
    if since is not None and sess.last_ts < since:
        return False
    if until is not None and sess.first_ts > until:
        return False
    return True


def run(args, ctx):
    import log_reader
    since, until = log_reader.period_of(args, ctx)
    cursor = getattr(args, "cursor_data", None)
    t = cursor.get("t") if cursor and cursor.get("t") else ctx.now.isoformat(timespec="microseconds")
    cutoff = parse_ts(t)
    words = split_keywords(args.keyword)
    any_word = bool(getattr(args, "any_keyword", False))
    found, label = locations.sessions_in_scope(args.all_repos, ctx.skipped, ctx.git,
                                               since.timestamp() if since else None)
    excluded = log_reader.excluded_session(args, ctx)
    found = log_reader.without_session(found, excluded)
    conditions = {"repo_log": label, "excluded_session": excluded,
                  "since": local_iso(since), "until": local_iso(until),
                  "keywords": words, "keyword_mode": "any" if any_word else "all", "include_tools": bool(args.include_tools)}
    results = []
    total_sections = 0
    if any_word:
        # どれかの語でよいときは、すべての語の形を 1 つの集合にする。照らせない語があれば絞らない
        narrowing = words if all(records.keyword_prefilterable(w) for w in words) else []
        lower = records.needs_lowering(narrowing)
        needles = [set().union(*(records.needle_forms(w, lower=lower) for w in narrowing))] if narrowing else []
    else:
        narrowing = [w for w in words if records.keyword_prefilterable(w)]
        lower = records.needs_lowering(narrowing)
        needles = [records.needle_forms(w, lower=lower) for w in narrowing]
    for files, key in found:
        # 結果に入りえないセッションは、記録として読まずに除く（§5.5）
        if needles and not records.files_may_contain(files.content_paths(), needles, lower=lower):
            continue
        sess = Session(files, ctx.skipped, key, cutoff)
        if not _overlaps(sess, since, until):
            continue
        item = {"session_id": sess.session_id, "repo_log": key, "period": sess.period(),
                "title": sess.title, "title_source": sess.title_source}
        if words:
            title_matched = bool(sess.title) and has_words(sess.title.lower(), words, any_word)
            matched = [m for m in (match_section(sess, s, words, args.include_tools, any_word)
                                   for s in sess.sections) if m]
            if not title_matched and not matched:
                continue
            # 抜粋は量を絞るが、一致した番号はすべて返す（§4.2）
            item.update({"title_matched": title_matched, "matched_sections": matched[:MATCHED_SECTIONS],
                         "matched_section_count": len(matched),
                         "matched_section_numbers": [m["section"] for m in matched]})
            total_sections += len(matched)
        else:
            total_sections += len(sess.sections)
        if sess.notes:
            ctx.notes.extend("%s: %s" % (sess.session_id, n) for n in sess.notes)
        results.append((sess.last_ts, sess.session_id, item))
    results.sort(key=lambda x: (x[0] or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc), x[1]),
                 reverse=True)
    items = [r[2] for r in results]
    return {"status": "ok", "conditions": conditions, "items": items, "item_ids": [i["session_id"] for i in items],
            "quantity": {"items": len(items), "sections": total_sections}, "t": t}
