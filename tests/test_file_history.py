"""ファイル逆引き係（file_history.py）のテスト。DES-107 §3.6・§4.6・§7.5。

Created by k2moons
"""

import os
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, git, make_repo, run_cli


def edit_session(sid, cwd, path, start="2026-12-01T10:00:00.000Z", tool="Edit"):
    log = SyntheticLog(session_id=sid, cwd=cwd, start=start)
    log.user("依頼", promptSource="typed")
    if tool == "Write":
        t = log.tool_use("Write", {"file_path": path, "content": "a\nb\nc\n"})
        log.tool_result(t, "ok", tool_use_result={"type": "create", "filePath": path})
    else:
        t = log.tool_use("Edit", {"file_path": path, "old_string": "a", "new_string": "b"})
        log.tool_result(t, "ok", tool_use_result={"filePath": path, "structuredPatch": [
            {"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 2, "lines": ["-a", "+b", "+c"]}]})
    return log


class TestFileHistory(unittest.TestCase):
    def setUp(self):
        self._td = TempDir()
        self.dir = os.path.realpath(self._td.__enter__())
        self.main = make_repo(os.path.join(self.dir, "main"))
        self.cfg = ConfigDir(os.path.join(self.dir, "cfg")).__enter__()
        self.saved = os.getcwd()
        os.chdir(self.main)

    def tearDown(self):
        os.chdir(self.saved)
        self.cfg.__exit__()
        self._td.__exit__()

    def test_main_and_worktree_and_removed_worktree(self):
        wt = os.path.join(self.dir, "wt")
        git("worktree", "add", "-q", wt, cwd=self.main)
        gone = os.path.join(self.main, ".claude", "worktrees", "gone")
        git("worktree", "add", "-q", gone, cwd=self.main)
        self.cfg.add_session("a", edit_session("aaaaaaaa-1", self.main, "src/x.py", tool="Write"))
        self.cfg.add_session("b", edit_session("bbbbbbbb-2", wt, os.path.join(wt, "src", "x.py"),
                                               start="2026-12-02T10:00:00.000Z"))
        self.cfg.add_session("c", edit_session("cccccccc-3", gone, os.path.join(gone, "src", "x.py"),
                                               start="2026-12-03T10:00:00.000Z"))
        self.cfg.add_session("d", edit_session("dddddddd-4", self.main, os.path.join(self.main, "src", "y.py")))
        git("worktree", "remove", "--force", gone, cwd=self.main)
        code, _, data = run_cli("file-history", "src/x.py")
        self.assertEqual(code, 0)
        self.assertEqual([i["session_id"] for i in data["items"]], ["cccccccc-3", "bbbbbbbb-2", "aaaaaaaa-1"])
        first = data["items"][-1]
        self.assertEqual((first["operation"], first["added"], first["removed"]), ("create", 3, 0))
        self.assertEqual(first["path"], os.path.join(self.main, "src", "x.py"))
        self.assertEqual((data["items"][0]["added"], data["items"][0]["removed"]), (2, 1))
        self.assertEqual(data["items"][0]["start"]["kind"], "人手入力プロンプト")

    def test_other_repo_log_uses_absolute_path(self):
        other = make_repo(os.path.join(self.dir, "other"))
        self.cfg.add_session("o1", edit_session("eeeeeeee-5", other, os.path.join(other, "src", "x.py")))
        self.cfg.add_session("o2", edit_session("ffffffff-6", other, os.path.join(self.main, "src", "x.py"),
                                                start="2026-12-05T10:00:00.000Z"))
        _, _, data = run_cli("file-history", "src/x.py", "--all-repos")
        self.assertEqual([i["session_id"] for i in data["items"]], ["ffffffff-6"])

    def test_reads_only_with_flag_and_failed_calls_excluded(self):
        log = SyntheticLog(session_id="aaaaaaaa-9", cwd=self.main)
        log.user("依頼", promptSource="typed")
        r = log.tool_use("Read", {"file_path": os.path.join(self.main, "src", "x.py")})
        log.tool_result(r, "内容")
        e = log.tool_use("Edit", {"file_path": os.path.join(self.main, "src", "x.py"), "old_string": "q",
                                  "new_string": "w"})
        log.tool_result(e, "拒否", is_error=True, toolDenialKind="user-rejected")
        self.cfg.add_session("a", log)
        _, _, plain = run_cli("file-history", "src/x.py")
        _, _, reads = run_cli("file-history", "src/x.py", "--include-reads")
        self.assertEqual(plain["items"], [])
        self.assertEqual([i["operation"] for i in reads["items"]], ["read"])
        self.assertNotIn("added", reads["items"][0])


if __name__ == "__main__":
    unittest.main()
