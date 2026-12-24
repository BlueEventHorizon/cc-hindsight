"""ログ置き場係（DES-107 §5.1・§5.2・§5.4、DES-106 M-02〜M-06・M-29）。

会話ログの置き場を求め、ディレクトリをリポジトリ別ログに束ね、
セッションのファイルを列挙し、識別子からセッションを探し、計画ファイルを読む。

Created by k2moons
"""

import glob
import os
import subprocess

import records

# 識別子の先頭で探すときの最小の文字数（DES-107 §5.2）
MIN_ID_PREFIX = 8


class ProjectsUnreadable(Exception):
    """会話ログの置き場（projects/）が無い・読めない。窓口係が終了コード 1 にする。"""

    def __init__(self, path, message):
        super().__init__(message)
        self.path = str(path)
        self.message = message


class UsageError(Exception):
    """指定の誤り。窓口係が終了コード 2 にする。"""

    def __init__(self, kind, message, candidates=None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.candidates = candidates or []


def config_dir():
    """設定のディレクトリ。CLAUDE_CONFIG_DIR があればその値、無ければ ~/.claude。"""
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    if value:
        return os.path.abspath(os.path.expanduser(value))
    return os.path.join(os.path.expanduser("~"), ".claude")


def projects_dir():
    return os.path.join(config_dir(), "projects")


def plans_dir():
    return os.path.join(config_dir(), "plans")


def list_project_dirs():
    """projects/ の下のディレクトリを返す。読めなければ ProjectsUnreadable。"""
    root = projects_dir()
    try:
        names = sorted(os.listdir(root))
    except OSError as error:
        raise ProjectsUnreadable(root, "会話ログの置き場を読めません（%s）" % type(error).__name__)
    return [os.path.join(root, n) for n in names if os.path.isdir(os.path.join(root, n))]


def nearest_existing(path):
    """そのパスか、残っている最も近い親ディレクトリを返す。"""
    path = os.path.normpath(os.path.abspath(path))
    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
    return path


class GitResolver:
    """git リポジトリの本体のルートと作業ツリーの最上位を求める（M-06）。

    1 回の呼び出しの中で、ディレクトリごとに結果を覚える。
    """

    def __init__(self):
        self._cache = {}
        self.git_missing = False
        self._claims = None

    def _run(self, directory):
        if directory in self._cache:
            return self._cache[directory]
        result = None
        try:
            proc = subprocess.run(
                ["git", "-C", directory, "rev-parse", "--path-format=absolute",
                 "--git-common-dir", "--show-toplevel"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, timeout=30)
            lines = proc.stdout.splitlines()
            if proc.returncode == 0 and len(lines) >= 2:
                common, top = os.path.normpath(lines[0]), os.path.normpath(lines[1])
                main_root = os.path.dirname(common) if os.path.basename(common) == ".git" else top
                result = (main_root, top)
        except FileNotFoundError:
            self.git_missing = True
        except (OSError, subprocess.SubprocessError):
            result = None
        self._cache[directory] = result
        return result

    def resolve(self, path):
        """(本体のルート, 作業ツリーの最上位) か None。パスが無ければ残っている最も近い親で求める。"""
        directory = nearest_existing(path)
        if directory is None:
            return None
        return self._run(directory)


class RepoLog:
    """リポジトリ別ログ。git のルート（求まらなければ作業ディレクトリ）で識別する。"""

    def __init__(self, key, is_git):
        self.key = key
        self.is_git = is_git
        self.dirs = []          # projects/ の下のディレクトリ
        self.representatives = {}  # ディレクトリ → 代表の作業ディレクトリ


def _first_cwd(jsonl_path, skipped):
    for rec in records.read_records(jsonl_path, skipped):
        cwd = rec.get("cwd")
        if isinstance(cwd, str) and cwd:
            return cwd
    return None


def representative_cwd(project_dir, skipped):
    """ディレクトリ直下の会話ログを更新日時の新しい順に開き、cwd を持つ最初の記録の値を返す。"""
    files = []
    for path in glob.glob(os.path.join(glob.escape(project_dir), "*.jsonl")):
        try:
            files.append((os.path.getmtime(path), path))
        except OSError as error:
            skipped.add_unreadable(path, error)
    for _, path in sorted(files, reverse=True):
        cwd = _first_cwd(path, skipped)
        if cwd:
            return cwd
    return None


def repo_identity(cwd, git):
    """作業ディレクトリからリポジトリ別ログの識別を求める。(識別, git か)。"""
    resolved = git.resolve(cwd)
    if resolved:
        return resolved[0], True
    return os.path.normpath(cwd), False


# Claude Code がディレクトリ名を切り詰める長さ（それを超える名前には末尾にハッシュが付く）
_MAX_DIR_NAME = 200


def encode_dir_name(path):
    """作業ディレクトリのパスを、Claude Code が会話ログのディレクトリに付ける名前へ変換する。

    英数字以外の文字を `-` に置き換える（ログ仕様 §1.3）。
    """
    return "".join(c if c.isascii() and c.isalnum() else "-" for c in path)


def _name_matches(dir_name, encoded):
    if dir_name == encoded:
        return True
    # 長いパスは切り詰められ、末尾にハッシュが付く
    return len(encoded) > _MAX_DIR_NAME and dir_name.startswith(encoded[:_MAX_DIR_NAME] + "-")


def _current_worktrees(directory):
    """今のリポジトリの作業ツリー（本体と worktree）のパス。git が使えなければ空。"""
    try:
        proc = subprocess.run(["git", "-C", directory, "worktree", "list", "--porcelain"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    return [os.path.normpath(line[len("worktree "):]) for line in proc.stdout.splitlines()
            if line.startswith("worktree ")]


def current_claims(git):
    """今の作業ディレクトリのリポジトリに属するパスを返す。[(パス, 識別, git か)]。

    今の作業ディレクトリ・作業ツリーの最上位・本体のルート・worktree を含む。
    これらのパスに対応する名前の会話ログのディレクトリは、記録の作業ディレクトリに関係なく
    今のリポジトリ別ログに入れる（リポジトリと会話ログのディレクトリを改名した場合に、
    記録に残る古い作業ディレクトリで束ねてしまわないため）。
    1 回の呼び出しの中で結果を覚える。
    """
    cached = getattr(git, "_claims", None)
    if cached is not None:
        return cached
    cwd = os.path.normpath(os.getcwd())
    key, is_git = repo_identity(cwd, git)
    paths = [cwd]
    resolved = git.resolve(cwd)
    if resolved:
        paths.extend([resolved[1], resolved[0]])
        paths.extend(_current_worktrees(cwd))
    claims, seen = [], set()
    for path in paths:
        if path not in seen:
            seen.add(path)
            claims.append((path, key, is_git))
    git._claims = claims
    return claims


def claimed_by_name(project_dir, git):
    """ディレクトリ名が今のリポジトリのパスに対応すれば (識別, git か, パス)、でなければ None。"""
    name = os.path.basename(os.path.normpath(project_dir))
    for path, key, is_git in current_claims(git):
        if _name_matches(name, encode_dir_name(path)):
            return key, is_git, path
    return None


def repo_of_dir(project_dir, skipped, git):
    """1 つのディレクトリのリポジトリ別ログの識別を求める。(識別, git か, 代表の作業ディレクトリ)。

    ディレクトリ名が今のリポジトリのパスに対応するときは、それを優先する。
    それ以外は、記録の作業ディレクトリ（代表）から求める。
    """
    claimed = claimed_by_name(project_dir, git)
    if claimed:
        return claimed
    cwd = representative_cwd(project_dir, skipped)
    if cwd:
        key, is_git = repo_identity(cwd, git)
        return key, is_git, cwd
    return project_dir, False, None


def build_repo_logs(skipped, git):
    """projects/ の下のディレクトリを、リポジトリ別ログに束ねる（M-03）。"""
    logs = {}
    for project_dir in list_project_dirs():
        key, is_git, cwd = repo_of_dir(project_dir, skipped, git)
        log = logs.get(key)
        if log is None:
            log = logs[key] = RepoLog(key, is_git)
        log.dirs.append(project_dir)
        log.representatives[project_dir] = cwd
    return logs


def current_repo_key(git):
    return repo_identity(os.getcwd(), git)[0]


def git_notes(git):
    """git が無いときの知らせ（DES-107 §5.1）。"""
    if git.git_missing:
        return ["git コマンドが見つからないため、リポジトリ別ログを作業ディレクトリごとに束ねました"]
    return []


class SessionFiles:
    """1 つのセッションのファイル（DES-107 §5.2）。"""

    def __init__(self, project_dir, session_id):
        self.project_dir = project_dir
        self.session_id = session_id
        self.path = os.path.join(project_dir, session_id + ".jsonl")
        session_dir = os.path.join(project_dir, session_id)
        self.custom_title_path = os.path.join(session_dir, "custom-title.json")
        self.subagents = {}  # agent ID → {"path": …, "meta": …}
        sub_dir = os.path.join(session_dir, "subagents")
        for path in sorted(glob.glob(os.path.join(glob.escape(sub_dir), "agent-*.jsonl"))):
            agent_id = os.path.basename(path)[len("agent-"):-len(".jsonl")]
            self.subagents[agent_id] = {"path": path,
                                        "meta": os.path.join(sub_dir, "agent-%s.meta.json" % agent_id)}

    def content_paths(self):
        """記録が書かれたファイル（会話ログ・Subagent ログ・セッションのタイトル）。事前の絞り込みに使う。"""
        return [self.path] + [s["path"] for s in self.subagents.values()] + [self.custom_title_path]

    def latest_mtime(self):
        """会話ログと Subagent ログの更新日時の最大（読めないファイルは除く）。"""
        times = []
        for path in [self.path] + [s["path"] for s in self.subagents.values()]:
            try:
                times.append(os.path.getmtime(path))
            except OSError:
                pass
        return max(times) if times else None


def list_sessions(project_dirs, skipped, since_epoch=None):
    """ディレクトリ群の直下の会話ログをセッションとして列挙する（M-04）。

    since_epoch を渡すと、更新日時の最大がそれより前のセッションを開かずに除く。
    """
    sessions = []
    for project_dir in project_dirs:
        try:
            names = sorted(os.listdir(project_dir))
        except OSError as error:
            skipped.add_unreadable(project_dir, error)
            continue
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            files = SessionFiles(project_dir, name[:-len(".jsonl")])
            if since_epoch is not None:
                latest = files.latest_mtime()
                if latest is not None and latest < since_epoch:
                    continue
            sessions.append(files)
    return sessions


def find_session(identifier):
    """識別子（先頭 8 文字以上）でセッションを探す（M-29）。

    1 件なら SessionFiles、無ければ None。複数なら UsageError（候補付き）。
    """
    if len(identifier) < MIN_ID_PREFIX:
        raise UsageError("bad_session_id", "セッションの識別子は先頭 %d 文字以上で指定してください" % MIN_ID_PREFIX)
    matches = []
    for project_dir in list_project_dirs():
        pattern = os.path.join(glob.escape(project_dir), glob.escape(identifier) + "*.jsonl")
        for path in glob.glob(pattern):
            matches.append((project_dir, os.path.basename(path)[:-len(".jsonl")]))
    if not matches:
        return None
    if len(matches) > 1:
        ids = sorted(set(m[1] for m in matches))
        raise UsageError("ambiguous_session_id",
                         "識別子 %s が %d 件のセッションに一致します" % (identifier, len(matches)), ids)
    return SessionFiles(*matches[0])


def read_plan(slug, skipped):
    """計画ファイルを読む（M-05、§5.4）。status は present・absent・unreadable・none。"""
    if not slug:
        return {"status": "none", "path": None, "content": None}
    path = os.path.join(plans_dir(), slug + ".md")
    if not os.path.exists(path):
        return {"status": "absent", "path": path, "content": None}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
    except (OSError, UnicodeDecodeError) as error:
        skipped.unreadable_plan = {"path": path, "reason": type(error).__name__}
        return {"status": "unreadable", "path": path, "content": None}
    return {"status": "present", "path": path, "content": content}


def sessions_in_scope(all_repos, skipped, git, since_epoch=None):
    """対象のリポジトリ別ログのセッションを列挙する（M-02・M-04）。

    返り値: ([(SessionFiles, リポジトリ別ログの識別)], 条件に示すリポジトリ別ログ)
    既定では今のリポジトリ別ログだけを対象にする。
    """
    logs = build_repo_logs(skipped, git)
    if all_repos:
        chosen, label = list(logs.values()), "all"
    else:
        key = current_repo_key(git)
        chosen, label = ([logs[key]] if key in logs else []), key
    found = []
    for log in chosen:
        for files in list_sessions(log.dirs, skipped, since_epoch):
            found.append((files, log.key))
    return found, label
