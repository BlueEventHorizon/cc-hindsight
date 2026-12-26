"""起点判定係（DES-107 §6.1、DES-106 M-10）。

メインセッションの user の記録が作業区間の起点か、起点ならその種類を判定する。
表の順に判定し、最初に当てはまったものを採る。

Created by k2moons
"""

import re

# 作業区間の起点の種類の名前（用語集 GLS-001）
HUMAN_PROMPT = "人手入力プロンプト"
AUTO_CONTINUATION = "自動継続"
PEER_MESSAGE = "他のエージェントからのメッセージ"
SDK_INPUT = "SDK からの入力"

_HUMAN_PROMPT_SOURCES = ("typed", "queued", "suggestion_accepted")
_COMMAND_TAG = re.compile(r"<(command-name|command-message|command-args)>(.*?)</\1>", re.S)


def body_text(content):
    """本文。content が文字列ならその値、配列なら text ブロックの text をつなげたもの。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content
                       if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def command_of(text):
    """スラッシュコマンドの実行の本文なら (コマンド名, 引数) を、そうでなければ None を返す（§6.1）。

    本文は command-name・command-message・command-args のタグだけでできている。
    タグの外に文があるとき・コマンド名が無いときは、形を変えずに扱うため None を返す。
    """
    stripped = (text or "").strip()
    if not (stripped.startswith("<command-name>") or stripped.startswith("<command-message>")):
        return None
    tags = {}
    for match in _COMMAND_TAG.finditer(stripped):
        tags.setdefault(match.group(1), match.group(2).strip())
    if _COMMAND_TAG.sub("", stripped).strip() or not tags.get("command-name"):
        return None
    return tags["command-name"], tags.get("command-args", "")


def command_line(text):
    """スラッシュコマンドの実行の本文を「/名前 引数」の形にする。そうでなければ本文のまま返す。"""
    found = command_of(text)
    if found is None:
        return text
    name, args = found
    return "%s %s" % (name, args) if args else name


def _has_tool_result(content):
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def queued_kind(rec):
    """作業中に入力された発言の種類。作業区間は始めない（DES-107 §6.1）。

    origin が無いものは、起点の判定の 13 と同じく人手入力プロンプトにする。
    """
    origin = rec.get("origin") if isinstance(rec.get("origin"), dict) else {}
    kind = origin.get("kind")
    if kind in (None, "human"):
        return HUMAN_PROMPT
    return PEER_MESSAGE if kind == "peer" else str(kind)


def start_kind(rec):
    """作業区間の起点なら種類の名前を、起点でなければ None を返す。"""
    if rec.get("type") != "user":
        return None
    message = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    content = message.get("content")
    origin = rec.get("origin") if isinstance(rec.get("origin"), dict) else {}
    origin_kind = origin.get("kind")
    turn_origin = rec.get("turnOrigin")
    prompt_source = rec.get("promptSource")

    # 1. 分岐会話・compact の要約・ツールの実行結果
    if rec.get("isSidechain") or rec.get("isCompactSummary") or "toolUseResult" in rec \
            or _has_tool_result(content):
        return None
    text = body_text(content).lstrip()
    # 2. スラッシュコマンドの出力
    if text.startswith("<local-command-"):
        return None
    # 3. スラッシュコマンドの実行
    if text.startswith("<command-name>") or text.startswith("<command-message>"):
        return HUMAN_PROMPT
    # 4. 中断の通知
    if text.startswith("[Request interrupted"):
        return None
    # 5. タスク完了の通知
    if origin_kind == "task-notification" or turn_origin == "task_notification":
        return None
    # 6. Subagent の報告
    if origin.get("handback"):
        return None
    # 7. 自動継続
    if origin_kind == "auto-continuation" or turn_origin == "auto_continuation":
        return AUTO_CONTINUATION
    # 8. 他のエージェントからのメッセージ
    if origin_kind == "peer" or turn_origin == "peer":
        return PEER_MESSAGE
    # 9. システムが差し込むメッセージ
    if rec.get("isMeta") or prompt_source == "system":
        return None
    # 10. 人手入力プロンプト
    if origin_kind == "human" or turn_origin == "human" or prompt_source in _HUMAN_PROMPT_SOURCES:
        return HUMAN_PROMPT
    # 11. SDK からの入力
    if prompt_source == "sdk" or turn_origin == "sdk":
        return SDK_INPUT
    # 12. 知らない種類の起点（記録された値のまま）
    if origin_kind:
        return str(origin_kind)
    if turn_origin:
        return str(turn_origin)
    # 13. どの項目も無い
    return HUMAN_PROMPT
