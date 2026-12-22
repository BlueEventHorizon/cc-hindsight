"""テスト用の補助。合成した会話ログを一時ディレクトリに作る。

実際の会話ログは読まず、写さない。値はすべてテストのコードの中で作る。

Created by k2moons
"""

import json
import os
import sys
import tempfile
import uuid as _uuid

# 窓口係と各係のモジュールを import できるようにする
SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "skills", "recall", "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)


def new_id():
    return str(_uuid.uuid4())


class SyntheticLog:
    """1 つのセッションの合成ログを組み立てる。"""

    def __init__(self, session_id=None, cwd="/work/repo", start="2026-12-01T00:00:00.000Z"):
        self.session_id = session_id or new_id()
        self.cwd = cwd
        self.lines = []
        self._clock = 0
        self._start = start
        self._last_uuid = None

    def _ts(self):
        self._clock += 1
        # 秒を 1 ずつ進める（テストで順序が分かれば足りる）
        base = self._start[:17]
        return "%s%02d.000Z" % (base, self._clock % 60)

    def raw(self, obj):
        """記録をそのまま足す。"""
        self.lines.append(json.dumps(obj, ensure_ascii=False))
        return obj

    def text_line(self, text):
        """JSON でない行などを、そのまま足す。"""
        self.lines.append(text)

    def entry(self, type_, **fields):
        rec = {"type": type_, "uuid": new_id(), "parentUuid": self._last_uuid,
               "timestamp": self._ts(), "sessionId": self.session_id,
               "isSidechain": False, "cwd": self.cwd}
        rec.update(fields)
        self._last_uuid = rec["uuid"]
        return self.raw(rec)

    def user(self, content, **fields):
        return self.entry("user", message={"role": "user", "content": content}, **fields)

    def assistant_text(self, text, message_id=None, **fields):
        return self.entry("assistant", message={"id": message_id or new_id(), "role": "assistant",
                                                "content": [{"type": "text", "text": text}]}, **fields)

    def tool_use(self, name, input_, tool_id=None, message_id=None):
        tool_id = tool_id or "toolu_" + new_id()[:8]
        self.entry("assistant", message={"id": message_id or new_id(), "role": "assistant",
                                         "content": [{"type": "tool_use", "id": tool_id, "name": name,
                                                      "input": input_}]})
        return tool_id

    def tool_result(self, tool_id, content="ok", is_error=None, tool_use_result=None, **fields):
        block = {"type": "tool_result", "tool_use_id": tool_id, "content": content}
        if is_error is not None:
            block["is_error"] = is_error
        if tool_use_result is not None:
            fields["toolUseResult"] = tool_use_result
        return self.user([block], **fields)

    def write(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(self.lines) + "\n")
        return path


class TempDir:
    """with 文で使う一時ディレクトリ。"""

    def __enter__(self):
        self._td = tempfile.TemporaryDirectory()
        return self._td.name

    def __exit__(self, *exc):
        self._td.cleanup()


class ConfigDir:
    """CLAUDE_CONFIG_DIR を一時ディレクトリに向ける。projects/ の下に合成ログを置く。"""

    def __init__(self, root):
        self.root = root
        self.projects = os.path.join(root, "projects")
        os.makedirs(self.projects, exist_ok=True)
        self._saved = None

    def __enter__(self):
        self._saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.root
        return self

    def __exit__(self, *exc):
        if self._saved is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self._saved

    def project_dir(self, name):
        path = os.path.join(self.projects, name)
        os.makedirs(path, exist_ok=True)
        return path

    def add_session(self, dir_name, log):
        """合成ログを projects/<dir_name>/<セッションの識別子>.jsonl に書く。"""
        return log.write(os.path.join(self.project_dir(dir_name), log.session_id + ".jsonl"))

    def add_subagent(self, dir_name, session_id, agent_id, log, meta=None):
        sub = os.path.join(self.project_dir(dir_name), session_id, "subagents")
        os.makedirs(sub, exist_ok=True)
        log.write(os.path.join(sub, "agent-%s.jsonl" % agent_id))
        if meta is not None:
            with open(os.path.join(sub, "agent-%s.meta.json" % agent_id), "w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False)


def git(*args, cwd=None):
    """テスト用に git を実行する（設定はコマンドの -c で渡し、利用者の設定を変えない）。"""
    import subprocess
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                    "-c", "init.defaultBranch=main"] + list(args),
                   cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make_repo(path):
    os.makedirs(path, exist_ok=True)
    git("init", "-q", cwd=path)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=path)
    return path


def run_cli(*argv):
    """窓口係を同じプロセスで実行する。(終了コード, 出力の文字列, 出力の JSON)。"""
    import contextlib
    import io
    import log_reader
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = log_reader.main(list(argv))
    text = buf.getvalue().rstrip("\n")
    return code, text, json.loads(text)


def follow_pages(*argv):
    """続きの指定で最後まで辿り、各ページの (出力の文字列, JSON) を返す。"""
    pages = []
    code, text, data = run_cli(*argv)
    assert code == 0, text
    pages.append((text, data))
    while data.get("next_cursor"):
        code, text, data = run_cli(*(list(argv) + ["--cursor", data["next_cursor"]]))
        assert code == 0, text
        pages.append((text, data))
    return pages
