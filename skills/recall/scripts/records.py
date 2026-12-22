"""記録読取係（DES-107 §5.3、DES-106 M-07・M-08・M-09）。

会話ログのファイルを直接読むのは、この係だけである。
使う種類と項目だけを新しい辞書に写して返し、それ以外の項目は後ろの係に渡さない。
写すかどうかは、記録の種類と項目の名前だけで決め、値の内容は見ない。

Created by k2moons
"""

import json

# すべての種類に共通して写す項目
_COMMON_FIELDS = ("type", "uuid", "parentUuid", "timestamp", "sessionId",
                  "isSidechain", "agentId", "cwd", "slug")

# 種類ごとに写す、入れ子でない項目
_USER_FIELDS = ("isMeta", "isCompactSummary", "promptSource", "turnOrigin",
                "toolDenialKind", "sourceToolAssistantUUID")
_ORIGIN_FIELDS = ("kind", "handback")
_TOOL_USE_RESULT_FIELDS = ("type", "filePath", "structuredPatch", "agentId")
_METADATA_FIELDS = {
    "custom-title": ("customTitle",),
    "ai-title": ("aiTitle",),
    "pr-link": ("prNumber", "prUrl", "prRepository"),
    "continued-in": ("continuedInSessionId",),
}
_META_JSON_FIELDS = ("agentType", "description", "toolUseId", "parentAgentId")

# 画像を置き換える文字列
IMAGE_PLACEHOLDER = "[画像]"


class SkipReport:
    """読み飛ばしの報告（DES-107 §4.1 の skipped の元）。"""

    def __init__(self):
        self.unreadable_files = []   # [{"path": …, "reason": …}]
        self.bad_lines = 0           # JSON として読めない行、オブジェクトでない行
        self.discarded_records = 0   # 使う種類の表に無いため捨てた記録
        self.unreadable_plan = None  # 読めなかった計画ファイル（{"path", "reason"}）

    def add_unreadable(self, path, error):
        entry = {"path": str(path), "reason": type(error).__name__}
        if entry not in self.unreadable_files:
            self.unreadable_files.append(entry)

    def to_output(self, limit=20):
        """結果の外枠の skipped（DES-107 §4.1）。読めなかったファイルは limit 件まで。"""
        return {"unreadable_files": self.unreadable_files[:limit],
                "unreadable_file_count": len(self.unreadable_files),
                "bad_lines": self.bad_lines,
                "unreadable_plan": self.unreadable_plan}


def _copy_fields(src, dst, names):
    for name in names:
        if name in src:
            dst[name] = src[name]


def _copy_block(block):
    """本文の 1 ブロックを写す。捨てるブロックは None を返す。"""
    if not isinstance(block, dict):
        return None
    kind = block.get("type")
    if kind == "text":
        out = {}
        _copy_fields(block, out, ("type", "text"))
        return out
    if kind == "tool_use":
        out = {}
        _copy_fields(block, out, ("type", "id", "name", "input"))
        return out
    if kind == "tool_result":
        out = {}
        _copy_fields(block, out, ("type", "tool_use_id", "is_error"))
        if "content" in block:
            out["content"] = _copy_result_content(block["content"])
        return out
    if kind == "image":
        return {"type": "image", "text": IMAGE_PLACEHOLDER}
    # thinking とそれ以外は捨てる
    return None


def _copy_result_content(content):
    """tool_result の content を写す。文字列はそのまま、配列は text だけを写し、画像は置き換える。"""
    if not isinstance(content, list):
        return content
    parts = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text" and "text" in item:
            parts.append(item["text"])
        elif item.get("type") == "image":
            parts.append(IMAGE_PLACEHOLDER)
    return "\n".join(parts)


def _copy_content(content):
    """message.content を写す。文字列はそのまま、配列はブロックごとに写す。"""
    if isinstance(content, list):
        return [b for b in (_copy_block(x) for x in content) if b is not None]
    return content


def _copy_message(src, dst, extra):
    message = src.get("message")
    if not isinstance(message, dict):
        return
    out = {}
    _copy_fields(message, out, extra)
    if "content" in message:
        out["content"] = _copy_content(message["content"])
    dst["message"] = out


def extract(raw):
    """1 つの記録から使う項目を写す。使わない種類なら None を返す。"""
    kind = raw.get("type")
    if kind == "system":
        if raw.get("subtype") != "compact_boundary":
            return None
    elif kind not in ("user", "assistant") and kind not in _METADATA_FIELDS:
        return None

    rec = {}
    _copy_fields(raw, rec, _COMMON_FIELDS)
    if kind == "user":
        _copy_fields(raw, rec, _USER_FIELDS)
        origin = raw.get("origin")
        if isinstance(origin, dict):
            copied = {}
            _copy_fields(origin, copied, _ORIGIN_FIELDS)
            rec["origin"] = copied
        result = raw.get("toolUseResult")
        if isinstance(result, dict):
            copied = {}
            _copy_fields(result, copied, _TOOL_USE_RESULT_FIELDS)
            rec["toolUseResult"] = copied
        _copy_message(raw, rec, ())
    elif kind == "assistant":
        _copy_fields(raw, rec, ("apiBlockIndex",))
        _copy_message(raw, rec, ("id",))
    elif kind == "system":
        rec["subtype"] = raw["subtype"]
        meta = raw.get("compactMetadata")
        if isinstance(meta, dict) and "trigger" in meta:
            rec["compactMetadata"] = {"trigger": meta["trigger"]}
    else:
        _copy_fields(raw, rec, _METADATA_FIELDS[kind])
    return rec


def read_records(path, skipped):
    """会話ログを 1 行ずつ読み、写した記録を順に返す（ジェネレーター）。

    開けない・読めないファイルは、空の並びとして扱い skipped に加える。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    skipped.bad_lines += 1
                    continue
                if not isinstance(raw, dict):
                    skipped.bad_lines += 1
                    continue
                rec = extract(raw)
                if rec is None:
                    skipped.discarded_records += 1
                    continue
                yield rec
    except OSError as error:
        skipped.add_unreadable(path, error)


def _read_json_object(path, skipped):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
    except OSError as error:
        skipped.add_unreadable(path, error)
        return None
    except ValueError:
        skipped.bad_lines += 1
        return None
    if not isinstance(data, dict):
        skipped.bad_lines += 1
        return None
    return data


def read_subagent_meta(path, skipped):
    """Subagent のメタデータ（agent-<ID>.meta.json）を読み、使う項目だけを返す。無ければ None。"""
    data = _read_json_object(path, skipped)
    if data is None:
        return None
    out = {}
    _copy_fields(data, out, _META_JSON_FIELDS)
    return out


def read_custom_title(path, skipped):
    """custom-title.json の customTitle を返す。無い・読めないときは None。"""
    data = _read_json_object(path, skipped)
    if data is None:
        return None
    title = data.get("customTitle")
    return title if isinstance(title, str) else None
