"""セッション検索係（search.py）のテスト。DES-107 §3.2・§4.2・§7.1・§8.3。

Created by k2moons
"""

import os
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, run_cli, follow_pages


class InRepo:
    """作業ディレクトリを一時的に変える（今のリポジトリ別ログを決めるため）。"""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.saved = os.getcwd()
        os.chdir(self.path)

    def __exit__(self, *exc):
        os.chdir(self.saved)


def session(cwd, sid, start, prompt, response="", **extra):
    log = SyntheticLog(session_id=sid, cwd=cwd, start=start)
    log.user(prompt, promptSource="typed")
    if response:
        log.assistant_text(response)
    return log


class TestSearch(unittest.TestCase):
    def setUp(self):
        self._td = TempDir()
        self.dir = os.path.realpath(self._td.__enter__())
        self.repo = os.path.join(self.dir, "repo")
        os.makedirs(self.repo)
        self.cfg = ConfigDir(os.path.join(self.dir, "cfg")).__enter__()

    def tearDown(self):
        self.cfg.__exit__()
        self._td.__exit__()

    def search(self, *argv):
        with InRepo(self.repo):
            return run_cli("search", *argv)

    def test_words_case_title_compact_subagent(self):
        a = session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "Doc-Link を直す", "索引を作り直した")
        b = session(self.repo, "bbbbbbbb-2", "2026-12-02T10:00:00.000Z", "doc-link の話")
        b.user("別の作業区間", promptSource="typed")
        b.assistant_text("索引")  # 語が別々の作業区間にあるだけでは一致しない
        c = session(self.repo, "cccccccc-3", "2026-12-03T10:00:00.000Z", "依頼")
        c.raw({"type": "custom-title", "customTitle": "DOC-LINK 索引の整理", "sessionId": "cccccccc-3"})
        d = session(self.repo, "dddddddd-4", "2026-12-04T10:00:00.000Z", "依頼")
        d.user("compact の要約: doc-link の索引", isCompactSummary=True)
        e = session(self.repo, "eeeeeeee-5", "2026-12-05T10:00:00.000Z", "依頼")
        for log in (a, b, c, d, e):
            self.cfg.add_session("p", log)
        tid = e.tool_use("Agent", {"subagent_type": "Explore", "description": "x"})
        e.tool_result(tid, "done")
        self.cfg.add_session("p", e)
        sub = SyntheticLog(session_id="eeeeeeee-5")
        sub.user("指示")
        sub.assistant_text("doc-link の索引を調べた")
        self.cfg.add_subagent("p", "eeeeeeee-5", "s1", sub, meta={"toolUseId": tid})
        code, _, data = self.search("--keyword", "DOC-link 索引")
        self.assertEqual(code, 0)
        found = {i["session_id"]: i for i in data["items"]}
        self.assertEqual(set(found), {"aaaaaaaa-1", "cccccccc-3", "dddddddd-4", "eeeeeeee-5"})
        self.assertEqual([i["session_id"] for i in data["items"]],
                         ["eeeeeeee-5", "dddddddd-4", "cccccccc-3", "aaaaaaaa-1"])
        self.assertTrue(found["cccccccc-3"]["title_matched"])
        self.assertEqual(found["dddddddd-4"]["matched_sections"][0]["source"], "compact_summary")
        self.assertEqual(found["eeeeeeee-5"]["matched_sections"][0]["source"], "subagent")
        self.assertEqual(found["aaaaaaaa-1"]["matched_sections"][0]["source"], "prompt")
        self.assertIn("Doc-Link", found["aaaaaaaa-1"]["matched_sections"][0]["excerpt"])
        self.assertEqual(data["conditions"]["repo_log"], self.repo)

    def test_session_returns_every_matched_section(self):
        log = session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "needle の依頼")
        for n in range(200):
            log.user("needle その %d " % n + "あ" * 200, promptSource="typed")
        log.user("別の話", promptSource="typed")
        self.cfg.add_session("p", log)
        with InRepo(self.repo):
            pages = follow_pages("search", "--keyword", "needle", "--session", "aaaaaaaa")
        first = pages[0][1]
        self.assertEqual(first["quantity"], {"items": 201, "sections": 201})
        self.assertEqual(first["session"]["session_id"], "aaaaaaaa-1")
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(text) <= 20000 for text, _ in pages))
        self.assertEqual([i["section"] for _, p in pages for i in p["items"]], list(range(1, 202)))
        self.assertIn("needle", first["items"][0]["excerpt"])

    def test_session_errors(self):
        self.cfg.add_session("p", session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "依頼"))
        self.assertEqual(self.search("--session", "aaaaaaaa")[0], 2)
        self.assertEqual(self.search("--session", "aaaaaaaa", "--keyword", "x", "--all-repos")[0], 2)
        code, _, data = self.search("--session", "ffffffff", "--keyword", "x")
        self.assertEqual((code, data["status"]), (0, "not_found"))

    def test_include_tools(self):
        log = session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "依頼")
        tid = log.tool_use("Bash", {"command": "grep needle-word"})
        log.tool_result(tid, "結果")
        self.cfg.add_session("p", log)
        _, _, without = self.search("--keyword", "needle-word")
        _, _, with_tools = self.search("--keyword", "needle-word", "--include-tools")
        self.assertEqual(without["items"], [])
        self.assertEqual(with_tools["items"][0]["matched_sections"][0]["source"], "tool")

    def test_exclude_current(self):
        for sid, day in (("aaaaaaaa-1", "01"), ("bbbbbbbb-2", "02")):
            log = session(self.repo, sid, "2026-12-%sT10:00:00.000Z" % day, "needle-word の依頼")
            tid = log.tool_use("Edit", {"file_path": self.repo + "/a.py", "old_string": "a", "new_string": "b"})
            log.tool_result(tid, "ok", tool_use_result={"filePath": self.repo + "/a.py", "structuredPatch": []})
            tid = log.tool_use("Bash", {"command": "false"})
            log.tool_result(tid, "Exit code 1", is_error=True)
            self.cfg.add_session("p", log)
        saved = os.environ.get("CLAUDE_CODE_SESSION_ID")
        try:
            os.environ["CLAUDE_CODE_SESSION_ID"] = "bbbbbbbb-2"
            for argv in (("search", "--keyword", "needle-word"), ("failures",), ("file-history", "a.py")):
                with InRepo(self.repo):
                    _, _, every = run_cli(*argv)
                    _, _, data = run_cli(*argv, "--exclude-current")
                self.assertEqual({i["session_id"] for i in every["items"]}, {"aaaaaaaa-1", "bbbbbbbb-2"}, argv)
                self.assertEqual({i["session_id"] for i in data["items"]}, {"aaaaaaaa-1"}, argv)
                self.assertEqual(data["conditions"]["excluded_session"], "bbbbbbbb-2")
            del os.environ["CLAUDE_CODE_SESSION_ID"]
            _, _, data = self.search("--keyword", "needle-word", "--exclude-current")
            self.assertEqual(len(data["items"]), 2)
            self.assertIsNone(data["conditions"]["excluded_session"])
            self.assertTrue(any("CLAUDE_CODE_SESSION_ID" in n for n in data["notes"]))
        finally:
            if saved is None:
                os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            else:
                os.environ["CLAUDE_CODE_SESSION_ID"] = saved

    def test_any_keyword(self):
        a = session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "ファイルを改名した")
        b = session(self.repo, "bbbbbbbb-2", "2026-12-02T10:00:00.000Z", "Rename the module")
        c = session(self.repo, "cccccccc-3", "2026-12-03T10:00:00.000Z", "関係のない話")
        d = session(self.repo, "dddddddd-4", "2026-12-04T10:00:00.000Z", "依頼")
        d.raw({"type": "custom-title", "customTitle": "リネームの整理", "sessionId": "dddddddd-4"})
        for log in (a, b, c, d):
            self.cfg.add_session("p", log)
        _, _, both = self.search("--keyword", "改名 rename リネーム")
        self.assertEqual(both["items"], [])
        _, _, data = self.search("--keyword", "改名 rename リネーム", "--any-keyword")
        found = {i["session_id"]: i for i in data["items"]}
        self.assertEqual(set(found), {"aaaaaaaa-1", "bbbbbbbb-2", "dddddddd-4"})
        self.assertEqual(data["conditions"]["keyword_mode"], "any")
        self.assertIn("改名", found["aaaaaaaa-1"]["matched_sections"][0]["excerpt"])
        self.assertIn("Rename", found["bbbbbbbb-2"]["matched_sections"][0]["excerpt"])
        self.assertTrue(found["dddddddd-4"]["title_matched"])
        # 照らせない語（[画像] の一部）を含んでも、事前の絞り込みで一致を落とさない
        _, _, img = self.search("--keyword", "画像 改名", "--any-keyword")
        self.assertIn("aaaaaaaa-1", {i["session_id"] for i in img["items"]})

    def test_all_matched_section_numbers(self):
        log = session(self.repo, "aaaaaaaa-1", "2026-12-01T10:00:00.000Z", "依頼 0")
        for n in range(1, 9):
            log.user("依頼 %d" % n, promptSource="typed")
            log.assistant_text("needle-word を見た" if n % 2 == 0 else "別の話")
        self.cfg.add_session("p", log)
        _, _, data = self.search("--keyword", "needle-word")
        item = data["items"][0]
        # 作業区間 1 は「依頼 0」、以降 n+1 が「依頼 n」。偶数の n（2,4,6,8）が一致する
        self.assertEqual(item["matched_section_numbers"], [3, 5, 7, 9])
        self.assertEqual(item["matched_section_count"], 4)
        self.assertEqual([m["section"] for m in item["matched_sections"]], [3, 5, 7, 9])
        many = session(self.repo, "bbbbbbbb-2", "2026-12-02T10:00:00.000Z", "依頼")
        for n in range(7):
            many.user("needle-word %d" % n, promptSource="typed")
        self.cfg.add_session("p", many)
        _, _, data = self.search("--keyword", "needle-word")
        item = {i["session_id"]: i for i in data["items"]}["bbbbbbbb-2"]
        self.assertEqual(item["matched_section_numbers"], [2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(len(item["matched_sections"]), 5)

    def test_no_keyword_and_period_and_repo_scope(self):
        self.cfg.add_session("p", session(self.repo, "aaaaaaaa-1", "2026-11-01T10:00:00.000Z", "古い"))
        self.cfg.add_session("p", session(self.repo, "bbbbbbbb-2", "2026-12-10T10:00:00.000Z", "新しい"))
        other = os.path.join(self.dir, "other")
        self.cfg.add_session("q", session(other, "cccccccc-3", "2026-12-10T10:00:00.000Z", "別のリポジトリ"))
        _, _, data = self.search()
        self.assertEqual([i["session_id"] for i in data["items"]], ["bbbbbbbb-2", "aaaaaaaa-1"])
        self.assertNotIn("matched_sections", data["items"][0])
        _, _, data = self.search("--since", "2026-12-01")
        self.assertEqual([i["session_id"] for i in data["items"]], ["bbbbbbbb-2"])
        _, _, data = self.search("--all-repos")
        self.assertEqual(len(data["items"]), 3)

    def long_session(self):
        """12-01 から 12-20 まで続くセッション。作業区間 2 は、12-05 に始まって 12-10 も続く。"""
        def at(day):
            return "2026-12-%02dT12:00:00.000Z" % day

        log = SyntheticLog(session_id="aaaaaaaa-1", cwd=self.repo)
        log.user("needle-word 最初", promptSource="typed", timestamp=at(1))
        log.user("続く作業", promptSource="typed", timestamp=at(5))
        log.assistant_text("needle-word 期間前の応答", timestamp=at(5))
        log.assistant_text("needle-word 期間中の応答", timestamp=at(10))
        log.user("needle-word 後の依頼", promptSource="typed", timestamp=at(20))
        log.raw({"type": "custom-title", "customTitle": "title-word の整理", "sessionId": log.session_id})
        self.cfg.add_session("p", log)
        return log

    def test_period_narrows_records_and_sections(self):
        self.long_session()
        period = ("--since", "2026-12-09", "--until", "2026-12-11")
        _, _, data = self.search("--keyword", "needle-word", *period)
        item = data["items"][0]
        # 期間前に始まった作業区間でも、期間内の記録に一致すれば返す
        self.assertEqual(item["matched_section_numbers"], [2])
        self.assertIn("期間中の応答", item["matched_sections"][0]["excerpt"])
        self.assertEqual(data["quantity"]["sections"], 1)
        # 同じ作業区間でも、期間外の記録にしか無い語は一致しない
        _, _, data = self.search("--keyword", "期間前", *period)
        self.assertEqual(data["items"], [])
        _, _, data = self.search("--keyword", "title-word", *period)
        self.assertTrue(data["items"][0]["title_matched"])
        self.assertEqual(data["items"][0]["matched_section_numbers"], [])
        _, _, data = self.search(*period)
        self.assertEqual(data["quantity"], {"items": 1, "sections": 1})
        # キーワードが無くても、期間内の記録を持つ作業区間の番号を返す
        self.assertEqual(data["items"][0]["matched_section_numbers"], [2])
        self.assertEqual(data["items"][0]["matched_section_count"], 1)
        self.assertNotIn("matched_sections", data["items"][0])
        _, _, data = self.search()
        self.assertNotIn("matched_section_numbers", data["items"][0])

    def test_period_without_records_excludes_session(self):
        self.long_session()
        # セッションは期間をまたぐが、期間内の記録が無い
        for argv in ((), ("--keyword", "title-word")):
            _, _, data = self.search("--since", "2026-12-13", "--until", "2026-12-15", *argv)
            self.assertEqual(data["items"], [], argv)

    def test_period_applies_to_tools_answers_and_subagents(self):
        log = SyntheticLog(session_id="aaaaaaaa-1", cwd=self.repo, start="2026-12-01T12:00:00.000Z")
        log.user("依頼", promptSource="typed")
        ask = log.tool_use("AskUserQuestion", {"questions": []})
        log.tool_result(ask, "answer-word")
        agent = log.tool_use("Agent", {"subagent_type": "Explore", "description": "x"})
        log.tool_result(agent, "done")
        log.assistant_text("期間中", timestamp="2026-12-10T12:00:00.000Z")
        self.cfg.add_session("p", log)
        sub = SyntheticLog(session_id="aaaaaaaa-1", cwd=self.repo, start="2026-12-01T12:00:00.000Z")
        sub.user("sub-word の指示")
        sub.assistant_text("sub-word の応答", timestamp="2026-12-10T12:00:00.000Z")
        self.cfg.add_subagent("p", "aaaaaaaa-1", "s1", sub, meta={"toolUseId": agent})
        since = ("--since", "2026-12-09")
        for argv in (("answer-word",), ("Explore", "--include-tools"), ("sub-word の指示",)):
            _, _, every = self.search("--keyword", *argv)
            _, _, data = self.search("--keyword", *argv, *since)
            self.assertEqual(len(every["items"]), 1, argv)
            self.assertEqual(data["items"], [], argv)
        _, _, data = self.search("--keyword", "sub-word の応答", *since)
        self.assertEqual(data["items"][0]["matched_section_numbers"], [1])

    def test_cursor_ignores_later_records(self):
        logs = []
        for n in range(80):
            log = session(self.repo, "%08d-0000" % n, "2026-12-01T%02d:%02d:00.000Z" % (n // 60, n % 60),
                          "依頼 " + "あ" * 300)
            self.cfg.add_session("p", log)
            logs.append(log)
        code, _, first = self.search()
        self.assertTrue(first["next_cursor"])
        returned = [i["session_id"] for i in first["items"]]
        # まだ返していない古いセッションと、返し終えたセッションに追記する
        late = logs[0]
        late.raw({"type": "user", "uuid": "late", "timestamp": "2099-01-01T00:00:00.000Z", "sessionId": late.session_id,
                  "cwd": self.repo, "promptSource": "typed", "message": {"content": "後の依頼"}})
        self.cfg.add_session("p", late)
        done = logs[-1]
        done.raw({"type": "user", "uuid": "late2", "timestamp": "2099-01-01T00:00:00.000Z",
                  "sessionId": done.session_id, "cwd": self.repo, "promptSource": "typed",
                  "message": {"content": "後の依頼"}})
        self.cfg.add_session("p", done)
        cursor = first["next_cursor"]
        while cursor:
            code, _, page = self.search("--cursor", cursor)
            self.assertEqual(code, 0)
            returned.extend(i["session_id"] for i in page["items"])
            cursor = page["next_cursor"]
        self.assertEqual(len(returned), 80)
        self.assertEqual(len(set(returned)), 80)


if __name__ == "__main__":
    unittest.main()
