"""作業区間詳細係（detail.py）のテスト。DES-107 §3.4・§4.4・§7.3。

Created by k2moons
"""

import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, run_cli, follow_pages

SID = "dddddddd-0000-0000-0000-000000000001"


def make_session(cfg):
    log = SyntheticLog(session_id=SID)
    log.user("一つ目", promptSource="typed")
    log.assistant_text("応答一")
    log.user("二つ目", promptSource="typed")
    mid = "msg_same"
    log.assistant_text("前半", message_id=mid)
    log.assistant_text("後半", message_id=mid)
    # structuredPatch がある変更
    t1 = log.tool_use("Edit", {"file_path": "/w/a.py", "old_string": "x", "new_string": "y", "replace_all": False})
    log.tool_result(t1, "ok", tool_use_result={"filePath": "/w/a.py", "structuredPatch": [
        {"oldStart": 10, "oldLines": 1, "newStart": 10, "newLines": 1, "lines": ["-x", "+y"]}]})
    # structuredPatch は無いが、前後の内容がある変更
    t2 = log.tool_use("Edit", {"file_path": "/w/b.py", "old_string": "a\nb\n", "new_string": "a\nc\n"})
    log.tool_result(t2, "ok")
    # どちらも無い変更（Write の作成）
    t3 = log.tool_use("Write", {"file_path": "/w/c.py", "content": "新しい内容"})
    log.tool_result(t3, "ok", tool_use_result={"type": "create", "filePath": "/w/c.py"})
    t4 = log.tool_use("Bash", {"command": "rm -rf /"})
    log.tool_result(t4, "拒否", is_error=True, toolDenialKind="permission-rule")
    t5 = log.tool_use("Bash", {"command": "cat big"})
    log.tool_result(t5, "長" * 5000)
    t6 = log.tool_use("Agent", {"subagent_type": "Explore", "description": "調べる", "prompt": "p"})
    log.tool_result(t6, "報告")
    log.user("三つ目", promptSource="typed")
    log.assistant_text("応答三")
    cfg.add_session("p", log)
    sub = SyntheticLog(session_id=SID)
    sub.user("Subagent への指示")
    sub.assistant_text("Subagent の応答")
    cfg.add_subagent("p", SID, "ag1", sub, meta={"agentType": "Explore", "description": "調べる", "toolUseId": t6})
    return {"t1": t1, "t2": t2, "t3": t3, "t4": t4, "t5": t5, "t6": t6}


class TestDetail(unittest.TestCase):
    def test_items_and_diffs(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            ids = make_session(cfg)
            code, _, data = run_cli("detail", SID[:8], "2")
        self.assertEqual(code, 0)
        self.assertEqual((data["session_id"], data["section"], data["section_count"]), (SID, 2, 3))
        items = data["items"]
        self.assertEqual(items[0], {"section": 2, "seq": 0, "kind": "start", "start_kind": "人手入力プロンプト", "command": None,
                                    "text": "二つ目"})
        self.assertEqual(items[1]["text"], "前半後半")
        tools = {i["tool_use_id"]: i for i in items if i["kind"] == "tool"}
        self.assertEqual(tools[ids["t1"]]["diff"], "@@ -10,1 +10,1 @@\n-x\n+y")
        self.assertEqual(tools[ids["t1"]]["input"], {"file_path": "/w/a.py", "replace_all": False})
        self.assertIn("-b", tools[ids["t2"]]["diff"])
        self.assertIn("+c", tools[ids["t2"]]["diff"])
        self.assertNotIn("old_string", tools[ids["t2"]]["input"])
        self.assertNotIn("diff", tools[ids["t3"]])
        self.assertEqual(tools[ids["t3"]]["input"]["content"], "新しい内容")
        self.assertEqual((tools[ids["t4"]]["status"], tools[ids["t4"]]["denial_reason"]),
                         ("denied", "権限ルールによる拒否"))
        self.assertEqual([i["seq"] for i in items], list(range(len(items))))
        # Subagent ログは --subagents のときだけ
        self.assertFalse(any("agent" in i for i in items))

    def test_full_and_omission(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            ids = make_session(cfg)
            _, _, short = run_cli("detail", SID[:8], "2")
            _, _, full = run_cli("detail", SID[:8], "2", "--full")
        get = lambda data: [i for i in data["items"] if i.get("tool_use_id") == ids["t5"]][0]["result"]
        self.assertEqual(short["omitted_fields"], 1)
        self.assertTrue(get(short).endswith("（全体 5000 字。--full で全体を得る）"))
        self.assertEqual(full["omitted_fields"], 0)
        self.assertEqual(get(full), "長" * 5000)

    def test_neighbors_and_subagents(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            ids = make_session(cfg)
            _, _, data = run_cli("detail", SID[:8], "2", "--neighbors", "--subagents")
        items = data["items"]
        self.assertEqual(sorted({i["section"] for i in items}), [1, 2, 3])
        self.assertEqual(data["quantity"]["sections"], 3)
        position = [n for n, i in enumerate(items) if i.get("tool_use_id") == ids["t6"]][0]
        after = items[position + 1]
        self.assertEqual((after["kind"], after["text"], after["agent"]["id"]),
                         ("subagent_prompt", "Subagent への指示", "ag1"))
        self.assertEqual(items[position + 2]["kind"], "response")

    def test_talk_only(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            make_session(cfg)
            _, _, data = run_cli("detail", SID[:8], "2", "--talk-only")
            _, _, with_sub = run_cli("detail", SID[:8], "2", "--talk-only", "--subagents")
        self.assertEqual([i["kind"] for i in data["items"]], ["start", "response"])
        self.assertEqual(data["quantity"]["items"], 2)
        self.assertEqual(data["omitted_fields"], 0)
        self.assertEqual([i["kind"] for i in with_sub["items"]],
                         ["start", "response", "subagent_prompt", "response"])

    def test_talk_only_keeps_answers(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id=SID)
            log.user("依頼", promptSource="typed")
            t = log.tool_use("AskUserQuestion", {"questions": []})
            log.tool_result(t, "案 A にする")
            log.user("compact の要約", isCompactSummary=True)
            cfg.add_session("p", log)
            _, _, data = run_cli("detail", SID[:8], "1", "--talk-only")
        self.assertEqual([i["kind"] for i in data["items"]], ["start", "tool"])
        self.assertEqual(data["items"][1]["result"], "案 A にする")

    def test_keyword(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            ids = make_session(cfg)
            log = SyntheticLog(session_id=SID)
            log.user("依頼", promptSource="typed")
            t = log.tool_use("Bash", {"command": "cat big"})
            log.tool_result(t, "x" * 3000 + " Needle-Word")
            cfg.add_session("p", log)
            _, _, data = run_cli("detail", SID[:8], "1", "--keyword", "needle-word")
            _, _, none = run_cli("detail", SID[:8], "1", "--keyword", "needle-word 依頼")
            _, _, either = run_cli("detail", SID[:8], "1", "--keyword", "needle-word 依頼", "--any-keyword")
            _, _, talk = run_cli("detail", SID[:8], "1", "--keyword", "needle-word", "--talk-only")
        self.assertTrue(ids)
        # 省略される範囲の語にも一致し、抜粋で箇所が分かる
        self.assertEqual([i["kind"] for i in data["items"]], ["tool"])
        self.assertIn("Needle-Word", data["items"][0]["excerpt"])
        self.assertEqual(data["items"][0]["seq"], 1)
        self.assertEqual(none["items"], [])
        self.assertEqual([i["kind"] for i in either["items"]], ["start", "tool"])
        self.assertEqual(talk["items"], [])

    def test_not_found(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            make_session(cfg)
            code, _, data = run_cli("detail", SID[:8], "9")
            self.assertEqual((code, data["status"]), (0, "not_found"))
            self.assertIn("起点区切りの作業区間 9 はありません（1〜3）", data["notes"])
            code, _, data = run_cli("detail", "eeeeeeee", "1")
            self.assertEqual((code, data["status"]), (0, "not_found"))

    def test_pages_cover_everything(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id=SID)
            log.user("依頼", promptSource="typed")
            for n in range(40):
                t = log.tool_use("Write", {"file_path": "/w/%d" % n, "content": "c" * 30000})
                log.tool_result(t, "r" * 3000)
            cfg.add_session("p", log)
            pages = follow_pages("detail", SID[:8], "1", "--full")
        self.assertTrue(all(len(t) <= 20000 for t, _ in pages))
        complete = [i["tool_use_id"] for _, p in pages for i in p["items"]
                    if i["kind"] == "tool" and "part" not in i]
        parted = {i["tool_use_id"] for _, p in pages for i in p["items"] if "part" in i}
        self.assertEqual(len(set(complete) | parted), 40)


if __name__ == "__main__":
    unittest.main()
