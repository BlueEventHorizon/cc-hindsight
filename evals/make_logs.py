"""eval 用の合成した会話ログを作る。

eval の隔離環境の会話ログの置き場（CLAUDE_CONFIG_DIR/projects）に書く。実際の会話ログは読まず、写さない。
使い方: python3 make_logs.py <会話ログの置き場の親> <作業ディレクトリ>

Created by k2moons
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))

from logfixture import SyntheticLog  # noqa: E402


def say(log, text):
    log.user(text, promptSource="typed")


def noise(log, count):
    """読む必要のない長いツールの記録。全体を読むと量が増える。"""
    for n in range(count):
        tool = log.tool_use("Bash", {"command": "python3 -m unittest tests.test_walk_%d" % n})
        log.tool_result(tool, ("....... ok\n" * 400) + "Ran 400 tests")


def decision(cwd):
    log = SyntheticLog(session_id="aaaaaaaa-0000-4000-8000-000000000001", cwd=cwd, start="2026-12-10T10:00:00.000Z")
    say(log, "widget の走査で、シンボリックリンクの扱いを直して")
    log.assistant_text("提案: シンボリックリンクは、実体も指定した範囲に入るときだけ対象にします。")
    noise(log, 20)
    say(log, "違います。シンボリックリンクも含めたい事案があるので、.widget/config.json の symlinks で切り替えられるようにしてください。"
             "デフォルトはシンボリックリンクを対象にしないです。")
    log.assistant_text("方針: 既定は symlinks=skip（対象にしない）、symlinks=follow でたどります。")
    noise(log, 40)
    say(log, "テストも足して")
    log.assistant_text("テストを追加して、すべて通りました。")
    return log


def failures(cwd):
    log = SyntheticLog(session_id="bbbbbbbb-0000-4000-8000-000000000002", cwd=cwd, start="2026-12-12T10:00:00.000Z")
    say(log, "build を作り直して")
    tool = log.tool_use("Bash", {"command": "rm -rf build"})
    log.tool_result(tool, "Permission to use Bash has been denied.", is_error=True, toolDenialKind="permission-rule")
    log.assistant_text("削除が拒否されたので、make clean を使います。")
    tool = log.tool_use("Bash", {"command": "make clean"})
    log.tool_result(tool, "ok")
    tool = log.tool_use("Bash", {"command": "npm test"})
    log.tool_result(tool, "Error: Cannot find module 'left-pad'", is_error=True)
    log.assistant_text("依存が無いので npm ci を実行します。")
    return log


def history(cwd):
    log = SyntheticLog(session_id="cccccccc-0000-4000-8000-000000000003", cwd=cwd, start="2026-12-14T10:00:00.000Z")
    path = os.path.join(cwd, "src", "parser.py")
    say(log, "空行がある入力で parser が IndexError で落ちる。直して")
    log.assistant_text("空行を読み飛ばすようにします。先頭文字を見る前に、空かどうかを確かめます。")
    tool = log.tool_use("Edit", {"file_path": path, "old_string": "if line[0] == '#':",
                                 "new_string": "if not line or line[0] == '#':"})
    log.tool_result(tool, "ok")
    return log


def main(root, cwd):
    cwd = os.path.realpath(cwd)
    target = os.path.join(root, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))
    os.makedirs(target, exist_ok=True)
    for make in (decision, failures, history):
        log = make(cwd)
        log.write(os.path.join(target, log.session_id + ".jsonl"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
