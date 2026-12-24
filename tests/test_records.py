"""記録読取係（records.py）のテスト。DES-107 §5.3。

Created by k2moons
"""

import json
import os
import unittest

import logfixture  # noqa: F401  （scripts を import できるようにする）
from logfixture import SyntheticLog, TempDir
import records


def read_all(path):
    skipped = records.SkipReport()
    return list(records.read_records(path, skipped)), skipped


# ログ仕様 §9 の項目と、合成した秘密の値
SECRET = "SECRET-VALUE-DO-NOT-COPY"
SECRET_NAMES = ("credential", "accountUuid", "organizationUuid", "ownerAccountUuid",
                "ownerOrganizationUuid", "systemPrompt", "credential_org", "prompt_snapshot",
                "api-request", "session-owner", "bridge-session")


class TestSecretFields(unittest.TestCase):
    def test_section9_records_and_fields_are_not_copied(self):
        log = SyntheticLog()
        log.raw({"type": "api-request-route", "provider": "x", "credential": SECRET})
        log.raw({"type": "session-owner", "accountUuid": SECRET, "organizationUuid": SECRET})
        log.raw({"type": "bridge-session", "ownerAccountUuid": SECRET, "ownerOrganizationUuid": SECRET})
        log.raw({"type": "api-request", "body": SECRET})
        log.raw({"type": "api-request-blob", "hash": "h", "message": SECRET})
        log.raw({"type": "api-request-shape", "shape": SECRET})
        log.entry("attachment", attachment={"type": "credential_org", "org": SECRET})
        log.entry("attachment", attachment={"type": "prompt_snapshot", "systemPrompt": SECRET, "tools": []})
        log.user("こんにちは", promptSource="typed")
        with TempDir() as d:
            recs, skipped = read_all(log.write(os.path.join(d, "s.jsonl")))
        dumped = json.dumps(recs, ensure_ascii=False)
        self.assertNotIn(SECRET, dumped)
        for name in SECRET_NAMES:
            self.assertNotIn('"%s"' % name, dumped)
        self.assertEqual([r["type"] for r in recs], ["user"])
        self.assertEqual(skipped.discarded_records, 8)


class TestSkipping(unittest.TestCase):
    def test_bad_lines_unknown_types_and_fields(self):
        log = SyntheticLog()
        log.user("最初", promptSource="typed")
        log.text_line("{これは JSON ではない")
        log.text_line("[1, 2, 3]")
        log.text_line("")
        log.raw({"type": "future-new-type", "x": 1})
        log.user("二番目", promptSource="typed", unknownField="捨てる")
        log.text_line('{"type": "user", "message": {"content": "書きかけ')  # 実行中の末尾
        with TempDir() as d:
            recs, skipped = read_all(log.write(os.path.join(d, "s.jsonl")))
        self.assertEqual([r["message"]["content"] for r in recs], ["最初", "二番目"])
        self.assertNotIn("unknownField", recs[1])
        # 使う種類の印を含む行だけを JSON として読むので、読めない行に数えるのは書きかけの行だけ（DES-107 §5.3）
        self.assertEqual(skipped.bad_lines, 1)
        self.assertEqual(skipped.discarded_records, 3)

    def test_lines_without_kept_type_are_not_parsed(self):
        # 使う種類の印を含まない行は、壊れていても JSON として読まず、捨てた記録に数える
        log = SyntheticLog()
        log.raw({"type": "attachment", "attachment": {"type": "user", "text": "入れ子"}})
        log.raw({"type": "attachment", "x": 1})
        log.user("本文", promptSource="typed")
        with TempDir() as d:
            recs, skipped = read_all(log.write(os.path.join(d, "s.jsonl")))
        self.assertEqual([r["type"] for r in recs], ["user"])
        self.assertEqual(skipped.bad_lines, 0)
        self.assertEqual(skipped.discarded_records, 2)

    def test_non_ascii_escaped_lines_are_read(self):
        # 非 ASCII を \\uXXXX でエスケープした行も、そのまま読める
        log = SyntheticLog()
        log.text_line(json.dumps({"type": "user", "uuid": "u1", "promptSource": "typed",
                                  "message": {"role": "user", "content": "日本語の本文"}}))
        with TempDir() as d:
            path = log.write(os.path.join(d, "s.jsonl"))
            with open(path, "rb") as fh:
                self.assertIn(b"\\u", fh.read())
            recs, _ = read_all(path)
        self.assertEqual(recs[0]["message"]["content"], "日本語の本文")

    def test_unreadable_file_returns_empty(self):
        skipped = records.SkipReport()
        recs = list(records.read_records("/nonexistent/dir/s.jsonl", skipped))
        self.assertEqual(recs, [])
        self.assertEqual(len(skipped.unreadable_files), 1)
        self.assertEqual(skipped.unreadable_files[0]["reason"], "FileNotFoundError")


COMMON = {"type", "uuid", "parentUuid", "timestamp", "sessionId", "isSidechain", "agentId", "cwd", "slug"}


class TestCopiedFields(unittest.TestCase):
    def _one(self, obj):
        log = SyntheticLog()
        log.raw(obj)
        with TempDir() as d:
            recs, _ = read_all(log.write(os.path.join(d, "s.jsonl")))
        self.assertEqual(len(recs), 1)
        return recs[0]

    def _common(self, type_):
        return {"type": type_, "uuid": "u", "parentUuid": None, "timestamp": "t", "sessionId": "s",
                "isSidechain": False, "agentId": "a", "cwd": "/w", "slug": "plan-x",
                "version": "2.1.0", "gitBranch": "main", "entrypoint": "cli", "userType": "external"}

    def test_user(self):
        obj = self._common("user")
        obj.update({"isMeta": True, "isCompactSummary": False, "promptSource": "typed", "turnOrigin": "human",
                    "toolDenialKind": "user-rejected", "sourceToolAssistantUUID": "sa",
                    "origin": {"kind": "peer", "handback": True, "body": "報告の本文", "handbackReportText": "報告",
                               "from": "agent-1"},
                    "toolUseResult": {"type": "create", "filePath": "/w/a.py", "structuredPatch": [],
                                      "agentId": "ag", "content": "全文", "originalFile": "旧"},
                    "permissionMode": "auto", "promptId": "p",
                    "message": {"role": "user", "content": "本文"}})
        rec = self._one(obj)
        expected = COMMON | {"isMeta", "isCompactSummary", "promptSource", "turnOrigin", "toolDenialKind",
                             "sourceToolAssistantUUID", "origin", "toolUseResult", "message"}
        self.assertEqual(set(rec), expected)
        # origin から写るのは kind と handback だけ
        self.assertEqual(rec["origin"], {"kind": "peer", "handback": True})
        self.assertEqual(set(rec["toolUseResult"]), {"type", "filePath", "structuredPatch", "agentId"})
        self.assertEqual(rec["message"], {"content": "本文"})

    def test_tool_use_result_string_is_not_copied(self):
        obj = self._common("user")
        obj.update({"toolUseResult": "Error: failed",
                    "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "e",
                                             "is_error": True}]}})
        rec = self._one(obj)
        self.assertNotIn("toolUseResult", rec)

    def test_assistant(self):
        obj = self._common("assistant")
        obj.update({"requestId": "r", "apiBlockIndex": 0, "attributionSkill": "x",
                    "message": {"id": "msg_1", "role": "assistant", "model": "m", "usage": {},
                                "content": [{"type": "text", "text": "応答"}]}})
        rec = self._one(obj)
        self.assertEqual(set(rec), COMMON | {"apiBlockIndex", "message"})
        self.assertEqual(rec["message"], {"id": "msg_1", "content": [{"type": "text", "text": "応答"}]})

    def test_system_compact_boundary_only(self):
        obj = self._common("system")
        obj.update({"subtype": "compact_boundary", "content": "c", "logicalParentUuid": "l",
                    "compactMetadata": {"trigger": "auto", "preTokens": 1}})
        rec = self._one(obj)
        self.assertEqual(set(rec), COMMON | {"subtype", "compactMetadata"})
        self.assertEqual(rec["compactMetadata"], {"trigger": "auto"})
        log = SyntheticLog()
        log.raw(dict(self._common("system"), subtype="turn_duration", durationMs=1))
        with TempDir() as d:
            recs, skipped = read_all(log.write(os.path.join(d, "s.jsonl")))
        self.assertEqual(recs, [])
        self.assertEqual(skipped.discarded_records, 1)

    def test_metadata_types(self):
        cases = {
            "custom-title": ({"customTitle": "題"}, {"customTitle"}),
            "ai-title": ({"aiTitle": "題"}, {"aiTitle"}),
            "pr-link": ({"prNumber": 1, "prUrl": "u", "prRepository": "r", "extra": 1},
                        {"prNumber", "prUrl", "prRepository"}),
            "continued-in": ({"continuedInSessionId": "x", "timestamp": "t"}, {"continuedInSessionId"}),
        }
        for type_, (fields, names) in cases.items():
            with self.subTest(type_=type_):
                obj = {"type": type_, "sessionId": "s", "leafUuid": "l"}
                obj.update(fields)
                rec = self._one(obj)
                self.assertEqual(set(rec) - {"type", "sessionId", "timestamp"}, names)

    def test_content_blocks(self):
        obj = self._common("assistant")
        obj["message"] = {"id": "m", "content": [
            {"type": "thinking", "thinking": "考え", "signature": "sig"},
            {"type": "text", "text": "応答", "citations": []},
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/a"}, "caller": {}},
            "文字列のブロック",
        ]}
        rec = self._one(obj)
        self.assertEqual(rec["message"]["content"], [
            {"type": "text", "text": "応答"},
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/a"}},
        ])
        obj = self._common("user")
        obj["message"] = {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "is_error": False,
             "content": [{"type": "text", "text": "一行目"}, {"type": "image", "source": {"data": "BASE64"}},
                         {"type": "text", "text": "二行目"}]},
            {"type": "image", "source": {"data": "BASE64"}},
        ]}
        rec = self._one(obj)
        self.assertEqual(rec["message"]["content"], [
            {"type": "tool_result", "tool_use_id": "t1", "is_error": False,
             "content": "一行目\n[画像]\n二行目"},
            {"type": "image", "text": "[画像]"},
        ])
        self.assertNotIn("BASE64", json.dumps(rec))


class TestSideFiles(unittest.TestCase):
    def test_meta_and_custom_title(self):
        with TempDir() as d:
            meta = os.path.join(d, "agent-x.meta.json")
            with open(meta, "w", encoding="utf-8") as fh:
                json.dump({"agentType": "Explore", "description": "調べる", "toolUseId": "toolu_1",
                           "parentAgentId": "p", "model": "m", "worktreePath": "/w"}, fh)
            title = os.path.join(d, "custom-title.json")
            with open(title, "w", encoding="utf-8") as fh:
                json.dump({"customTitle": "題名", "by": "user", "at": "t"}, fh)
            skipped = records.SkipReport()
            self.assertEqual(records.read_subagent_meta(meta, skipped),
                             {"agentType": "Explore", "description": "調べる", "toolUseId": "toolu_1",
                              "parentAgentId": "p"})
            self.assertEqual(records.read_custom_title(title, skipped), "題名")
            self.assertIsNone(records.read_subagent_meta(os.path.join(d, "none.meta.json"), skipped))
            self.assertEqual(len(skipped.unreadable_files), 1)


if __name__ == "__main__":
    unittest.main()
