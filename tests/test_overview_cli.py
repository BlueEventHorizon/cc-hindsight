"""窓口係（log_reader.py）の骨格と全体を見る（overview.py）のテスト。DES-107 §3.1・§3.3・§3.7・§4.1・§4.3・§7.2。

Created by k2moons
"""

import datetime
import os
import shutil
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, run_cli
import log_reader


def sample_session(cwd="/work/repo", session_id="0f6c2d1e-aaaa-bbbb-cccc-000000000001"):
    log = SyntheticLog(session_id=session_id, cwd=cwd)
    log.user("最初の依頼", promptSource="typed", slug="my-plan")
    t1 = log.tool_use("Edit", {"file_path": cwd + "/src/a.py", "old_string": "a", "new_string": "b"})
    log.tool_result(t1, "ok", tool_use_result={"filePath": cwd + "/src/a.py", "structuredPatch": []})
    t2 = log.tool_use("Bash", {"command": "rm -rf x"})
    log.tool_result(t2, "拒否", is_error=True, toolDenialKind="automode-blocked")
    t3 = log.tool_use("Agent", {"subagent_type": "Explore", "description": "調べる", "prompt": "p"})
    log.tool_result(t3, "done")
    log.assistant_text("一つ目の応答")
    log.entry("system", subtype="compact_boundary", compactMetadata={"trigger": "manual"})
    log.user("要約", isCompactSummary=True)
    log.user("二つ目の依頼", promptSource="typed")
    t4 = log.tool_use("Bash", {"command": "false"})
    log.tool_result(t4, "Exit code 1", is_error=True)
    log.assistant_text("最後の応答")
    log.raw({"type": "pr-link", "prNumber": 3, "prUrl": "https://example.invalid/pr/3",
             "prRepository": "o/r", "sessionId": log.session_id})
    return log, t3


class TestOverview(unittest.TestCase):
    def test_sections_range(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id="0f6c2d1e-aaaa-bbbb-cccc-000000000009", cwd="/work/repo")
            for n in range(1, 7):
                log.user("依頼 %d" % n, promptSource="typed")
            cfg.add_session("p", log)
            code, _, data = run_cli("overview", "0f6c2d1e", "--sections", "2-4")
            self.assertEqual(code, 0)
            self.assertEqual([i["section"] for i in data["items"]], [2, 3, 4])
            self.assertEqual(data["session"]["section_count"], 6)
            self.assertEqual(data["conditions"]["sections"], {"first": 2, "last": 4})
            self.assertEqual(data["quantity"]["sections"], 3)
            _, _, one = run_cli("overview", "0f6c2d1e", "--sections", "5")
            self.assertEqual([i["section"] for i in one["items"]], [5])
            _, _, none = run_cli("overview", "0f6c2d1e", "--sections", "10-12")
            self.assertEqual(none["items"], [])
            self.assertTrue(any("範囲に作業区間がありません" in n for n in none["notes"]))
            for bad in ("4-2", "0", "a-b", "1-"):
                code, _, err = run_cli("overview", "0f6c2d1e", "--sections", bad)
                self.assertEqual(code, 2, bad)
                self.assertEqual(err["error"]["kind"], "bad_arguments")

    def test_slash_command_start(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id="0f6c2d1e-aaaa-bbbb-cccc-000000000008", cwd="/work/repo")
            log.user("<command-name>/recall</command-name>\n<command-message>recall</command-message>\n"
                     "<command-args>前回の作業</command-args>", promptSource="typed")
            log.user("<command-message>commit</command-message>\n<command-name>/commit</command-name>",
                     promptSource="typed")
            cfg.add_session("p", log)
            _, _, data = run_cli("overview", "0f6c2d1e")
            self.assertEqual(data["items"][0]["start"]["command"], "/recall")
            self.assertEqual(data["items"][0]["start"]["head"], "/recall 前回の作業")
            self.assertEqual(data["items"][1]["start"], {"kind": "人手入力プロンプト", "command": "/commit",
                                                        "head": "/commit"})
            self.assertEqual(data["session"]["title"], "/recall 前回の作業")
            _, _, detail = run_cli("detail", "0f6c2d1e", "1")
            start = detail["items"][0]
            self.assertEqual(start["command"], "/recall")
            self.assertTrue(start["text"].startswith("<command-name>/recall</command-name>"))

    def test_structure(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log, t3 = sample_session()
            cfg.add_session("p", log)
            sub = SyntheticLog(session_id=log.session_id)
            sub.user("指示")
            t5 = sub.tool_use("Write", {"file_path": "/work/repo/docs/x.md", "content": "c"})
            sub.tool_result(t5, "ok", tool_use_result={"type": "create", "filePath": "/work/repo/docs/x.md"})
            cfg.add_subagent("p", log.session_id, "ag1", sub, meta={"agentType": "Explore", "toolUseId": t3})
            os.makedirs(os.path.join(d, "plans"))
            with open(os.path.join(d, "plans", "my-plan.md"), "w", encoding="utf-8") as fh:
                fh.write("# 計画の本文")
            code, text, data = run_cli("overview", "0f6c2d1e")
        self.assertEqual(code, 0)
        for key in ("function", "status", "conditions", "items", "skipped", "notes"):
            self.assertIn(key, data)
        self.assertEqual((data["function"], data["status"]), ("overview", "ok"))
        session = data["session"]
        self.assertEqual(session["session_id"], log.session_id)
        self.assertEqual(session["plan"], {"status": "present", "path": os.path.join(d, "plans", "my-plan.md"),
                                           "content": "# 計画の本文"})
        self.assertEqual(session["compactions"], [{"section": 1, "trigger": "manual"}])
        self.assertEqual(session["prs"][0]["number"], 3)
        self.assertEqual(session["ending"], "最後の応答")
        self.assertEqual(session["title"], "最初の依頼")
        first, second = data["items"]
        self.assertEqual(first["start"], {"kind": "人手入力プロンプト", "command": None, "head": "最初の依頼"})
        self.assertEqual(first["tools"], {"Edit": 1, "Bash": 1, "Agent": 1, "Write": 1})
        # 変更したファイルは、リポジトリ別ログのルート（git でないので作業ディレクトリ）からの相対パス。Subagent の分も含む
        self.assertEqual(first["changed_files"], ["src/a.py", "docs/x.md"])
        self.assertEqual((first["denied"], first["errors"]), (1, 0))
        self.assertEqual(first["subagents"], [{"type": "Explore", "description": "調べる"}])
        self.assertEqual((second["section"], second["denied"], second["errors"]), (2, 0, 1))
        stamp = datetime.datetime.fromisoformat(second["timestamp"])
        self.assertEqual(stamp.utcoffset(), datetime.datetime.now().astimezone().utcoffset())

    def test_relative_changed_files_under_repo(self):
        with TempDir() as d:
            d = os.path.realpath(d)
            repo = os.path.join(d, "repo")
            logfixture.make_repo(repo)
            with ConfigDir(os.path.join(d, "cfg")) as cfg:
                log, _ = sample_session(cwd=repo)
                cfg.add_session("p", log)
                code, _, data = run_cli("overview", "0f6c2d1e")
        self.assertEqual(data["session"]["repo_log"], repo)
        self.assertEqual(data["items"][0]["changed_files"], ["src/a.py"])

    def test_errors_and_not_found(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            for sid in ("aaaaaaaa-0001", "aaaaaaaa-0002"):
                cfg.add_session("p", SyntheticLog(session_id=sid))
            code, text, data = run_cli("overview", "aaaaaaaa")
            self.assertEqual(code, 2)
            self.assertEqual(data["error"]["kind"], "ambiguous_session_id")
            self.assertEqual(data["error"]["candidates"], ["aaaaaaaa-0001", "aaaaaaaa-0002"])
            code, text, data = run_cli("overview", "bbbbbbbb")
            self.assertEqual((code, data["status"], data["items"]), (0, "not_found", []))
            shutil.rmtree(cfg.projects)
            code, text, data = run_cli("overview", "aaaaaaaa")
            self.assertEqual(code, 1)
            self.assertEqual(data["error"]["kind"], "projects_unreadable")
            self.assertLessEqual(len(text), 2000)

    def test_error_output_is_bounded(self):
        import json
        for message, candidates in [("あ" * 5000, ["x"] * 50), ("短い", ["x" * 300] * 50)]:
            text = log_reader.error_output("ambiguous_session_id", message, candidates)
            self.assertLessEqual(len(text), 2000)
            self.assertLessEqual(len(json.loads(text)["error"]["candidates"]), 10)

    def test_unknown_function_and_options(self):
        with TempDir() as d, ConfigDir(d):
            for argv in (["nothing"], [], ["overview", "abcdefgh", "--all-repos"],
                         ["overview", "abcdefgh", "--since", "2026-12-01"]):
                code, text, data = run_cli(*argv)
                self.assertEqual(code, 2, argv)
                self.assertLessEqual(len(text), 2000)


if __name__ == "__main__":
    unittest.main()
