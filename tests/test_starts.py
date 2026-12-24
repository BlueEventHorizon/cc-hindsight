"""起点判定係（starts.py）のテスト。DES-107 §6.1 の表の 1〜13 行。

記録は、記録読取係が写した後の形（records.extract の出力）で作る。

Created by k2moons
"""

import unittest

import logfixture  # noqa: F401
import records
from starts import start_kind, body_text, HUMAN_PROMPT, AUTO_CONTINUATION, PEER_MESSAGE, SDK_INPUT


def user(content="依頼", **fields):
    raw = {"type": "user", "uuid": "u", "sessionId": "s", "isSidechain": False,
           "message": {"role": "user", "content": content}}
    raw.update(fields)
    # 記録読取係を通した形で判定する（写らない項目に頼っていないことも確かめる）
    return records.extract(raw)


class TestStartTable(unittest.TestCase):
    def test_rows(self):
        cases = [
            # 1
            ("1 分岐会話", user(isSidechain=True, promptSource="typed"), None),
            ("1 compact の要約", user("要約", isCompactSummary=True), None),
            ("1 toolUseResult", user("x", toolUseResult={"type": "text"}), None),
            ("1 tool_result", user([{"type": "tool_result", "tool_use_id": "t", "content": "r"}]), None),
            # 2
            ("2 コマンドの出力", user("<local-command-stdout>出力</local-command-stdout>"), None),
            # 3
            ("3 コマンドの実行", user("<command-name>/foo</command-name>"), HUMAN_PROMPT),
            ("3 コマンドの実行（message）", user("<command-message>foo</command-message>", isMeta=True),
             HUMAN_PROMPT),
            # 4
            ("4 中断の通知", user("[Request interrupted by user]", interruptedMessageId="m"), None),
            ("4 中断の通知（配列）", user([{"type": "text", "text": "[Request interrupted by user for tool use]"}]),
             None),
            # 5
            ("5 タスク完了の通知", user("<task-notification>", promptSource="system",
                                     origin={"kind": "task-notification"}), None),
            ("5 タスク完了の通知（turnOrigin）", user("done", turnOrigin="task_notification"), None),
            # 6
            ("6 Subagent の報告", user("報告", isMeta=True, turnOrigin="peer",
                                    origin={"kind": "peer", "handback": True, "body": "b"}), None),
            # 7
            ("7 自動継続", user("続き", isMeta=True, origin={"kind": "auto-continuation"}), AUTO_CONTINUATION),
            ("7 自動継続（turnOrigin）", user("続き", turnOrigin="auto_continuation"), AUTO_CONTINUATION),
            # 8
            ("8 他のエージェント", user("こんにちは", isMeta=True, origin={"kind": "peer"}), PEER_MESSAGE),
            ("8 他のエージェント（turnOrigin のみ）", user("x", turnOrigin="peer"), PEER_MESSAGE),
            # 9
            ("9 isMeta", user("差し込み", isMeta=True), None),
            ("9 promptSource system", user("差し込み", promptSource="system"), None),
            # 10
            ("10 origin human", user("依頼", origin={"kind": "human"}), HUMAN_PROMPT),
            ("10 turnOrigin human", user("依頼", turnOrigin="human"), HUMAN_PROMPT),
            ("10 typed", user("依頼", promptSource="typed"), HUMAN_PROMPT),
            ("10 queued", user("依頼", promptSource="queued"), HUMAN_PROMPT),
            ("10 suggestion_accepted", user("依頼", promptSource="suggestion_accepted"), HUMAN_PROMPT),
            # 11
            ("11 sdk", user("入力", promptSource="sdk"), SDK_INPUT),
            ("11 sdk（turnOrigin）", user("入力", turnOrigin="sdk"), SDK_INPUT),
            # 12
            ("12 coordinator", user("x", origin={"kind": "coordinator"}), "coordinator"),
            ("12 知らない turnOrigin", user("x", turnOrigin="future_kind"), "future_kind"),
            # 13
            ("13 項目なし", user("古い版の依頼"), HUMAN_PROMPT),
        ]
        for name, rec, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(start_kind(rec), expected)

    def test_order_specific(self):
        # 中断の通知・タスク完了の通知・Subagent の報告は起点でない
        self.assertIsNone(start_kind(user("[Request interrupted by user]")))
        self.assertIsNone(start_kind(user("x", promptSource="system", origin={"kind": "task-notification"})))
        self.assertIsNone(start_kind(user("x", isMeta=True, origin={"kind": "peer", "handback": True})))
        # handback を持たない peer と自動継続は、isMeta が真でも起点になる
        self.assertEqual(start_kind(user("x", isMeta=True, origin={"kind": "peer"})), PEER_MESSAGE)
        self.assertEqual(start_kind(user("x", isMeta=True, turnOrigin="auto_continuation")), AUTO_CONTINUATION)
        # isMeta が真で origin.kind が human なら起点でない（9 が 10 より先）
        self.assertIsNone(start_kind(user("x", isMeta=True, origin={"kind": "human"})))

    def test_non_user_and_missing_fields(self):
        self.assertIsNone(start_kind({"type": "assistant", "message": {"content": []}}))
        self.assertEqual(start_kind({"type": "user"}), HUMAN_PROMPT)

    def test_command_of(self):
        from starts import command_of, command_line
        self.assertEqual(command_of("<command-name>/a</command-name><command-message>a</command-message>"
                                    "<command-args>x y</command-args>"), ("/a", "x y"))
        self.assertEqual(command_line("<command-message>a</command-message>\n<command-name>/a</command-name>"), "/a")
        # タグの外に文があるとき・名前が無いとき・コマンドでないときは、形を変えない
        self.assertIsNone(command_of("<command-name>/a</command-name> 続きの文"))
        self.assertIsNone(command_of("<command-message>a</command-message>"))
        self.assertEqual(command_line("ふつうの依頼"), "ふつうの依頼")

    def test_body_text(self):
        self.assertEqual(body_text("abc"), "abc")
        self.assertEqual(body_text([{"type": "text", "text": "a"}, {"type": "image", "text": "[画像]"},
                                    {"type": "text", "text": "b"}]), "ab")
        self.assertEqual(body_text(None), "")


if __name__ == "__main__":
    unittest.main()
