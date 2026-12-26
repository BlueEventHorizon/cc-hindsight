"""作業中に入力された発言と、質問への回答のテスト（DES-107 §5.3・§7.1）。

Created by k2moons
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import logfixture  # noqa: E402
import log_reader  # noqa: E402
import records  # noqa: E402
import starts  # noqa: E402


def queued(prompt, origin="human", mode="prompt"):
    attachment = {"type": "queued_command", "commandMode": mode, "prompt": prompt}
    if origin:
        attachment["origin"] = {"kind": origin}
    return {"type": "attachment", "uuid": "u1", "timestamp": "2026-01-01T00:00:00Z", "attachment": attachment}


class QueuedTest(unittest.TestCase):
    def test_extract(self):
        rec = records.extract(queued("途中の指示"))
        self.assertEqual(rec["type"], records.QUEUED)
        self.assertEqual(rec["message"]["content"], "途中の指示")
        self.assertEqual(starts.queued_kind(rec), starts.HUMAN_PROMPT)
        self.assertIsNone(starts.start_kind(rec))

    def test_kinds(self):
        self.assertEqual(starts.queued_kind(records.extract(queued("a", origin=None))), starts.HUMAN_PROMPT)
        self.assertEqual(starts.queued_kind(records.extract(queued("a", origin="peer"))), starts.PEER_MESSAGE)

    def test_other_attachments_are_dropped(self):
        self.assertIsNone(records.extract(queued("通知", mode="task-notification")))
        self.assertIsNone(records.extract({"type": "attachment", "attachment": {"type": "hook_success"}}))


class SearchAndDetailTest(unittest.TestCase):
    def test_search_and_detail(self):
        log = logfixture.SyntheticLog()
        log.user("最初の依頼", promptSource="typed")
        tool = log.tool_use("AskUserQuestion", {"questions": []})
        log.tool_result(tool, "回答は青色の案です")
        item = queued("途中で緑色にして")
        log.raw(item)
        # user の記録にも残った発言は、重ねて出さない
        same = log.user("重ねて残る指示", promptSource="typed")
        dup = queued("重ねて残る指示")
        dup["timestamp"] = same["timestamp"]
        log.raw(dup)
        with logfixture.TempDir() as root, logfixture.ConfigDir(root) as config:
            config.add_session("-work-repo", log)

            def call(*argv):
                return log_reader.run(list(argv), log_reader.Context())

            for word, source in (("緑色", "prompt"), ("青色", "answer")):
                found = call("search", "--all-repos", "--keyword", word)["items"]
                self.assertEqual(found[0]["matched_sections"][0]["source"], source)
                self.assertEqual(found[0]["matched_section_numbers"], [1])
            first = call("detail", log.session_id, "1")["items"]
            self.assertEqual([i["text"] for i in first if i["kind"] == "queued_prompt"], ["途中で緑色にして"])
            second = call("detail", log.session_id, "2")["items"]
            self.assertEqual([i["kind"] for i in second], ["start"])


if __name__ == "__main__":
    unittest.main()
