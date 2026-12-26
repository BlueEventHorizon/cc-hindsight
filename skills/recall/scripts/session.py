"""セッション構築係（DES-107 §6.2〜§6.5、DES-106 M-11・M-12）。

1 つのセッションのファイルを読み、起点区切りの作業区間に分け、ツール呼び出し記録を対応づけて
却下・実行エラーを見分け、Subagent ログを起動した作業区間に属させ、メタデータの最新の値を取る。
セッションは 1 つずつ組み立て、呼び出し元が使い終えたら捨てる。

Created by k2moons
"""

import datetime
import os
import re

import records
import starts

# ツール呼び出し却下記録の理由の名前（DES-107 §6.3、用語集）
DENIAL_REASONS = {
    "permission-rule": "権限ルールによる拒否",
    "user-rejected": "人による拒否",
    "automode-blocked": "自動モードによる遮断",
    "automode-unavailable": "自動モードが使えない",
    "interrupted": "中断",
    "cancelled": "取り消し",
}

# 会話系の記録の種類（記録がある期間・作業区間の対象）
CONVERSATION_TYPES = ("user", "assistant", "system", records.QUEUED)

# 作業中の発言が user の記録としても残ったとみなす日時の差（秒）
QUEUED_DUPLICATE_SECONDS = 5

TITLE_HEAD = 80

_FRACTION = re.compile(r"\.(\d+)")


def parse_ts(value):
    """ISO 8601 の日時を、時差付きの datetime にする。読めなければ None。"""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    # Python 3.9 の fromisoformat は小数部が 3 桁か 6 桁のときだけ読めるので、6 桁にそろえる
    text = _FRACTION.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def local_iso(value):
    """日時を手元の時刻の ISO 8601（時差付き、秒まで）で返す。"""
    parsed = value if isinstance(value, datetime.datetime) else parse_ts(value)
    if parsed is None:
        return None
    return parsed.astimezone().isoformat(timespec="seconds")


def blocks(rec):
    content = (rec.get("message") or {}).get("content")
    return content if isinstance(content, list) else []


def result_text(content):
    """tool_result の content を文字列にする（記録読取係が配列を文字列にしている）。"""
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    return str(content)


class ToolCall:
    """ツール呼び出し記録（tool_use と、対応する tool_result）。"""

    def __init__(self, block, rec, agent_id, block_index):
        self.id = block.get("id")
        self.name = block.get("name")
        self.input = block.get("input") if isinstance(block.get("input"), dict) else {}
        self.agent_id = agent_id
        self.use_uuid = rec.get("uuid")
        self.block_index = block_index
        self.message_id = (rec.get("message") or {}).get("id")
        self.timestamp = rec.get("timestamp")
        self.cwd = rec.get("cwd")
        self.section = None
        self.result = None  # {"text", "is_error", "denial_kind", "tool_use_result", "uuid", "timestamp", "index"}

    @property
    def status(self):
        if self.result is None:
            return "no_result"
        if self.result.get("denial_kind"):
            return "denied"
        if self.result.get("is_error"):
            return "error"
        return "ok"

    @property
    def denial_reason(self):
        kind = (self.result or {}).get("denial_kind")
        if not kind:
            return None
        return DENIAL_REASONS.get(kind, kind)

    @property
    def event_timestamp(self):
        """抽出・逆引きで使う日時。結果があれば結果の日時、無ければ呼び出しの日時。"""
        if self.result and self.result.get("timestamp"):
            return self.result["timestamp"]
        return self.timestamp


class Section:
    """起点区切りの作業区間。"""

    def __init__(self, number, start_rec=None, start_kind=None):
        self.number = number
        self.start_kind = start_kind
        self.start_uuid = start_rec.get("uuid") if start_rec else None
        raw = starts.body_text((start_rec.get("message") or {}).get("content")) if start_rec else None
        # スラッシュコマンドの実行は、タグのままでは読みにくいので「/名前 引数」の形にする（§6.1）
        found = starts.command_of(raw) if raw else None
        self.start_command = found[0] if found else None
        self.start_text = starts.command_line(raw) if raw else raw
        self.timestamp = start_rec.get("timestamp") if start_rec else None
        self.record_indexes = []   # メインセッションの記録の位置
        self.tool_calls = []       # メインセッションと、属させた Subagent ログのツール呼び出し記録
        self.subagent_ids = []     # 属させた Subagent


class Subagent:
    def __init__(self, agent_id, meta, recs):
        self.id = agent_id
        self.meta = meta or {}
        self.records = recs
        self.section = None
        self.method = None             # 帰属を決めた手順（1〜4）
        self.launch_tool_use_id = None  # 起動した Agent の tool_use.id（手順 1〜3）
        self.tool_calls = []
        self.prompt_text = None
        self.prompt_index = None
        for index, rec in enumerate(recs):
            if rec.get("type") == "user" and "toolUseResult" not in rec and not any(
                    b.get("type") == "tool_result" for b in blocks(rec) if isinstance(b, dict)):
                self.prompt_text = starts.body_text((rec.get("message") or {}).get("content"))
                self.prompt_index = index
                break
        self.first_timestamp = next((r.get("timestamp") for r in recs if r.get("timestamp")), None)

    @property
    def type(self):
        return self.meta.get("agentType")

    @property
    def description(self):
        return self.meta.get("description")

    def info(self):
        return {"id": self.id, "type": self.type, "description": self.description}


def _within(rec, cutoff):
    if cutoff is None:
        return True
    ts = parse_ts(rec.get("timestamp"))
    return ts is None or ts <= cutoff


def _drop_duplicated_queued(recs):
    """user の記録にも残った作業中の発言を除く（DES-107 §5.3）。

    本文が同じで日時が近いものだけを重複とする。compact の要約は発言を引用するだけなので照らさない。
    """
    users = {}
    for rec in recs:
        if rec.get("type") == "user" and not rec.get("isCompactSummary"):
            text = starts.body_text((rec.get("message") or {}).get("content")).strip()
            if text:
                users.setdefault(text, []).append(parse_ts(rec.get("timestamp")))

    def duplicated(rec):
        if rec.get("type") != records.QUEUED:
            return False
        moment = parse_ts(rec.get("timestamp"))
        text = starts.body_text((rec.get("message") or {}).get("content")).strip()
        return any(moment and other and abs((moment - other).total_seconds()) < QUEUED_DUPLICATE_SECONDS
                   for other in users.get(text, []))

    return [r for r in recs if not duplicated(r)]


def _collect_tool_calls(recs, agent_id):
    """記録の並びから tool_use を対応づけ、結果を付ける（§6.3）。出現の順に返す。"""
    calls = []
    by_id = {}
    for index, rec in enumerate(recs):
        if rec.get("type") == "assistant":
            for block_index, block in enumerate(blocks(rec)):
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    call = ToolCall(block, rec, agent_id, block_index)
                    call.record_index = index
                    calls.append(call)
                    if call.id:
                        by_id[call.id] = call
        elif rec.get("type") == "user":
            for block in blocks(rec):
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                call = by_id.get(block.get("tool_use_id"))
                if call is None or call.result is not None:
                    continue
                call.result = {
                    "text": result_text(block.get("content")),
                    "is_error": bool(block.get("is_error")),
                    "denial_kind": rec.get("toolDenialKind"),
                    "tool_use_result": rec.get("toolUseResult"),
                    "uuid": rec.get("uuid"),
                    "timestamp": rec.get("timestamp"),
                    "index": index,
                }
    return calls


class Session:
    """組み立てたセッション。"""

    def __init__(self, files, skipped, repo_key=None, cutoff=None):
        self.files = files
        self.session_id = files.session_id
        self.repo_key = repo_key
        self.notes = []
        self.records = _drop_duplicated_queued(
            [r for r in records.read_records(files.path, skipped) if _within(r, cutoff)])
        self._build_sections()
        self.tool_calls = _collect_tool_calls(self.records, None)
        for call in self.tool_calls:
            call.section = self.section_of_index(call.record_index)
            if call.section:
                self.sections[call.section - 1].tool_calls.append(call)
        self.subagents = {}
        for agent_id, info in files.subagents.items():
            meta = records.read_subagent_meta(info["meta"], skipped)
            recs = _drop_duplicated_queued(
                [r for r in records.read_records(info["path"], skipped) if _within(r, cutoff)])
            if not recs:
                continue
            self.subagents[agent_id] = Subagent(agent_id, meta, recs)
        self._attribute_subagents()
        self._metadata(skipped)

    # --- 作業区間（§6.2） ---
    def _build_sections(self):
        self.sections = []
        self._record_section = []
        current = None
        for index, rec in enumerate(self.records):
            if rec.get("type") not in CONVERSATION_TYPES:
                self._record_section.append(None)
                continue
            kind = starts.start_kind(rec) if rec.get("type") == "user" else None
            if kind is not None:
                if current is not None and current.start_uuid is None and len(self.sections) == 1:
                    # 最初の起点より前の記録だけを持つ最初の作業区間に、最初の起点を付ける（番号 1 のまま）
                    replacement = Section(1, rec, kind)
                    replacement.record_indexes = current.record_indexes
                    self.sections[0] = current = replacement
                else:
                    current = Section(len(self.sections) + 1, rec, kind)
                    self.sections.append(current)
            elif current is None:
                current = Section(1)
                self.sections.append(current)
            current.record_indexes.append(index)
            self._record_section.append(current.number)

    def section_of_index(self, index):
        return self._record_section[index] if 0 <= index < len(self._record_section) else None

    def section(self, number):
        if isinstance(number, int) and 1 <= number <= len(self.sections):
            return self.sections[number - 1]
        return None

    # --- Subagent ログの帰属（§6.4） ---
    def _attribute_subagents(self):
        main_calls = {c.id: c for c in self.tool_calls if c.id}
        by_agent_id = {}
        for call in self.tool_calls:
            result = (call.result or {}).get("tool_use_result")
            if isinstance(result, dict) and result.get("agentId"):
                by_agent_id.setdefault(result["agentId"], call)
        for sub in self.subagents.values():
            launch = sub.meta.get("toolUseId")
            if launch in main_calls:
                sub.section, sub.method, sub.launch_tool_use_id = main_calls[launch].section, 1, launch
            elif sub.id in by_agent_id:
                call = by_agent_id[sub.id]
                sub.section, sub.method, sub.launch_tool_use_id = call.section, 2, call.id
        for sub in self.subagents.values():
            self._resolve_parent(sub, set())
        by_time = 0
        # 親をたどれないもの（親が無い、または親も決まらない）を日時で決め、その子は親をたどる
        for sub in self.subagents.values():
            if sub.method is None and sub.meta.get("parentAgentId") not in self.subagents:
                sub.section, sub.method = self._section_by_time(sub.first_timestamp), 4
                by_time += 1
        for sub in self.subagents.values():
            self._resolve_parent(sub, set())
        for sub in self.subagents.values():
            if sub.method is None:
                sub.section, sub.method = self._section_by_time(sub.first_timestamp), 4
                by_time += 1
        if by_time:
            self.notes.append("Subagent ログ %d 件の帰属を、記録の日時で決めました" % by_time)
        for sub in self.subagents.values():
            sub.tool_calls = _collect_tool_calls(sub.records, sub.id)
            target = self.section(sub.section)
            for call in sub.tool_calls:
                call.section = sub.section
                if target:
                    target.tool_calls.append(call)
            if target:
                target.subagent_ids.append(sub.id)
        self.by_time_count = by_time

    def _resolve_parent(self, sub, seen):
        """親の Subagent の帰属をたどる（手順 3）。決まれば True。"""
        if sub.method is not None:
            return True
        parent = self.subagents.get(sub.meta.get("parentAgentId"))
        if parent is None or sub.id in seen:
            return False
        seen.add(sub.id)
        if self._resolve_parent(parent, seen):
            sub.section, sub.method = parent.section, 3
            sub.launch_tool_use_id = sub.meta.get("toolUseId")
            return True
        return False

    def _section_by_time(self, timestamp):
        if not self.sections:
            return None
        moment = parse_ts(timestamp)
        chosen = self.sections[0].number
        for sec in self.sections:
            started = parse_ts(sec.timestamp)
            if started is not None and moment is not None and started <= moment:
                chosen = sec.number
        return chosen

    # --- メタデータ（§6.5） ---
    def _metadata(self, skipped):
        custom_file = records.read_custom_title(self.files.custom_title_path, records.SkipReport())
        custom = ai = None
        self.prs = []
        seen_urls = set()
        self.continued_in = None
        self.compactions = []
        self.slug = None
        self.first_cwd = None
        for index, rec in enumerate(self.records):
            kind = rec.get("type")
            if self.slug is None and rec.get("slug"):
                self.slug = rec["slug"]
            if self.first_cwd is None and rec.get("cwd"):
                self.first_cwd = rec["cwd"]
            if kind == "custom-title" and isinstance(rec.get("customTitle"), str):
                custom = rec["customTitle"]
            elif kind == "ai-title" and isinstance(rec.get("aiTitle"), str):
                ai = rec["aiTitle"]
            elif kind == "pr-link":
                url = rec.get("prUrl")
                if url not in seen_urls:
                    seen_urls.add(url)
                    self.prs.append({"number": rec.get("prNumber"), "url": url, "repository": rec.get("prRepository")})
            elif kind == "continued-in" and rec.get("continuedInSessionId"):
                self.continued_in = rec["continuedInSessionId"]
            elif kind == "system" and rec.get("subtype") == "compact_boundary":
                self.compactions.append({"section": self.section_of_index(index),
                                         "trigger": (rec.get("compactMetadata") or {}).get("trigger")})
        if custom_file:
            self.title, self.title_source = custom_file, "custom"
        elif custom:
            self.title, self.title_source = custom, "custom"
        elif ai:
            self.title, self.title_source = ai, "ai"
        else:
            first = next((s for s in self.sections if s.start_kind == starts.HUMAN_PROMPT), None)
            if first and first.start_text:
                self.title, self.title_source = first.start_text[:TITLE_HEAD], "first_prompt"
            else:
                self.title, self.title_source = None, None
        stamps = []
        for recs in [self.records] + [s.records for s in self.subagents.values()]:
            for rec in recs:
                if rec.get("type") in CONVERSATION_TYPES:
                    ts = parse_ts(rec.get("timestamp"))
                    if ts is not None:
                        stamps.append(ts)
        self.first_ts = min(stamps) if stamps else None
        self.last_ts = max(stamps) if stamps else None

    def period(self):
        return {"first": local_iso(self.first_ts), "last": local_iso(self.last_ts)}

    def all_tool_calls(self):
        """メインセッションと Subagent ログのツール呼び出し記録。"""
        calls = list(self.tool_calls)
        for sub in self.subagents.values():
            calls.extend(sub.tool_calls)
        return calls

    def records_of(self, agent_id):
        if agent_id is None:
            return self.records
        return self.subagents[agent_id].records


# --- ツール呼び出し記録のファイルの扱い（DES-107 §7.5 の対象のツール） ---

# 変更のツールと、パスの項目
CHANGE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path"}
AGENT_TOOLS = ("Agent",)


def tool_path(call):
    """ツール呼び出し記録が扱うファイルの絶対パス（正規化済み）。対象のツールでなければ None。"""
    key = CHANGE_TOOLS.get(call.name) or READ_TOOLS.get(call.name)
    value = call.input.get(key) if key else None
    if not isinstance(value, str) or not value:
        return None
    if not os.path.isabs(value):
        if not call.cwd:
            return os.path.normpath(value)
        value = os.path.join(call.cwd, value)
    return os.path.normpath(value)


def display_path(path, root):
    """リポジトリ別ログのルートの下ならルートからの相対パス、それ以外は絶対パス。"""
    if root and os.path.isabs(root):
        try:
            if os.path.commonpath([path, root]) == root:
                return os.path.relpath(path, root)
        except ValueError:
            pass
    return path


def head(text, limit):
    """冒頭 limit 字。"""
    if text is None:
        return None
    return text[:limit]
