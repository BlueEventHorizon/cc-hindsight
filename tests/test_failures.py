"""却下エラー抽出係（failures.py）のテスト。DES-107 §3.5・§4.5・§7.4。

Created by k2moons
"""

import os
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, run_cli

SID = "ffffffff-0000-0000-0000-000000000001"
KINDS = {"permission-rule": "権限ルールによる拒否", "user-rejected": "人による拒否",
         "automode-blocked": "自動モードによる遮断", "automode-unavailable": "自動モードが使えない",
         "interrupted": "中断", "cancelled": "取り消し", "future-kind": "future-kind"}


def make(cfg):
    log = SyntheticLog(session_id=SID)
    log.user("依頼", promptSource="typed")
    for kind in KINDS:
        t = log.tool_use("Bash", {"command": "cmd-" + kind})
        log.tool_result(t, "拒否", is_error=True, toolDenialKind=kind)
    # 同じ応答の前のブロック（text）は直後の対処に入らない
    mid = "msg_x"
    log.assistant_text("前に書いた文", message_id=mid)
    err = log.tool_use("Read", {"file_path": "/nope"}, message_id=mid)
    log.tool_result(err, "File does not exist", is_error=True)
    log.tool_use("Glob", {"pattern": "*.md"})
    ok = log.tool_use("Bash", {"command": "ls"})
    log.tool_result(ok, "ok")
    cfg.add_session("p", log)
    return err


class TestFailures(unittest.TestCase):
    def test_reasons_and_no_overlap(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            err = make(cfg)
            code, _, data = run_cli("failures", "--session", SID[:8])
        self.assertEqual(code, 0)
        items = data["items"]
        denied = [i for i in items if i["kind"] == "denied"]
        errors = [i for i in items if i["kind"] == "error"]
        self.assertEqual(sorted(i["reason"] for i in denied), sorted(KINDS.values()))
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(items), len(KINDS) + 1)
        self.assertTrue(all("error_text" not in i for i in denied))
        self.assertEqual(errors[0]["error_text"], "File does not exist")
        self.assertEqual(errors[0]["followup"]["kind"], "tool")
        self.assertTrue(errors[0]["followup"]["head"].startswith("Glob: "))
        self.assertEqual(denied[0]["input_head"][:4], "cmd-")
        # 新しいものを先にする
        self.assertEqual(items[0]["kind"], "error")
        self.assertEqual(data["quantity"], {"items": 8, "sections": 1})

    def test_filters(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            make(cfg)
            _, _, denied = run_cli("failures", "--session", SID[:8], "--kind", "denied")
            _, _, read = run_cli("failures", "--session", SID[:8], "--tool", "read")
        self.assertEqual({i["kind"] for i in denied["items"]}, {"denied"})
        self.assertEqual([i["tool"] for i in read["items"]], ["Read"])

    def test_session_with_all_repos(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            make(cfg)
            code, text, data = run_cli("failures", "--session", SID[:8], "--all-repos")
            self.assertEqual(code, 2)
            code, _, data = run_cli("failures", "--session", "99999999")
            self.assertEqual((code, data["status"]), (0, "not_found"))

    def test_subagent_records(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id=SID, cwd=os.path.realpath(d))
            log.user("依頼", promptSource="typed")
            t = log.tool_use("Agent", {"subagent_type": "Explore", "description": "調べる"})
            log.tool_result(t, "done")
            cfg.add_session("p", log)
            sub = SyntheticLog(session_id=SID)
            sub.user("指示")
            e = sub.tool_use("Bash", {"command": "false"})
            sub.tool_result(e, "Exit code 1", is_error=True)
            cfg.add_subagent("p", SID, "s1", sub, meta={"agentType": "Explore", "description": "調べる", "toolUseId": t})
            saved = os.getcwd()
            os.chdir(os.path.realpath(d))
            try:
                _, _, data = run_cli("failures")
            finally:
                os.chdir(saved)
        self.assertEqual(data["items"][0]["agent"], {"id": "s1", "type": "Explore", "description": "調べる"})
        self.assertEqual(data["items"][0]["section"], 1)


if __name__ == "__main__":
    unittest.main()
