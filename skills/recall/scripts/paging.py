"""結果分量係（DES-107 §8、DES-106 M-23・M-24）。

長い値を省略し、結果を JSON 全体で 20,000 字以内のページに切り出し、続きの指定を作って検証する。

Created by k2moons
"""

import base64
import copy
import hashlib
import json

from locations import UsageError

# 1 回の出力の上限（JSON 全体の字数）
OUTPUT_LIMIT = 20000
# 長い値の上限（--full で省略しない）
RESULT_LIMIT = 2000
INPUT_LIMIT = 2000
DIFF_LIMIT = 4000
# 続きの指定のために残しておく字数
CURSOR_RESERVE = 800
# 値を分けて返すとき、1 ページに 1 つずつ返す長い値とみなす字数
LARGE_VALUE = 1000
# 分けて返す値のうち、このページで返さないものの置き換え
WITHHELD = "[続きのページで返す]"
CURSOR_VERSION = 1


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def omit(text, limit, full):
    """長い文字列を冒頭 limit 字に省略する。(値, 省略したか)。"""
    if full or not isinstance(text, str) or len(text) <= limit:
        return text, False
    return text[:limit] + "…（全体 %d 字。--full で全体を得る）" % len(text), True


def condition_hash(function, conditions, full):
    payload = dumps({"f": function, "c": conditions, "full": bool(full)})
    payload = json.dumps(json.loads(payload), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def encode_cursor(data):
    return base64.urlsafe_b64encode(dumps(data).encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(text, function, h):
    """続きの指定を読んで確かめる。読めない・版違い・条件違い・機能違いは UsageError（§8.3 の 1・2）。"""
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise UsageError("bad_cursor", "続きの指定を読めません")
    if not isinstance(data, dict) or data.get("v") != CURSOR_VERSION:
        raise UsageError("bad_cursor", "続きの指定の版が違います")
    if data.get("f") != function or data.get("h") != h:
        raise UsageError("cursor_mismatch", "続きの指定は別の条件の結果のものです。同じ機能と条件で指定してください")
    return data


# --- 入れ子の値をパスで扱う ---
def _get(obj, path):
    for key in path:
        obj = obj[key]
    return obj


def _set(obj, path, value):
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value


def _delete(obj, path):
    try:
        parent = _get(obj, path[:-1])
        if isinstance(parent, dict):
            parent.pop(path[-1], None)
    except (KeyError, IndexError, TypeError):
        pass


def _string_paths(obj, prefix=()):
    """文字列の値のパスと長さ（JSON にした長さ）を返す。"""
    found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(_string_paths(value, prefix + (key,)))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            found.extend(_string_paths(value, prefix + (index,)))
    elif isinstance(obj, str):
        found.append((prefix, len(dumps(obj))))
    return found


def _path_name(path):
    return ".".join(str(k) for k in path)


def _path_from_name(obj, name):
    path = []
    current = obj
    for part in name.split("."):
        key = int(part) if isinstance(current, list) else part
        path.append(key)
        current = current[key]
    return tuple(path)


def _large_paths(obj):
    """分けて返す長い値のパス（パスの順）。"""
    return sorted((p for p, n in _string_paths(obj) if n > LARGE_VALUE), key=_path_name)


def _fit(remaining, budget):
    """remaining の先頭のうち、JSON にして budget 字に収まる最長の字数。最低 1 字。"""
    if len(dumps(remaining)) <= budget:
        return len(remaining)
    low, high = 1, len(remaining)
    while low < high:
        mid = (low + high + 1) // 2
        if len(dumps(remaining[:mid])) <= budget:
            low = mid
        else:
            high = mid - 1
    return low


def _chunk(original, field_name, offset, budget, wrap):
    """original の長い値 field_name を offset から切り、budget に収まる 1 ページ分を作る。

    wrap(obj) は、その値を入れた全体（外枠か項目）の字数を測るための入れ物を返す。
    返り値: (切った後のオブジェクト, 次の位置（返し終えたら None）, 次の値の名前)
    """
    larges = [_path_name(p) for p in _large_paths(original)]
    if field_name not in larges:
        larges.append(field_name)
        larges.sort()
    obj = copy.deepcopy(original)
    path = _path_from_name(obj, field_name)
    for other in larges:
        if other != field_name:
            _set(obj, _path_from_name(obj, other), WITHHELD)
    full_value = _get(original, path)
    remaining = full_value[offset:]
    _set(obj, path, "")
    obj["part"] = {"field": field_name, "offset": offset, "length": len(remaining), "total": len(full_value)}
    overhead = len(dumps(wrap(obj))) - len(dumps(""))
    n = _fit(remaining, budget - overhead)
    _set(obj, path, remaining[:n])
    obj["part"]["length"] = n
    if offset + n < len(full_value):
        return obj, offset + n, field_name
    following = [name for name in larges if name > field_name]
    if following:
        return obj, 0, following[0]
    return obj, None, None


def paginate(frame, items, item_ids, cursor, function, h, t=None, first_page_only=(), omitted_counts=None):
    """結果の全体から 1 ページを切り出す（§8.1・§8.3）。

    frame は外枠（items と next_cursor を除く）。返り値は出力する外枠の dict。
    続きの指定の項目が見つからないときは status を cursor_stale にする。
    """
    start, frame_part, item_part = 0, None, None
    previous_id = None
    if cursor is not None:
        previous_id = cursor.get("a")
        if previous_id is not None:
            if previous_id not in item_ids:
                return _stale(frame)
            start = item_ids.index(previous_id) + 1
        part = cursor.get("p")
        if part:
            if part.get("i") is None:
                frame_part = (part["f"], part["o"])
            else:
                if start >= len(item_ids) or item_ids[start] != part.get("i"):
                    return _stale(frame)
                item_part = (part["f"], part["o"])
    out = copy.deepcopy(frame)
    if cursor is not None:
        for path in first_page_only:
            if frame_part is None or _path_name(path) != frame_part[0]:
                _delete(out, path)

    def make_cursor(a, p):
        return encode_cursor({"v": CURSOR_VERSION, "f": function, "h": h, "t": t, "a": a, "p": p})

    budget = OUTPUT_LIMIT - CURSOR_RESERVE
    # 外枠の値の途中から、または外枠だけで上限を超えるとき
    probe = dict(out, items=[], next_cursor=None)
    if frame_part is not None or len(dumps(probe)) > budget:
        if frame_part is None:
            larges = _large_paths(out)
            if not larges:
                larges = [max(_string_paths(out), key=lambda x: x[1])[0]]
            frame_part = (_path_name(larges[0]), 0)
        chunked, next_offset, next_field = _chunk(out, frame_part[0], frame_part[1], budget,
                                                  lambda o: dict(o, items=[], next_cursor=None))
        if next_offset is not None:
            chunked["items"] = []
            chunked["next_cursor"] = make_cursor(previous_id, {"i": None, "f": next_field, "o": next_offset})
            chunked["omitted_fields"] = 0
            return chunked
        out = chunked  # 外枠の値を返し終えた。残りの字数で項目に進む
    page_items, omitted = [], 0
    used = len(dumps(dict(out, items=[], next_cursor=None)))
    index = start
    while index < len(items):
        item = items[index]
        if item_part is not None and index == start:
            chunked, next_offset, next_field = _chunk(
                item, item_part[0], item_part[1], budget - used - 1, lambda o: o)
            page_items.append(chunked)
            used += len(dumps(chunked)) + 1
            if next_offset is not None:
                return _finish(out, page_items, omitted,
                               make_cursor(previous_id, {"i": item_ids[index], "f": next_field, "o": next_offset}))
            previous_id = item_ids[index]
            index += 1
            continue
        size = len(dumps(item)) + (1 if page_items else 0)
        if used + size <= budget:
            page_items.append(item)
            used += size
            if omitted_counts:
                omitted += omitted_counts[index]
            previous_id = item_ids[index]
            index += 1
            continue
        if page_items:
            break
        # 最初の項目だけで上限を超える: 最も長い値を分けて返す（§8.1 の 4）
        larges = _large_paths(item) or [max(_string_paths(item), key=lambda x: x[1])[0]]
        chunked, next_offset, next_field = _chunk(item, _path_name(larges[0]), 0, budget - used, lambda o: o)
        if omitted_counts:
            omitted += omitted_counts[index]
        page_items.append(chunked)
        if next_offset is not None:
            return _finish(out, page_items, omitted,
                           make_cursor(previous_id, {"i": item_ids[index], "f": next_field, "o": next_offset}))
        previous_id = item_ids[index]
        index += 1
        break
    next_cursor = make_cursor(previous_id, None) if index < len(items) else None
    return _finish(out, page_items, omitted, next_cursor)


def _finish(out, page_items, omitted, next_cursor):
    out["items"] = page_items
    out["next_cursor"] = next_cursor
    out["omitted_fields"] = omitted
    return out


def _stale(frame):
    out = copy.deepcopy(frame)
    out["status"] = "cursor_stale"
    out.setdefault("notes", []).append("続きの指定が今の記録と合いません。最初から求め直してください")
    return _finish(out, [], 0, None)
