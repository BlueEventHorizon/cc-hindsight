"""セッション構築係（session.py）のテスト。DES-107 §6.2〜§6.5。

Created by k2moons
"""

import json
import os
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir
import locations
import records
from session import Session
import starts


def build(cfg, log, dir_name="p"):
    cfg.add_session(dir_name, log)
    files = locations.SessionFiles(os.path.join(cfg.projects, dir_name), log.session_id)
    return Session(files, records.SkipReport())


class TestSections(unittest.TestCase):
    def test_numbers_stay_after_append(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog()
            log.assistant_text("起点より前の応答")
            log.user("一つ目", promptSource="typed")
            log.assistant_text("応答")
            log.user("二つ目", promptSource="typed")
            first = build(cfg, log)
            before = [(s.number, s.start_uuid, s.start_kind) for s in first.sections]
            log.assistant_text("追記された応答")
            log.user("三つ目", promptSource="typed")
            second = build(cfg, log)
        self.assertEqual(len(before), 2)
        self.assertEqual([(s.number, s.start_uuid, s.start_kind) for s in second.sections][:2], before)
        self.assertEqual(len(second.sections), 3)
        # 最初の起点より前の記録は作業区間 1 に入る
        self.assertEqual(first.sections[0].record_indexes[0], 0)

    def test_no_start_makes_one_section(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog()
            log.user("差し込み", isMeta=True)
            log.assistant_text("応答")
            sess = build(cfg, log)
        self.assertEqual(len(sess.sections), 1)
        self.assertIsNone(sess.sections[0].start_kind)

    def test_records_before_compact_are_included(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog()
            log.user("compact 前の依頼", promptSource="typed")
            log.assistant_text("compact 前の応答")
            log.entry("system", subtype="compact_boundary", compactMetadata={"trigger": "auto"})
            log.user("要約", isCompactSummary=True)
            log.user("compact 後の依頼", promptSource="typed")
            sess = build(cfg, log)
        self.assertEqual([s.start_text for s in sess.sections], ["compact 前の依頼", "compact 後の依頼"])
        self.assertEqual(len(sess.sections[0].record_indexes), 4)
        self.assertEqual(sess.compactions, [{"section": 1, "trigger": "auto"}])


class TestToolCalls(unittest.TestCase):
    def test_classification(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog()
            log.user("依頼", promptSource="typed")
            ids = {}
            for kind in ["permission-rule", "user-rejected", "automode-blocked", "automode-unavailable",
                         "interrupted", "cancelled", "future-kind"]:
                ids[kind] = log.tool_use("Bash", {"command": "ls"})
                log.tool_result(ids[kind], "拒否", is_error=True, toolDenialKind=kind)
            ids["error"] = log.tool_use("Bash", {"command": "false"})
            log.tool_result(ids["error"], "Exit code 1", is_error=True)
            ids["ok"] = log.tool_use("Read", {"file_path": "/a"})
            log.tool_result(ids["ok"], "内容")
            ids["none"] = log.tool_use("Bash", {"command": "sleep"})
            sess = build(cfg, log)
        calls = {c.id: c for c in sess.tool_calls}
        expected = {"permission-rule": "権限ルールによる拒否", "user-rejected": "人による拒否",
                    "automode-blocked": "自動モードによる遮断", "automode-unavailable": "自動モードが使えない",
                    "interrupted": "中断", "cancelled": "取り消し", "future-kind": "future-kind"}
        for kind, name in expected.items():
            self.assertEqual(calls[ids[kind]].status, "denied")
            self.assertEqual(calls[ids[kind]].denial_reason, name)
        self.assertEqual(calls[ids["error"]].status, "error")
        self.assertIsNone(calls[ids["error"]].denial_reason)
        self.assertEqual(calls[ids["ok"]].status, "ok")
        self.assertEqual(calls[ids["none"]].status, "no_result")
        self.assertEqual({c.section for c in sess.tool_calls}, {1})


class TestSubagentAttribution(unittest.TestCase):
    def test_four_methods(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(start="2026-12-01T10:00:00.000Z")
            log.user("一", promptSource="typed")                       # 作業区間 1
            t1 = log.tool_use("Agent", {"subagent_type": "Explore", "description": "手順1"})
            log.tool_result(t1, "done")
            log.user("二", promptSource="typed")                       # 作業区間 2
            t2 = log.tool_use("Agent", {"subagent_type": "Plan", "description": "手順2"})
            log.tool_result(t2, "done", tool_use_result={"agentId": "a2", "status": "completed"})
            log.user("三", promptSource="typed")                       # 作業区間 3
            sid = log.session_id
            sub1 = SyntheticLog(session_id=sid, start="2026-12-01T10:00:00.000Z")
            sub1.user("指示")
            cfg.add_subagent("p", sid, "a1", sub1, meta={"agentType": "Explore", "toolUseId": t1})
            sub2 = SyntheticLog(session_id=sid, start="2026-12-01T10:00:00.000Z")
            sub2.user("指示")
            cfg.add_subagent("p", sid, "a2", sub2)  # メタデータ無し → toolUseResult.agentId
            sub3 = SyntheticLog(session_id=sid)
            sub3.user("指示")
            cfg.add_subagent("p", sid, "a3", sub3,
                             meta={"agentType": "x", "parentAgentId": "a1", "toolUseId": "toolu_nested"})
            late = SyntheticLog(session_id=sid, start="2026-12-01T10:00:00.000Z")
            late._clock = 50  # 作業区間 3 の起点より後の日時
            late.user("指示")
            cfg.add_subagent("p", sid, "a4", late, meta={"agentType": "y"})
            sess = build(cfg, log)
        subs = sess.subagents
        self.assertEqual((subs["a1"].method, subs["a1"].section, subs["a1"].launch_tool_use_id), (1, 1, t1))
        self.assertEqual((subs["a2"].method, subs["a2"].section, subs["a2"].launch_tool_use_id), (2, 2, t2))
        self.assertEqual((subs["a3"].method, subs["a3"].section), (3, 1))
        self.assertEqual((subs["a4"].method, subs["a4"].section), (4, 3))
        self.assertEqual(sess.by_time_count, 1)
        self.assertEqual(len(sess.notes), 1)
        self.assertEqual(subs["a2"].prompt_text, "指示")
        self.assertEqual(sess.sections[0].subagent_ids, ["a1", "a3"])


class TestTitle(unittest.TestCase):
    def _session(self, cfg, extra, title_file=None):
        log = SyntheticLog()
        log.user("最初の人手入力プロンプト" + "あ" * 100, promptSource="typed")
        for rec in extra:
            log.raw(dict(rec, sessionId=log.session_id))
        if title_file:
            path = os.path.join(cfg.project_dir("p"), log.session_id)
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, "custom-title.json"), "w", encoding="utf-8") as fh:
                json.dump({"customTitle": title_file}, fh, ensure_ascii=False)
        return build(cfg, log)

    def test_priority(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            recs = [{"type": "ai-title", "aiTitle": "AI1"}, {"type": "custom-title", "customTitle": "C1"},
                    {"type": "ai-title", "aiTitle": "AI2"}, {"type": "custom-title", "customTitle": "C2"}]
            s1 = self._session(cfg, recs, title_file="ファイル")
            s2 = self._session(cfg, recs)
            s3 = self._session(cfg, recs[:1] + recs[2:3])
            s4 = self._session(cfg, [])
        self.assertEqual((s1.title, s1.title_source), ("ファイル", "custom"))
        self.assertEqual((s2.title, s2.title_source), ("C2", "custom"))
        self.assertEqual((s3.title, s3.title_source), ("AI2", "ai"))
        self.assertEqual(s4.title_source, "first_prompt")
        self.assertEqual(len(s4.title), 80)
        self.assertTrue(s4.title.startswith("最初の人手入力プロンプト"))

    def test_other_metadata(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            sess = self._session(cfg, [
                {"type": "pr-link", "prNumber": 1, "prUrl": "u1", "prRepository": "r"},
                {"type": "pr-link", "prNumber": 1, "prUrl": "u1", "prRepository": "r"},
                {"type": "pr-link", "prNumber": 2, "prUrl": "u2", "prRepository": "r"},
                {"type": "continued-in", "continuedInSessionId": "x1"},
                {"type": "continued-in", "continuedInSessionId": "x2"},
            ])
        self.assertEqual([p["number"] for p in sess.prs], [1, 2])
        self.assertEqual(sess.continued_in, "x2")
        self.assertEqual(starts.HUMAN_PROMPT, sess.sections[0].start_kind)


if __name__ == "__main__":
    unittest.main()
