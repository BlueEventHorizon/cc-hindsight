"""結果分量係（paging.py）と窓口係の共通の指定のテスト。DES-107 §3.1・§8。

Created by k2moons
"""

import datetime
import json
import unittest

import logfixture  # noqa: F401
from logfixture import SyntheticLog, TempDir, ConfigDir, run_cli, follow_pages
import log_reader
import paging
from locations import UsageError

H = paging.condition_hash("overview", {"session_id": "x"}, False)


def all_pages(frame, items, ids, first_page_only=()):
    """paginate を続きの指定で最後まで辿る。"""
    pages, cursor = [], None
    while True:
        out = paging.paginate(frame, items, ids, cursor, "overview", H, first_page_only=first_page_only)
        pages.append(out)
        if not out["next_cursor"]:
            return pages
        cursor = paging.decode_cursor(out["next_cursor"], "overview", H)


def joined_value(pages, item_id, field, key="id"):
    """分けて返された値を、part の位置でつなぐ。"""
    text = ""
    for page in pages:
        for item in page["items"]:
            if item.get(key) == item_id and item.get("part", {}).get("field") == field:
                assert item["part"]["offset"] == len(text)
                text += item[field]
    return text


class TestPaginate(unittest.TestCase):
    def frame(self):
        return {"function": "overview", "status": "ok", "conditions": {}, "quantity": {}, "skipped": {}, "notes": []}

    def test_every_item_exactly_once(self):
        items = [{"id": i, "text": "あ" * (i * 37 % 900)} for i in range(400)]
        pages = all_pages(self.frame(), items, [i["id"] for i in items])
        seen = [item["id"] for page in pages for item in page["items"]]
        self.assertEqual(seen, list(range(400)))
        self.assertTrue(all(len(paging.dumps(p)) <= paging.OUTPUT_LIMIT for p in pages))
        self.assertGreater(len(pages), 5)

    def test_single_item_over_limit(self):
        big = "".join(chr(0x3042 + i % 80) for i in range(70000))
        other = "い" * 5000
        items = [{"id": 0, "text": "小"}, {"id": 1, "result": big, "input": other, "name": "x"}, {"id": 2, "text": "後"}]
        pages = all_pages(self.frame(), items, [0, 1, 2])
        self.assertTrue(all(len(paging.dumps(p)) <= paging.OUTPUT_LIMIT for p in pages))
        self.assertEqual(joined_value(pages, 1, "result"), big)
        self.assertEqual(joined_value(pages, 1, "input"), other)
        ids = [item["id"] for page in pages for item in page["items"] if "part" not in item]
        self.assertEqual(ids, [0, 2])

    def test_frame_over_limit(self):
        content = "計画" * 30000
        frame = dict(self.frame(), session={"plan": {"status": "present", "content": content}})
        items = [{"id": i, "text": "x"} for i in range(3)]
        pages = all_pages(frame, items, [0, 1, 2], first_page_only=[("session", "plan", "content")])
        self.assertTrue(all(len(paging.dumps(p)) <= paging.OUTPUT_LIMIT for p in pages))
        text = ""
        for page in pages:
            if "part" in page:
                self.assertEqual(page["part"]["offset"], len(text))
                text += page["session"]["plan"]["content"]
        self.assertEqual(text, content)
        self.assertEqual([i["id"] for p in pages for i in p["items"]], [0, 1, 2])
        # 返し終えた後のページには計画の内容を入れない
        for page in pages[1:]:
            if "part" not in page:
                self.assertNotIn("content", page["session"]["plan"])

    def test_cursor_errors(self):
        good = paging.encode_cursor({"v": 1, "f": "overview", "h": H, "t": None, "a": 1, "p": None})
        self.assertEqual(paging.decode_cursor(good, "overview", H)["a"], 1)
        for bad, function, h in [("!!!", "overview", H),
                                 (paging.encode_cursor({"v": 2, "f": "overview", "h": H}), "overview", H),
                                 (good, "overview", "0" * 16),
                                 (good, "detail", H)]:
            with self.assertRaises(UsageError):
                paging.decode_cursor(bad, function, h)

    def test_stale(self):
        cursor = {"v": 1, "f": "overview", "h": H, "a": 99, "p": None}
        out = paging.paginate(self.frame(), [{"id": 1}], [1], cursor, "overview", H)
        self.assertEqual((out["status"], out["items"], out["next_cursor"]), ("cursor_stale", [], None))

    def test_omit(self):
        self.assertEqual(paging.omit("a" * 10, 20, False), ("a" * 10, False))
        text, omitted = paging.omit("a" * 30, 20, False)
        self.assertTrue(omitted)
        self.assertTrue(text.startswith("a" * 20 + "…（全体 30 字"))
        self.assertEqual(paging.omit("a" * 30, 20, True), ("a" * 30, False))


class TestCommonOptions(unittest.TestCase):
    def test_period_forms(self):
        now = datetime.datetime(2026, 12, 22, 15, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=9)))
        since = log_reader.parse_moment("2026-12-01", now, False)
        until = log_reader.parse_moment("2026-12-01", now, True)
        self.assertEqual((since.hour, since.minute, since.day), (0, 0, 1))
        self.assertEqual((until.hour, until.minute, until.second, until.day), (23, 59, 59, 1))
        self.assertEqual(log_reader.parse_moment("2026-12-01T10:00:00+00:00", now, False),
                         datetime.datetime(2026, 12, 1, 10, tzinfo=datetime.timezone.utc))
        self.assertEqual(log_reader.parse_moment("2026-12-01T10:00:00", now, False).utcoffset(),
                         datetime.timedelta(hours=9))
        self.assertEqual(log_reader.parse_moment("3d", now, False), now - datetime.timedelta(days=3))
        with self.assertRaises(UsageError):
            log_reader.parse_moment("yesterday", now, False)

    def test_overview_count_only_and_pages(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            log = SyntheticLog(session_id="11111111-2222")
            for i in range(300):
                log.user("依頼 %d " % i + "あ" * 150, promptSource="typed")
                log.assistant_text("応答")
            cfg.add_session("p", log)
            code, text, data = run_cli("overview", "11111111", "--count-only")
            self.assertEqual(code, 0)
            self.assertEqual(data["quantity"], {"items": 300, "sections": 300})
            self.assertNotIn("items", data)
            self.assertNotIn("next_cursor", data)
            # 量だけの結果は、セッションの内容（タイトル・計画ファイル・終わり方）を持たない
            self.assertNotIn("session", data)
            self.assertNotIn("依頼", text)
            self.assertNotIn("応答", text)
            _, searched_text, searched = run_cli("search", "--session", "11111111", "--keyword", "依頼", "--count-only")
            self.assertEqual(searched["quantity"]["items"], 300)
            self.assertNotIn("session", searched)
            pages = follow_pages("overview", "11111111")
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(t) <= 20000 for t, _ in pages))
        self.assertEqual([i["section"] for _, p in pages for i in p["items"]], list(range(1, 301)))
        self.assertTrue(all(p["quantity"]["items"] == 300 for _, p in pages))

    def test_cursor_from_other_conditions(self):
        with TempDir() as d, ConfigDir(d) as cfg:
            for sid in ("11111111-a", "22222222-b"):
                log = SyntheticLog(session_id=sid)
                for i in range(300):
                    log.user("依頼" + "あ" * 150, promptSource="typed")
                cfg.add_session("p", log)
            _, _, first = run_cli("overview", "11111111")
            code, text, _ = run_cli("overview", "22222222", "--cursor", first["next_cursor"])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(text)["error"]["kind"], "cursor_mismatch")


if __name__ == "__main__":
    unittest.main()
