"""ログ置き場係（locations.py）のテスト。DES-107 §5.1・§5.2・§5.4。

Created by k2moons
"""

import os
import shutil
import time
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, git, make_repo
import locations
import records


def session_in(cwd):
    log = SyntheticLog(cwd=cwd)
    log.user("依頼", promptSource="typed")
    return log


class TestBundling(unittest.TestCase):
    def test_worktrees_are_bundled_into_main(self):
        with TempDir() as d:
            d = os.path.realpath(d)
            main = make_repo(os.path.join(d, "main"))
            inner = os.path.join(main, ".claude", "worktrees", "w1")
            git("worktree", "add", "-q", inner, cwd=main)
            outer = os.path.join(d, "outer-w2")
            git("worktree", "add", "-q", outer, cwd=main)
            removed = os.path.join(main, ".claude", "worktrees", "w3")
            git("worktree", "add", "-q", removed, cwd=main)
            git("worktree", "remove", "--force", removed, cwd=main)
            other = make_repo(os.path.join(d, "other"))
            gone_in_other = os.path.join(other, "sub", "gone")  # 別のリポジトリの中の、消えた作業ディレクトリ
            gone_alone = os.path.join(d, "plain", "gone")        # git の外の、消えた作業ディレクトリ
            with ConfigDir(os.path.join(d, "cfg")) as cfg:
                for name, cwd in [("a", main), ("b", inner), ("c", outer), ("d", removed),
                                  ("e", gone_in_other), ("f", gone_alone)]:
                    cfg.add_session(name, session_in(cwd))
                git_resolver = locations.GitResolver()
                logs = locations.build_repo_logs(records.SkipReport(), git_resolver)
            by_dir = {os.path.basename(p): key for key, log in logs.items() for p in log.dirs}
            self.assertEqual({by_dir[x] for x in "abcd"}, {main})
            self.assertTrue(logs[main].is_git)
            self.assertEqual(by_dir["e"], other)
            self.assertEqual(by_dir["f"], gone_alone)
            self.assertFalse(logs[gone_alone].is_git)
            # 作業ツリーの最上位は worktree の最上位
            self.assertEqual(git_resolver.resolve(inner), (main, inner))

    def test_without_git(self):
        with TempDir() as d:
            d = os.path.realpath(d)
            main = make_repo(os.path.join(d, "main"))
            empty_bin = os.path.join(d, "bin")
            os.makedirs(empty_bin)
            saved = os.environ["PATH"]
            os.environ["PATH"] = empty_bin
            try:
                with ConfigDir(os.path.join(d, "cfg")) as cfg:
                    cfg.add_session("a", session_in(main))
                    cfg.add_session("b", session_in(os.path.join(main, "sub")))
                    resolver = locations.GitResolver()
                    logs = locations.build_repo_logs(records.SkipReport(), resolver)
            finally:
                os.environ["PATH"] = saved
            self.assertEqual(set(logs), {main, os.path.join(main, "sub")})
            self.assertTrue(resolver.git_missing)
            self.assertEqual(len(locations.git_notes(resolver)), 1)

    def test_directory_without_cwd_is_its_own_log(self):
        with TempDir() as d:
            with ConfigDir(d) as cfg:
                log = SyntheticLog()
                log.raw({"type": "custom-title", "customTitle": "t", "sessionId": log.session_id})
                cfg.add_session("nocwd", log)
                logs = locations.build_repo_logs(records.SkipReport(), locations.GitResolver())
            self.assertEqual(list(logs), [os.path.join(cfg.projects, "nocwd")])


class TestRenamedRepo(unittest.TestCase):
    """リポジトリと会話ログのディレクトリを改名した場合（記録の cwd は古い名前のまま）。"""

    def test_encode_dir_name(self):
        self.assertEqual(locations.encode_dir_name("/Users/a/ai_tools/cc-hindsight"),
                         "-Users-a-ai-tools-cc-hindsight")
        self.assertEqual(locations.encode_dir_name("/x/日本.y"), "-x----y")

    def test_long_name_is_matched_by_prefix(self):
        encoded = "-" + "a" * 250
        self.assertTrue(locations._name_matches(encoded[:200] + "-abc123", encoded))
        self.assertFalse(locations._name_matches(encoded[:200] + "-abc123", "-" + "b" * 250))

    def test_directory_named_after_current_repo_is_current_log(self):
        with TempDir() as d:
            d = os.path.realpath(d)
            repo = make_repo(os.path.join(d, "new_name"))
            old_cwd = os.path.join(d, "OldName")   # 改名前のパス（今は無い）
            saved = os.getcwd()
            os.chdir(repo)
            try:
                with ConfigDir(os.path.join(d, "cfg")) as cfg:
                    cfg.add_session(locations.encode_dir_name(repo), session_in(old_cwd))
                    cfg.add_session("other", session_in(old_cwd))  # 名前が対応しない
                    git_resolver = locations.GitResolver()
                    logs = locations.build_repo_logs(records.SkipReport(), git_resolver)
                    found, label = locations.sessions_in_scope(False, records.SkipReport(),
                                                               locations.GitResolver())
                    key, is_git, _ = locations.repo_of_dir(
                        os.path.join(cfg.projects, locations.encode_dir_name(repo)),
                        records.SkipReport(), locations.GitResolver())
            finally:
                os.chdir(saved)
            by_dir = {os.path.basename(p): k for k, log in logs.items() for p in log.dirs}
            self.assertEqual(by_dir[locations.encode_dir_name(repo)], repo)
            self.assertEqual(by_dir["other"], old_cwd)
            self.assertEqual(label, repo)
            self.assertEqual(len(found), 1)
            self.assertEqual((key, is_git), (repo, True))


class TestConfigDir(unittest.TestCase):
    def test_env_and_default(self):
        saved = os.environ.pop("CLAUDE_CONFIG_DIR", None)
        try:
            self.assertEqual(locations.projects_dir(), os.path.join(os.path.expanduser("~"), ".claude", "projects"))
            self.assertEqual(locations.plans_dir(), os.path.join(os.path.expanduser("~"), ".claude", "plans"))
            with TempDir() as d:
                with ConfigDir(d):
                    self.assertEqual(locations.projects_dir(), os.path.join(d, "projects"))
                    self.assertEqual(locations.plans_dir(), os.path.join(d, "plans"))
        finally:
            if saved is not None:
                os.environ["CLAUDE_CONFIG_DIR"] = saved

    def test_projects_missing(self):
        with TempDir() as d:
            with ConfigDir(d):
                shutil.rmtree(os.path.join(d, "projects"))
                with self.assertRaises(locations.ProjectsUnreadable) as cm:
                    locations.list_project_dirs()
                self.assertEqual(cm.exception.path, os.path.join(d, "projects"))


class TestFindSession(unittest.TestCase):
    def test_prefix(self):
        with TempDir() as d:
            with ConfigDir(d) as cfg:
                for sid, name in [("aaaaaaaa-1111", "x"), ("aaaaaaaa-2222", "y"), ("bbbbbbbb-3333", "y")]:
                    cfg.add_session(name, SyntheticLog(session_id=sid))
                found = locations.find_session("bbbbbbbb")
                self.assertEqual(found.session_id, "bbbbbbbb-3333")
                with self.assertRaises(locations.UsageError) as cm:
                    locations.find_session("aaaaaaaa")
                self.assertEqual(cm.exception.candidates, ["aaaaaaaa-1111", "aaaaaaaa-2222"])
                self.assertIsNone(locations.find_session("cccccccc"))
                with self.assertRaises(locations.UsageError):
                    locations.find_session("bbbb")


class TestListSessions(unittest.TestCase):
    def test_since_skips_old_sessions_without_opening(self):
        with TempDir() as d:
            with ConfigDir(d) as cfg:
                old = SyntheticLog(session_id="old-session")
                sub_new = SyntheticLog(session_id="sub-new")
                new = SyntheticLog(session_id="new-session")
                paths = {k: cfg.add_session("p", v) for k, v in
                         [("old", old), ("sub", sub_new), ("new", new)]}
                cfg.add_subagent("p", "sub-new", "a1", SyntheticLog(), meta={"agentType": "Explore"})
                cfg.add_subagent("p", "old-session", "a2", SyntheticLog())
                now = time.time()
                long_ago = now - 10 * 86400
                for path in (paths["old"], paths["sub"],
                             os.path.join(cfg.projects, "p", "old-session", "subagents", "agent-a2.jsonl")):
                    os.utime(path, (long_ago, long_ago))
                skipped = records.SkipReport()
                dirs = [os.path.join(cfg.projects, "p")]
                all_ids = [s.session_id for s in locations.list_sessions(dirs, skipped)]
                recent = locations.list_sessions(dirs, skipped, since_epoch=now - 86400)
            self.assertEqual(sorted(all_ids), ["new-session", "old-session", "sub-new"])
            self.assertEqual(sorted(s.session_id for s in recent), ["new-session", "sub-new"])
            sub = [s for s in recent if s.session_id == "sub-new"][0]
            self.assertEqual(list(sub.subagents), ["a1"])
            self.assertTrue(sub.subagents["a1"]["meta"].endswith("agent-a1.meta.json"))


class TestPlan(unittest.TestCase):
    def test_plan_status(self):
        with TempDir() as d:
            with ConfigDir(d):
                os.makedirs(os.path.join(d, "plans"))
                with open(os.path.join(d, "plans", "good.md"), "w", encoding="utf-8") as fh:
                    fh.write("# 計画")
                with open(os.path.join(d, "plans", "bad.md"), "wb") as fh:
                    fh.write(b"\xff\xfe\xfa")
                skipped = records.SkipReport()
                self.assertEqual(locations.read_plan(None, skipped)["status"], "none")
                self.assertEqual(locations.read_plan("missing", skipped)["status"], "absent")
                self.assertEqual(locations.read_plan("good", skipped)["content"], "# 計画")
                self.assertEqual(locations.read_plan("bad", skipped)["status"], "unreadable")
                self.assertEqual(skipped.unreadable_plan["reason"], "UnicodeDecodeError")


if __name__ == "__main__":
    unittest.main()
