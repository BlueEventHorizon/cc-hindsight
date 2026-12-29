---
doc_link_id: dl-ryf8mk
spec_type: design_detail
---

# DES-107 log-reader 詳細設計 <!-- dl-0cspkd -->

用語集: [GLS-001][gls-001]

## 1. この文書の範囲 <!-- dl-9qbw7g -->

組になる基本設計 [DES-106][des-106] の構造・振る舞い・契約を、実装できる厳密さまで詰める。シナリオの ID（S-xx）は [DES-106 §2][dl-8gmed2] の、モジュール表の項目の ID（M-xx）は [DES-106 §7][dl-nttdhc] のものを指す。契約は変えない。

値を決めるときの根拠にした実測は、次のとおりである（2026-12-16、構造と件数だけを数え、本文は読んでいない）。

| 項目 | 値 |
| ---- | -- |
| 会話ログの全体 | 3.7GB。メインセッション 115 ファイル（約 64 万行）、Subagent ログ 3,302 ファイル（約 39 万行） |
| すべてを JSON として読む時間 | 17.5 秒。最も大きい[リポジトリ別ログ]は 440MB |
| セッションごとの[起点区切りの作業区間]の数 | 中央値 1、上位 10% は 94 以上、最大 1,456（2026-12-22、118 セッション、[§6.1][dl-fjpbck] の判定による） |
| [起点区切りの作業区間]ごとの会話の本文 | 中央値 787 字、上位 10% は 2,210 字以上、上位 1% は 5,947 字以上（同上） |
| [ツール呼び出し記録]の結果 1 件 | 中央値 400 字、上位 10% は 3,494 字以上、上位 1% は 14,970 字以上 |
| [起点区切りの作業区間]ごとのツールの結果の合計 | 上位 10% は 18,122 字以上、上位 1% は 112,084 字以上 |
| Claude Code が Bash の出力をそのまま返す長さ | 成功のとき約 30,000 字、失敗のとき約 10,000 字。超えると、成功のときはファイルに退避して先頭 2,000 字のプレビューだけ、失敗のときは先頭と末尾の抜粋になる（公式ドキュメント tools-reference の Output limits） |

## 2. plugin の構成 <!-- dl-231aq4 -->

### 2.1 ファイルの配置 <!-- dl-tf1w4w -->

このリポジトリを、plugin `cc-hindsight` のルートにする（dl-4bpaqz）。5 つの主要機能は、機能ごとの係のモジュールで実現する（dl-ks2xsa）。

```text
.claude-plugin/plugin.json          plugin の定義（name: cc-hindsight）
skills/recall/SKILL.md              読み方案内（Skill）。9 章
skills/recall/scripts/
  log_reader.py                     窓口係（Script）。入口。3 章・4 章
  locations.py                      ログ置き場係。5.1・5.2・5.4
  records.py                        記録読取係。5.3
  starts.py                         起点判定係。6.1
  session.py                        セッション構築係。6.2〜6.5
  search.py                         セッション検索係。7.1
  overview.py                       セッション概観係。7.2
  detail.py                         作業区間詳細係。7.3
  failures.py                       却下エラー抽出係。7.4
  file_history.py                   ファイル逆引き係。7.5
  paging.py                         結果分量係。8 章
agents/log-investigator.md          調査係（Subagent）。10 章
```

- Skill の名前は `recall`（思い出す）とする。人が呼ぶときは `/cc-hindsight:recall` になる。Claude は、Skill の description で使う場面を見分けて呼ぶ（[§9.1][dl-4kyjf4]）
- 1 つの係を 1 つのモジュールにする。係の境界とファイルの境界を一致させ、テストを係ごとに書けるようにするためである
- 窓口係（Script）だけを実行する。ほかのモジュールは、窓口係から import する

### 2.2 利用ライブラリ <!-- dl-d34bd0 -->

- Python 3.9 以上の標準ライブラリだけを使う（`json`・`pathlib`・`argparse`・`datetime`・`difflib`・`hashlib`・`base64`・`subprocess`）。理由は 3 つある。plugin を入れるだけで動き、依存の導入が要らない。macOS の標準の `python3`（3.9）で動く。ネットワークを使うライブラリを持ち込まず、会話ログの内容を外部へ送らないことを、依存の面からも保つ（dl-51f5dj、dl-yfwr4m）
- git リポジトリのルートは、`git` コマンドを `subprocess` で呼んで求める（[§5.1][dl-vvgpnt]）。使うのは `git rev-parse` だけで、読むだけの操作である。git 2.31 以上を前提にする（`--path-format=absolute` を使うため）
- Claude Agent SDK のセッション読み取り関数は使わない。最後の compact より後の会話しか返さず（[ログ仕様 §10.1][dl-wt40em]）、compact より前の記録も読む要件（dl-148rhs）を満たせないためである

## 3. 窓口係（Script）の呼び出し <!-- dl-e4vj8y -->

窓口係（Script）は M-01（[DES-106 §7][dl-nttdhc]）の契約を、次のコマンドで実現する。

```text
python3 "${CLAUDE_SKILL_DIR}/scripts/log_reader.py" <機能> [機能の指定] [共通の指定]
```

| 機能 | 実現する係 | 基本設計 |
| ---- | ---------- | ------- |
| `search` | セッション検索係 | [DES-106 §5.3][dl-1sjahr]、[DES-106 §7][dl-nttdhc] の M-13 |
| `overview` | セッション概観係 | [DES-106 §5.4][dl-x8e7rj]、[DES-106 §7][dl-nttdhc] の M-15 |
| `detail` | 作業区間詳細係 | [DES-106 §5.5][dl-h08pqy]、[DES-106 §7][dl-nttdhc] の M-17 |
| `failures` | 却下エラー抽出係 | [DES-106 §5.6][dl-fbxn24]、[DES-106 §7][dl-nttdhc] の M-19 |
| `file-history` | ファイル逆引き係 | [DES-106 §5.7][dl-bww261]、[DES-106 §7][dl-nttdhc] の M-21 |

### 3.1 共通の指定 <!-- dl-ercxrs -->

| 指定 | 内容 | 使える機能 |
| ---- | ---- | ---------- |
| `--all-repos` | すべての[リポジトリ別ログ]を対象にする。指定しなければ、今の作業ディレクトリの[リポジトリ別ログ]だけを対象にする（dl-4bpaqz） | search、failures、file-history |
| `--exclude-current` | 今のセッションを対象から除く。今のセッションは、Claude Code が窓口係（Script）の環境に渡す環境変数 `CLAUDE_CODE_SESSION_ID` で知る。無いときは除かず、`notes` に知らせる。除いたセッションの識別子を `conditions.excluded_session` に出す（除かないときは `null`） | search、failures、file-history |
| `--since <時点>`、`--until <時点>` | 期間。`YYYY-MM-DD`（その日の始まり・終わり、手元の時刻）、ISO 8601 の日時、`<N>d`（今から N 日前）のいずれか。両端を含む | search、failures、file-history |
| `--count-only` | 量の見積りだけを返し、内容は返さない（[§8.2][dl-a3v687]、dl-4bpaqz） | すべて |
| `--cursor <続きの指定>` | 前の結果の続きを返す（[§8.3][dl-8hc5bm]、dl-4bpaqz） | すべて |
| `--full` | 長い[ツール呼び出し記録]の入力・結果・差分を省略しない（[§8.1][dl-c42g1a]、dl-gn3he5）。省略する値は detail の結果にしか無い | detail |

- セッションの識別子は、先頭の 8 文字以上で指定できる。一致が複数あれば、指定の誤りとして候補を返す（[§3.7][dl-jae3ma]）
- `overview` と `detail` はセッションの識別子で指定するので、すべての[リポジトリ別ログ]から探す。`--all-repos`・期間は受け付けない（[DES-106 §5.1][dl-1hxvfj]）

### 3.2 探す <!-- dl-fpn87s -->

```text
log_reader.py search [--keyword <語>]... [--any-keyword] [--include-tools] [--session <セッションの識別子>] [共通の指定]
```

- `--session` は、そのセッションの中だけを探し、一致した[起点区切りの作業区間]のすべてを返す（[§4.2][dl-6jfhy5]、dl-am5t6w）。`--keyword` が無ければ指定の誤りにする。指定が無いと全部の作業区間の一覧になり、overview と重なるためである。`--all-repos` は併用できない。セッションは、`--session` の `failures`（[§3.5][dl-90860d]）と同じく、すべての[リポジトリ別ログ]から探す

- `--keyword` の値は、空白（半角・全角）で語に分ける。繰り返して指定した語も合わせる。すべての語を含むものだけを一致とする（[§7.1][dl-a7vvnw]、dl-am5t6w）
- `--any-keyword` は、どれか 1 つの語を含むものを一致とする。`conditions.keyword_mode` は、指定したとき `any`、しないとき `all` である（[§7.1][dl-a7vvnw]、dl-am5t6w）
- `--include-tools` は、キーワードの検索対象に[ツール呼び出し記録]の入力と結果を加える（dl-am5t6w）
- キーワードを省略したときは、期間と[リポジトリ別ログ]だけで探す（dl-am5t6w）

### 3.3 全体を見る <!-- dl-8h7fy5 -->

```text
log_reader.py overview <セッションの識別子> [--sections <N>|<A>-<B>] [--count-only] [--cursor <続きの指定>]
```

- 入力はセッションの識別子と、[起点区切りの作業区間]の範囲である（dl-t0fcws）
- `--sections` は、返す[起点区切りの作業区間]を、[§6.2][dl-e97mrs] の番号の範囲で絞る。`N` は 1 つ、`A-B` は A から B まで（両端を含む）である。1 以上で A ≦ B でなければ、指定の誤り（`bad_arguments`）にする。範囲に[起点区切りの作業区間]が無いときは、0 件と、そのことの知らせ（`notes`）を返す。省略したときは、すべてを返す

### 3.4 詳しく見る <!-- dl-y3tkrg -->

```text
log_reader.py detail <セッションの識別子> <起点区切りの作業区間の識別子> [--neighbors] [--subagents] [--talk-only] [--keyword <語>]... [--any-keyword] [--full] [--count-only] [--cursor <続きの指定>]
```

- `--talk-only` は、会話の項目だけを返す（[§7.3][dl-bs341n]、dl-keqn20）
- `--keyword` と `--any-keyword` は、語を含む項目だけを返す。語の分け方は search（[§3.2][dl-fpn87s]）と同じである（dl-keqn20）

- [起点区切りの作業区間]の識別子は、[§6.2][dl-e97mrs] の番号である（dl-keqn20）
- `--neighbors` は、前後の[起点区切りの作業区間]を加える。`--subagents` は、その[起点区切りの作業区間]で起動した Subagent の記録を加える（dl-keqn20）

### 3.5 ツール呼び出し却下記録とツール呼び出し実行エラー記録を抽出する <!-- dl-90860d -->

```text
log_reader.py failures [--session <セッションの識別子>] [--kind denied|error|both] [--tool <ツール名>] [共通の指定]
```

- `--kind` の既定は `both` である（dl-4z32bx）
- `--tool` は、ツール名と完全に一致するものに限る。英字の大文字と小文字は区別しない（dl-4z32bx）
- `--session` を指定したときは、すべての[リポジトリ別ログ]からそのセッションを探し、そのセッションだけを見る。`--all-repos` は併用できない。セッションの識別子はすべての[リポジトリ別ログ]で一意なので、今の[リポジトリ別ログ]に限ると、別のリポジトリのセッションを指したときに理由の分からない 0 件になるためである（[DES-106 §5.1][dl-1hxvfj]、dl-4z32bx）

### 3.6 逆引きする <!-- dl-tyxee3 -->

```text
log_reader.py file-history <ファイル> [--include-reads] [共通の指定]
```

- ファイルは、絶対パスか、今の作業ディレクトリからの相対パスで指定する（dl-vcsbz0）
- `--include-reads` は、読み取りも含める。既定は変更だけである（dl-vcsbz0）

### 3.7 終了コードと失敗の返し方 <!-- dl-jae3ma -->

| 終了コード | 意味 | 標準出力 |
| ---------- | ---- | -------- |
| 0 | 結果を返した。0 件、見つからない、続きの指定が使えない、を含む | [§4][dl-czwz78]の結果 |
| 1 | 回復不能。会話ログの置き場（`projects/`）が読めない（dl-sk2mvj） | `{"error": {"kind": "projects_unreadable", "path": …, "message": …}}` |
| 2 | 指定の誤り（未知の機能・指定、日時の形式、識別子が複数に一致、別の条件の続きの指定 等） | `{"error": {"kind": …, "message": …, "candidates": […]}}` |

- 0 件と見つからないことは、エラーにしない（dl-sk2mvj、dl-tjp69f、dl-wf34hn、dl-gn3he5、dl-1tcv0s、dl-6wnk0v）
- 失敗のときの出力は 2,000 字以内にする。Claude Code は、失敗した Bash の出力を約 10,000 字で抜粋にするためである（[§1][dl-9qbw7g]）。`candidates` は 10 件までにする

## 4. 結果の構造 <!-- dl-czwz78 -->

結果は、1 つの JSON オブジェクトを標準出力に書く（`ensure_ascii=False`、改行なし）。JSON にする理由は 2 つある。識別子を写し間違えずに次の呼び出しへ渡せる。調査係（Subagent）も同じ形で読める。日時は手元の時刻の ISO 8601（時差付き）で出す。

### 4.1 共通の外枠 <!-- dl-y8bmeq -->

```json
{
  "function": "search",
  "status": "ok",
  "conditions": {"repo_log": "/path/to/repo", "since": "2026-12-01", "keywords": ["doc-link"]},
  "quantity": {"items": 42, "sections": 57},
  "items": [],
  "next_cursor": "eyJ2IjoxLC4uLn0",
  "omitted_fields": 3,
  "skipped": {
    "unreadable_files": [{"path": "…", "reason": "PermissionError"}],
    "unreadable_file_count": 1,
    "bad_lines": 2,
    "unreadable_plan": null
  },
  "notes": []
}
```

| 項目 | 内容 |
| ---- | ---- |
| `function` | 機能 |
| `status` | `ok`、`not_found`（指定したセッション・[起点区切りの作業区間]が無い。dl-wf34hn、dl-gn3he5）、`cursor_stale`（続きの指定が使えない。[§8.3][dl-8hc5bm]）のいずれか |
| `conditions` | 解釈した条件。既定で補った値（今の[リポジトリ別ログ]など）も入れる。Claude が、どの範囲を見た結果かを確かめられるようにするため |
| `quantity` | 量の見積り（[§8.2][dl-a3v687]）。結果の全体の量で、このページの量ではない（dl-4bpaqz） |
| `items` | このページの内容（[§4.2][dl-6jfhy5]〜[§4.6][dl-w9cf33]）。`--count-only` のときは無い |
| `next_cursor` | 続きの指定（[§8.3][dl-8hc5bm]）。残りが無ければ `null` |
| `omitted_fields` | 省略した長い値の数（[§8.1][dl-c42g1a]）。0 でなければ、`--full` で全体を得られる |
| `skipped` | 読み飛ばしの報告（dl-sk2mvj）。読めなかったファイル（20 件まで。件数は `unreadable_file_count`）、JSON として読めなかった行の数、読めなかった計画ファイル（パスと理由） |
| `notes` | 結果の読み方に関わる知らせ（git が無いので作業ディレクトリごとに束ねた、Subagent ログの帰属を時刻で決めた 等） |

### 4.2 探すの結果 <!-- dl-6jfhy5 -->

`items` の 1 件は、1 つのセッションである。記録が新しいセッションを先にする（dl-fa3kgw）。

```json
{
  "session_id": "0f6c2d1e-8a4b-4c3d-9e2f-1a2b3c4d5e6f",
  "repo_log": "/path/to/repo",
  "period": {"first": "2026-12-11T10:02:11+09:00", "last": "2026-12-16T18:21:00+09:00"},
  "title": "…",
  "title_source": "custom",
  "title_matched": false,
  "matched_sections": [
    {"section": 12, "timestamp": "…", "source": "response", "excerpt": "…"}
  ],
  "matched_section_count": 7,
  "matched_section_numbers": [12, 15, 31, 40, 41, 77, 80]
}
```

- `title_source` は `custom`（利用者が付けた）、`ai`（自動生成）、`first_prompt`（最初の[人手入力プロンプト]の冒頭 80 字）のいずれか（dl-fa3kgw）
- キーワードを指定したときだけ、`title_matched`・`matched_sections`・`matched_section_count`・`matched_section_numbers` を付ける。セッションのタイトルに一致したときは `title_matched` を `true` にする（dl-fa3kgw）
- キーワードを指定せず期間を指定したときは、`matched_section_count` と `matched_section_numbers` だけを付ける。期間内の会話系の記録を持つ[起点区切りの作業区間]の数と番号である（dl-fa3kgw）
- `matched_sections` は、一致した[起点区切りの作業区間]を、番号の小さい順に 5 件まで出す。件数の全体は `matched_section_count` に出す。`source` は一致した箇所の種類（`prompt`（[人手入力プロンプト]）、`answer`（質問への回答）、`response`、`compact_summary`、`subagent`、`tool`）、`excerpt` は一致した箇所の前後 60 字ずつ（改行は空白にする）である（dl-fa3kgw）
- `matched_section_numbers` は、一致した[起点区切りの作業区間]の番号のすべてを、小さい順に出す。抜粋の無い 6 件目以降も、番号から[詳しく見る][dl-y3tkrg]へ進めるようにするため（dl-fa3kgw）
- `matched_sections` の `timestamp` は[起点区切りの作業区間]の始まりの日時である。期間を指定したときは、期間の始まりより前になることがある（[§7.1][dl-a7vvnw]）。`period` は、期間の指定によらず、セッションの記録がある期間の全体である

`--session` を指定したときは、`items` の 1 件を、一致した[起点区切りの作業区間]の 1 つ（`section`・`timestamp`・`source`・`excerpt`）にし、番号の順にすべて返す。セッションのことは、外枠に `session`（`session_id`・`repo_log`・`period`・`title`・`title_source`・`title_matched`）として加える（dl-fa3kgw）。項目を作業区間にするのは、1 つのセッションの抜粋の並びを 1 件の項目に入れると、長いセッションで 1 回の出力の上限（[§8.1][dl-c42g1a]）で切り分けられないためである。

### 4.3 全体を見るの結果 <!-- dl-pk8wvs -->

`items` の 1 件は、1 つの[起点区切りの作業区間]である。番号の順に並べる。セッションのことは、外枠に `session` として加える（dl-et400r）。

```json
{
  "session": {
    "session_id": "…", "repo_log": "…", "period": {"first": "…", "last": "…"}, "title": "…",
    "compactions": [{"section": 40, "trigger": "auto"}],
    "prs": [{"number": 12, "url": "…", "repository": "…"}],
    "continued_in": null,
    "plan": {"status": "present", "path": "…/plans/xxx.md", "content": "…"},
    "ending": "…",
    "section_count": 157
  },
  "items": [
    {
      "section": 1, "timestamp": "…",
      "start": {"kind": "人手入力プロンプト", "command": null, "head": "…"},
      "tools": {"Bash": 5, "Edit": 2},
      "changed_files": ["specs/log-reader/design/DES-106_log_reader_basic_design.md"],
      "denied": 0, "errors": 1,
      "subagents": [{"type": "Explore", "description": "…"}]
    }
  ]
}
```

- `section_count` は、そのセッションの[起点区切りの作業区間]の数のすべてである。`--sections` で絞っても変わらない。`items` と `quantity` は、絞った範囲の分である（dl-t0fcws）
- `start.command` は、スラッシュコマンドの実行（[§6.1][dl-fjpbck] の 3）のときのコマンドの名前（`/recall` 等）、それ以外は `null` である。そのときの `head` は、タグを除いて「名前 引数」の形にした文の冒頭である（dl-et400r）
- `start.kind` は[作業区間の起点]の種類（[§6.1][dl-fjpbck]）、`head` は[作業区間の起点]の本文の冒頭 200 字である。[人手入力プロンプト]でない[作業区間の起点]にも `head` を付ける。種類だけでは、どのエージェントからのメッセージか分からないためである（dl-et400r）
- `tools` は、その[起点区切りの作業区間]の[ツール呼び出し記録]のツールごとの件数である。[§6.4][dl-6dryxy] で属させた Subagent ログの分も含める（dl-et400r）
- `changed_files` は、実行された（[ツール呼び出し却下記録]でも[ツール呼び出し実行エラー記録]でもない）変更のツール（[§7.5][dl-q48gkf] の表）のファイルである。[リポジトリ別ログ]のルートの下ならルートからの相対パス、それ以外は絶対パスで出す。Subagent ログの分も含める（dl-et400r）
- `denied`・`errors` は、[ツール呼び出し却下記録]と[ツール呼び出し実行エラー記録]の件数である。Subagent ログの分も含める（dl-et400r）
- `subagents` は、起動した Subagent の種類と説明（`Agent` ツールの入力の `subagent_type` と `description`）である（dl-et400r）
- `compactions` は、compact が起きた位置（compact の境界の記録を含む[起点区切りの作業区間]の番号）ときっかけ（`auto`・`manual`）である（dl-et400r）
- `prs`・`continued_in` は、記録があるときだけ値を持つ（dl-et400r）
- `plan.status` は `present`（内容を `content` に入れる）、`absent`（計画ファイル名の記録があるがファイルが無い）、`unreadable`（あるのに読めない。`skipped.unreadable_plan` にも出す）、`none`（計画ファイル名の記録が無い）のいずれかである。読めない場合と無い場合を分ける（dl-et400r、dl-sk2mvj）。`content` は最初のページにだけ入れる。1 回の出力の上限を超えるときは、[§8.1][dl-c42g1a] の 4 のとおり分けて返す
- `ending` は、最後の[起点区切りの作業区間]の、Claude の最後の応答の冒頭 300 字である（dl-et400r）
- compact より前の[起点区切りの作業区間]も番号の順に含める（dl-et400r）

### 4.4 詳しく見るの結果 <!-- dl-1ayk1s -->

`items` の 1 件は、記録の 1 つの項目である。記録の順に並べる（dl-sby9mb）。

```json
{"section": 12, "seq": 0, "kind": "start", "start_kind": "人手入力プロンプト", "command": null, "text": "…"}
{"section": 12, "seq": 1, "kind": "response", "text": "…"}
{"section": 12, "seq": 2, "kind": "tool", "tool_use_id": "toolu_…", "name": "Edit",
 "input": {"file_path": "…", "replace_all": false}, "diff": "@@ -10,3 +10,4 @@\n …",
 "status": "ok", "result": "…"}
{"section": 12, "seq": 3, "kind": "tool", "name": "Bash", "input": {"command": "…"},
 "status": "denied", "denial_reason": "権限ルールによる拒否", "result": "…"}
{"section": 12, "seq": 4, "kind": "subagent_prompt", "agent": {"id": "…", "type": "Explore", "description": "…"},
 "text": "…"}
```

| `kind` | 内容 |
| ------ | ---- |
| `start` | [作業区間の起点]。`start_kind`（[§6.1][dl-fjpbck] の判定の結果）、スラッシュコマンドの名前 `command`（[§6.1][dl-fjpbck]。スラッシュコマンドの実行でなければ `null`）と本文 `text`（記録のとおり。省略しない）（dl-sby9mb） |
| `subagent_prompt` | Subagent への指示。Subagent ログの最初の、ツールの結果でない `user` の記録の本文 `text`（省略しない）。[作業区間の起点]ではなく、新しい[起点区切りの作業区間]を始めない（dl-sby9mb、dl-keqn20） |
| `queued_prompt` | 作業中の発言。`input_kind`（[§6.1][dl-fjpbck] の種類）と本文 `text`（省略しない）。[作業区間の起点]ではない（dl-sby9mb） |
| `response` | Claude の応答の本文（省略しない）。同じ応答の text ブロックを 1 つにまとめる（dl-sby9mb） |
| `tool` | [ツール呼び出し記録]。`name`、`input`、`diff`、`status`（`ok`・`denied`・`error`・`no_result`）、`denial_reason`（[ツール呼び出し却下記録]のとき）、`result`（結果の本文。[ツール呼び出し実行エラー記録]のときはその文面）（dl-sby9mb） |
| `compact_summary` | compact で作られた要約の本文 |

- ファイルの変更（[§7.5][dl-q48gkf] の表の変更のツール）は、`diff` に変更前後の差分を入れる。差分を作れたときは、入力の `old_string`・`new_string`・`edits`（`MultiEdit`）・`content`（`Write` の更新）を `input` から外す。差分で足り、同じ内容を 2 度出さないためである。差分を作れなかったときは、入力をそのまま残す（[§7.3][dl-bs341n]、dl-sby9mb）
- `agent` は、Subagent ログの記録にだけ付く。`--subagents` のときに、起動した `Agent` の `tool` の項目の直後に、その Subagent の項目を記録の順に並べる（dl-sby9mb）
- `--neighbors` のときは、前と後の[起点区切りの作業区間]の項目も並べる。`section` で区別できる（dl-keqn20）
- `--keyword` を指定したときは、項目に `excerpt`（一致した箇所の前後 60 字ずつ。改行は空白にする）を加える。省略される長い値の中で一致しても、箇所が分かるようにするため（dl-keqn20）。`seq` は、絞る前の番号のままにする
- 外枠に `session_id`、`section`（指定した番号）、`section_count`（そのセッションの[起点区切りの作業区間]の数）を加える。見つからないとき（dl-gn3he5）は `status` を `not_found` にし、`notes` に `起点区切りの作業区間 N はありません（1〜M）` と書く

### 4.5 抽出の結果 <!-- dl-s72cn2 -->

`items` の 1 件は、1 つの[ツール呼び出し却下記録]か[ツール呼び出し実行エラー記録]である。新しいものを先にする。1 件ずつ出し、まとめない（dl-exthaf）。

```json
{
  "session_id": "…", "section": 31, "timestamp": "…",
  "agent": null,
  "tool": "Bash", "input_head": "sed -i '' …",
  "kind": "denied", "reason": "自動モードによる遮断",
  "followup": {"kind": "tool", "head": "Edit: {\"file_path\": …}"}
}
```

- `input_head` は入力の冒頭 300 字である。`Bash` は `command` の値、それ以外は入力の JSON 文字列から取る（dl-exthaf）
- `kind` は `denied` か `error` である。`denied` のときは `reason` に理由（[§6.3][dl-6kv835] の名前、知らない値は記録された値）、`error` のときは `error_text` に文面の冒頭 1,000 字を入れる（dl-exthaf）
- `followup` は直後の対処（[§7.4][dl-jnfnc5]）。無ければ `null`（dl-exthaf）
- `agent` は、Subagent ログの記録のとき、その Subagent の種類と説明である（dl-4z32bx）

### 4.6 逆引きの結果 <!-- dl-w9cf33 -->

`items` の 1 件は、そのファイルを扱った 1 つの[ツール呼び出し記録]である。新しいものを先にする（dl-g855yb）。

```json
{
  "session_id": "…", "section": 8, "timestamp": "…",
  "agent": null,
  "operation": "edit", "path": "/path/to/repo/specs/…/DES-106_log_reader_basic_design.md",
  "added": 4, "removed": 1,
  "start": {"kind": "人手入力プロンプト", "command": null, "head": "…"}
}
```

- `operation` は `create`（作成）、`edit`（編集）、`read`（読み取り）のいずれか（dl-g855yb）
- `added`・`removed` は変更のときだけ付ける（[§7.5][dl-q48gkf]、dl-g855yb）
- `start` は、その[起点区切りの作業区間]の[作業区間の起点]の種類、スラッシュコマンドの名前、冒頭 200 字である。形は [§4.3][dl-pk8wvs] の `start` と同じ（dl-g855yb）
- 差分そのものは出さない。[詳しく見る][fnc-107]で得る（dl-6wnk0v）

## 5. 読み取り <!-- dl-xfr8tp -->

### 5.1 置き場とリポジトリ別ログの束ね方 <!-- dl-vvgpnt -->

ログ置き場係の M-02・M-03・M-06（[DES-106 §7][dl-nttdhc]）を、次のように実現する。

1. 設定のディレクトリを、環境変数 `CLAUDE_CONFIG_DIR` があればその値、無ければ `~/.claude` とする。会話ログの置き場はその下の `projects/`、計画ファイルの置き場は `plans/` である（dl-wny0bb）
2. `projects/` が無い、または一覧を読めないときは、終了コード 1 で止まる。M-02 と M-29（[DES-106 §7][dl-nttdhc]、[§5.2][dl-z9b4tw]）のどちらで起きても同じである（[§3.7][dl-jae3ma]、dl-sk2mvj）
3. まず、ディレクトリ名が今のリポジトリのパスに対応するディレクトリを、記録の `cwd` に関係なく、今の[リポジトリ別ログ]に入れる。今のリポジトリのパスは、窓口係（Script）の作業ディレクトリ・その作業ツリーの最上位・本体のルート・`git worktree list --porcelain` が示す作業ツリーである。対応は、パスの英数字以外の文字を `-` に置き換えた名前と一致すること、と判定する。その名前が 200 文字を超えるときは、先頭 200 文字に `-` を続けた形で始まることで判定する。Claude Code は、起動したディレクトリのパスからこの名前を作って会話ログを置く（[ログ仕様 §1.3][dl-6vb4vk]）。そのため、リポジトリとその会話ログのディレクトリを改名すると、記録の `cwd` には古いパスが残り、`cwd` だけで束ねると今のリポジトリのログが見えなくなる。それを防ぐためにこの判定を先に行う。変換で情報が落ちるので（`/` と `_` がどちらも `-` になる）、別のパスが同じ名前になる誤りはありうるが、受け入れる
   - 残りのディレクトリでは、代表の作業ディレクトリを決める。ディレクトリ直下の会話ログ（`*.jsonl`）を、更新日時の新しい順に開き、`cwd` を持つ最初の記録の値を取る。ディレクトリ名からは元のパスに戻せないためである（[ログ仕様 §1.3][dl-6vb4vk]）。`cwd` が見つからないディレクトリは、ディレクトリ名を代表にして、それだけで 1 つの[リポジトリ別ログ]にする
4. 代表の作業ディレクトリから、git リポジトリの本体のルートを求める（下の「ルートの求め方」）。求まったら、そのルートを[リポジトリ別ログ]の識別に使う。求まらなければ、作業ディレクトリそのものを使う（[用語集][gls-001]の[リポジトリ別ログ]）
5. 識別が同じディレクトリを、1 つの[リポジトリ別ログ]に束ねる。1 つのディレクトリは 1 つの代表しか持たないので、1 つの[リポジトリ別ログ]にだけ入る（[DES-106 §7][dl-nttdhc] の M-03 の事後条件）
6. 今の[リポジトリ別ログ]は、窓口係（Script）の作業ディレクトリ（`os.getcwd()`）から同じ方法で求める（dl-4bpaqz）

**ルートの求め方**（[DES-106 §7][dl-nttdhc] の M-06）

- 作業ディレクトリが今もあれば、そこで `git -C <dir> rev-parse --path-format=absolute --git-common-dir --show-toplevel` を実行する。1 行目の共通ディレクトリの名前が `.git` なら、その親を本体のルートにする。名前が `.git` でなければ（submodule の中など）、2 行目の作業ツリーの最上位を本体のルートにする。worktree の作業ディレクトリでも、共通ディレクトリは本体の `.git` を指すので、本体のルートが求まる（[DES-106 §7][dl-nttdhc] の M-06 の事後条件）。2 行目は作業ツリーの最上位（worktree ではその worktree の最上位）で、[§7.5][dl-q48gkf] で使う
- 作業ディレクトリが今は無いとき（worktree を消した等）は、残っている最も近い親ディレクトリで同じコマンドを実行する。本体の中に作った worktree（例: `<本体>/.claude/worktrees/<名前>`）は、これで本体に束ねられる。親でも求まらなければ、作業ディレクトリごとに 1 つにする。消えた作業ディレクトリが、本体の外の、別の git リポジトリの中にあった場合は、その別のリポジトリに束ねられる。この誤りは、作業ディレクトリが消えていて確かめる手段が無いので、受け入れる
- `git` が無い、または失敗したときは、求まらないとして扱う。`git` が無いときは `notes` に知らせる
- 結果は、1 回の呼び出しの中で作業ディレクトリごとに覚え、同じ作業ディレクトリで `git` を 2 度呼ばない

### 5.2 セッションのファイルの列挙 <!-- dl-z9b4tw -->

ログ置き場係の M-04・M-29（[DES-106 §7][dl-nttdhc]）を、次のように実現する。

- [リポジトリ別ログ]の各ディレクトリの直下の `*.jsonl` を、メインセッションの会話ログとする。セッションの識別子はファイル名（拡張子を除く）である（[ログ仕様 §1.4][dl-n1mgr6]）
- 各セッションに、`<セッションの識別子>/subagents/agent-<ID>.jsonl`（Subagent ログ）、`agent-<ID>.meta.json`（Subagent のメタデータ）、`<セッションの識別子>/custom-title.json`（セッションのタイトル）を付ける（dl-148rhs）
- セッションの識別子で指定されたとき（[DES-106 §7][dl-nttdhc] の M-29）は、すべてのディレクトリから `<識別子>*.jsonl` を探す。8 文字以上の先頭で一致を探し、1 つなら採り、複数なら指定の誤りにする（[§3.7][dl-jae3ma]）。無ければ「無い」を返し、呼び出し元の係が `not_found` にする
- 期間の始まりが指定されたときは、会話ログと Subagent ログの更新日時の最大が、期間の始まりより前のセッションを、開かずに除く。記録はファイルに追記されるので、ファイルの中の記録の日時は、ファイルの更新日時を超えないためである
- 自動で削除されたセッションは、ファイルが無いので列挙されない（dl-yfwr4m、dl-qjwppn、dl-bcx8r5、dl-qxs086、dl-5fswm1）
- ディレクトリが読めないときは、`skipped.unreadable_files` に加え、残りを列挙する（dl-sk2mvj）

### 5.3 記録の読み取りと使う種類・項目 <!-- dl-9pk3ez -->

記録読取係の M-07・M-08・M-09（[DES-106 §7][dl-nttdhc]）を、次のように実現する。

1. ファイルを読み取り専用で開く（`encoding="utf-8"`、`errors="replace"`）。開けない・読めない（`OSError`）ときは、空の並びを返し、`skipped.unreadable_files` に加える（dl-sk2mvj）
2. 1 行ずつ、下の表の種類の印（`"type":"<種類>"`。コロンの後の空白の有無を問わない）を含むかを見る。含まない行は、表の種類の記録ではありえないので、JSON として読まずに捨てる。空でなければ捨てた記録に数え、`skipped.bad_lines` には数えない。会話ログの約 6 割（バイト数）は、表に無い種類（`attachment`・`api-request-blob` 等）の記録であり、それを JSON として読まずに済ませるためである（[§5.5][dl-9avg39]）
3. 印を含む行を `json.loads` で読む（UTF-8 として読めないバイトは置き換える）。読めない行、JSON のオブジェクトでない行は捨てて、`skipped.bad_lines` に数える。実行中のセッションの末尾の書きかけの行も、ここで捨てられる（dl-sk2mvj、[DES-106 §6][dl-t53ney] の会話ログ）
4. 記録の `type` が下の表に無ければ、捨てる。表にある種類は、表の項目だけを新しい辞書に写して返す。写さない項目は、後ろの係に渡らない（dl-4bpaqz）
5. 写すかどうかは、記録の種類と項目の名前だけで決める。値の内容は見ない。会話の本文は、写すときに変えない（dl-4bpaqz）

**使う種類と項目**

| 記録の種類 | 写す項目 |
| ---------- | -------- |
| すべての種類に共通 | `type`、`uuid`、`parentUuid`、`timestamp`、`sessionId`、`isSidechain`、`agentId`、`cwd`、`slug` |
| `user` | `isMeta`、`isCompactSummary`、`promptSource`、`origin.kind`、`origin.handback`、`turnOrigin`、`toolDenialKind`、`sourceToolAssistantUUID`、`message.content`（下の「本文のブロック」のとおり）、`toolUseResult` の `type`・`filePath`・`structuredPatch`・`agentId`（`toolUseResult` がオブジェクトのときだけ） |
| `assistant` | `message.id`、`message.content`（下の「本文のブロック」のとおり）、`apiBlockIndex` |
| `system` | `subtype` が `compact_boundary` のときだけ、`subtype`、`compactMetadata.trigger` |
| `attachment` のうち、`attachment.type` が `queued_command` で `commandMode` が `prompt` のもの（Claude の作業中に入力された発言。以下「作業中の発言」） | `origin.kind`、`origin.handback`、`prompt`（`message.content` として写す）。写した記録の種類は `queued_command` とする |
| `custom-title` | `customTitle` |
| `ai-title` | `aiTitle` |
| `pr-link` | `prNumber`、`prUrl`、`prRepository` |
| `continued-in` | `continuedInSessionId` |

**本文のブロック**

| ブロック | 写す項目 |
| -------- | -------- |
| 文字列の `content` | そのまま |
| `text` | `type`、`text` |
| `tool_use` | `type`、`id`、`name`、`input` |
| `tool_result` | `type`、`tool_use_id`、`is_error`、`content`（文字列はそのまま。配列は `text` ブロックの `text` だけを写し、画像は `"[画像]"` に置き換える） |
| `image` | `"[画像]"` に置き換える |
| `thinking` とそれ以外 | 捨てる |

作業中の発言は、この付加情報にしか残らないので読む。ただし、同じ本文の `user` の記録（compact の要約を除く）が日時の差 5 秒未満にある場合は、重ねて出さないように除く（セッション構築係が行う）。

Subagent のメタデータ（`.meta.json`）は `agentType`・`description`・`toolUseId`・`parentAgentId` を、`custom-title.json` は `customTitle` を写す。

- [ログ仕様 §9][dl-vy77mk] の項目（`api-request` 系・`session-owner`・`bridge-session` の記録、付加情報の `credential_org`・`prompt_snapshot`）は、表に無いので写らない。付加情報（`attachment`）の記録は、作業中の発言のほかは、どの機能も使わないので捨てる（[DES-106 §2][dl-8gmed2] の S-20）。タスク完了の通知（`commandMode` が `task-notification`）も捨てる
- 知らない種類の記録と、表に無い項目も写らない。止まらずに残りを読む（dl-4bpaqz、[DES-106 §2][dl-8gmed2] の S-18）
- 画像のデータと `thinking` を捨てるのは、どの機能の結果にも使わず、量だけが大きいためである。`thinking` は応答の本文ではない（dl-sby9mb）

### 5.4 計画ファイル <!-- dl-xxdm55 -->

ログ置き場係の M-05（[DES-106 §7][dl-nttdhc]）を、次のように実現する。

- セッションの会話系の記録の `slug` の最初の値を計画ファイル名にし、`plans/<slug>.md` を読む（[ログ仕様 §4][dl-p2v9em]）
- `slug` が無ければ `none`、ファイルが無ければ `absent`、あるのに開けない・UTF-8 として読めないときは `unreadable` を返す。`unreadable` のときは、`skipped.unreadable_plan` にパスと理由を入れる（dl-sk2mvj、dl-et400r）
- 内容は、伏せ字にせず、そのまま返す（dl-4bpaqz）

### 5.5 事前の絞り込み<!-- dl-9avg39 -->

探す・抽出・逆引き（[§3.2][dl-fpn87s]・[§3.5][dl-90860d]・[§3.6][dl-tyxee3]）は、セッションを組み立てる前に、そのセッションのファイル（会話ログ・Subagent ログ・`custom-title.json`）をバイト列のまま読み、結果に入りえないセッションを除く。記録読取係が行い、ファイルの中身を後ろの係に渡さない。

| 機能 | 除くセッション |
| ---- | -------------- |
| 探す | `--keyword` のどれかの語を、どのファイルも含まない。`--any-keyword` のときは、どの語も、どのファイルも含まない（照らせない語が 1 つでもあれば除かない） |
| 抽出 | どのファイルも、`"is_error":true`（コロンの後に空白がある形を含む）と `"toolDenialKind"` のどちらも含まない |
| 逆引き | どのファイルも、指定したファイルの名前（パスの最後の要素）を含まない。ツールの入力のパスは、絶対パスでも相対パスでもファイルの名前を含むためである |

- 語とファイルの名前は、そのままの形と、JSON の文字列としてエスケープした形（`"`・`\` のエスケープ、非 ASCII を `\uXXXX` にした形。16 進は大文字と小文字の両方）のどれかがあれば、含むとする。書き手によって、非 ASCII をそのまま書くこともエスケープすることもあるためである
- 探すの照合は英字の大文字と小文字を区別しないので（[§7.1][dl-a7vvnw]）、語に ASCII の英字があるときは、ファイルの中身の ASCII の英字を小文字にしてから照らす。次の語では除かない（照らさずに組み立てる）: 大文字と小文字のある非 ASCII の文字を含む語（中身の小文字化が ASCII に限られるため）、画像の置き換えの文字列 `[画像]` の一部になる語（ファイルに書かれていないため）
- 読めないファイルがあるときは除かず、組み立てて、読み取りの係が `skipped` に報告する
- 除くのは結果に入りえないセッションだけなので、結果は除かない場合と同じである。除いたセッションの読めない行は `skipped.bad_lines` に数えない
- 照らすのは生のバイト列であり、索引もキャッシュも作らない（[§11][dl-49x4rr]）

## 6. セッションの組み立て <!-- dl-wgnmdx -->

セッション構築係の M-11・M-12（[DES-106 §7][dl-nttdhc]）を、[§6.1][dl-fjpbck]〜[§6.5][dl-t9m936] で実現する。1 回の呼び出しで、セッションを 1 つずつ組み立て、機能の結果に要る分だけを残して捨てる。最も大きいセッションも、メモリに全体を抱えずに済ませるためである。

### 6.1 作業区間の起点の判定 <!-- dl-fjpbck -->

起点判定係の M-10（[DES-106 §7][dl-nttdhc]）を、メインセッションの会話ログの `user` の記録に対して、次の順で判定する。最初に当てはまったものを採る（[ログ仕様 §5.1.2][dl-f2xn12]、[用語集][gls-001]の[作業区間の起点]）。判定した種類は、全体を見る・詳しく見る・逆引きの結果の[作業区間の起点]の種類になる（dl-et400r、dl-sby9mb、dl-g855yb）。

| 順 | 条件 | 結果 |
| -- | ---- | ---- |
| 1 | `isSidechain` が真、`isCompactSummary` が真、`toolUseResult` がある、`content` に `tool_result` がある、のいずれか | [作業区間の起点]でない |
| 2 | 本文が `<local-command-` で始まる（スラッシュコマンドの出力） | [作業区間の起点]でない |
| 3 | 本文が `<command-name>` か `<command-message>` で始まる | [人手入力プロンプト]（スラッシュコマンドの実行） |
| 4 | 本文が `[Request interrupted` で始まる | [作業区間の起点]でない（中断の通知） |
| 5 | `origin.kind` が `task-notification`、または `turnOrigin` が `task_notification` | [作業区間の起点]でない（タスク完了の通知） |
| 6 | `origin.handback` が真 | [作業区間の起点]でない（Subagent の報告） |
| 7 | `origin.kind` が `auto-continuation`、または `turnOrigin` が `auto_continuation` | 自動継続 |
| 8 | `origin.kind` が `peer`、または `turnOrigin` が `peer` | 他のエージェントからのメッセージ |
| 9 | `isMeta` が真、または `promptSource` が `system` | [作業区間の起点]でない（システムが差し込むメッセージ） |
| 10 | `origin.kind` が `human`、または `turnOrigin` が `human`、または `promptSource` が `typed`・`queued`・`suggestion_accepted` | [人手入力プロンプト] |
| 11 | `promptSource` が `sdk`、または `turnOrigin` が `sdk` | SDK からの入力 |
| 12 | `origin.kind` か `turnOrigin` に、上のどれでもない値がある | その値（知らない種類の[作業区間の起点]） |
| 13 | どの項目も無い | [人手入力プロンプト] |

- 本文は、`content` が文字列ならその値、配列なら `text` ブロックの `text` をつなげたものである
- 作業中の発言（[§5.3][dl-9pk3ez]）は、[作業区間の起点]にしない。届いた時点の[起点区切りの作業区間]に入れる。起点にすると、既にある[起点区切りの作業区間]の番号がずれる。種類は、`origin.kind` が無いか `human` なら[人手入力プロンプト]、`peer` なら他のエージェントからのメッセージ、それ以外は記録された値とする
- 4 を 13 より先に判定する。中断の通知（Esc 等で応答を止めたときに差し込まれる）は、`isMeta`・`promptSource`・`origin` のどれも持たないので、4 が無いと 13 で[人手入力プロンプト]になる（観測 291 件。[ログ仕様 §5.1.2][dl-f2xn12]）
- 5・6 は、そのセッションが始めた処理（バックグラウンドの処理、Subagent）の結果であり、新しい作業を始めない（[用語集][gls-001]）。6 を 8 より先に判定する。Subagent の報告は `origin.kind: peer` を持つためである（観測では `origin.kind: peer` の 2,685 件すべてが `origin.handback` を持つ）
- 7・8 を 9 より先に判定する。他のエージェントからのメッセージと自動継続には `isMeta: true` が付くためである（[ログ仕様 §5.1.2][dl-f2xn12]）。9 を先にすると、これらが起点にならない
- 13 は、`promptSource` と `origin` が付かない版の記録のためである。観測では、これらの項目が無く `isMeta` でもない入力は、Subagent への指示・スラッシュコマンド・その出力・`/compact` の入力だけだった。Subagent への指示は Subagent ログにしか無く、メインセッションでは判定しない。スラッシュコマンドとその出力は 2・3 で、中断の通知は 4 で分けている
- 3 の本文は、`<command-name>`（`/` で始まる名前）・`<command-message>`・`<command-args>` のタグだけでできている（観測 639 件すべて。タグの順は版によって異なる）。結果では、コマンドの名前を `command` に出し、`head` と検索の照合には「名前 引数」（引数が無ければ名前だけ）の形にした文を使う。タグのままでは冒頭が `<command-name>` で埋まり、何をしたかが読めないためである。タグの外に文がある・名前が無い本文は、形を変えない。詳しく見るの `text` は、記録のとおりに出す
- `coordinator` は 12 に当たり、記録された値のまま種類にする。[用語集][gls-001]の種類のどれに当たるかを、記録から確かめられないためである

### 6.2 起点区切りの作業区間と識別子 <!-- dl-e97mrs -->

M-12（[DES-106 §7][dl-nttdhc]）の分け方と、[起点区切りの作業区間]を指定し直すための識別子（dl-et400r、dl-keqn20、dl-exthaf、dl-g855yb）を、次のように実現する。

1. メインセッションの会話ログの記録を、ファイルの順（追記の順）に見る
2. [§6.1][dl-fjpbck] で[作業区間の起点]と判定した記録ごとに、新しい[起点区切りの作業区間]を始める。[作業区間の起点]でない記録は、直前の[起点区切りの作業区間]に入れる
3. 最初の[作業区間の起点]より前の記録は、最初の[起点区切りの作業区間]に入れる。[作業区間の起点]が 1 つも無く、会話系の記録があるときは、[作業区間の起点]の無い[起点区切りの作業区間]を 1 つ作る（`start.kind` は `null`）
4. [起点区切りの作業区間]の識別子は、1 から始まる番号（ファイルの中で何番目の[作業区間の起点]か）とする

番号が追記されても変わらない理由（[DES-106 §6][dl-t53ney] の[起点区切りの作業区間]の識別子）: 会話ログは追記だけで書き換えられないので、新しい[作業区間の起点]は必ず後ろに付き、既にある[作業区間の起点]の順番は変わらない。3 の[作業区間の起点]の無い[起点区切りの作業区間]は、後で[作業区間の起点]が付くと、その記録が最初の[起点区切りの作業区間]に入るので、番号 1 のまま続く。

番号にしたのは、Claude と調査係（Subagent）が写して渡しやすいからである。[作業区間の起点]の記録の `uuid`（36 字）より短く、セッションの識別子と組にすれば一意に決まる。

### 6.3 ツール呼び出し記録の対応づけと、ツール呼び出し却下記録・ツール呼び出し実行エラー記録の見分け <!-- dl-6kv835 -->

- `assistant` の `tool_use` ブロックを、出現の順に[ツール呼び出し記録]にする。後ろの `user` の `tool_result` を、`tool_use_id` が `tool_use.id` と一致するものに対応づける（[ログ仕様 §6.1][dl-41fjj2]）。同じ応答の複数のブロックは `message.id` で束ね、出現の順に並べる
- `tool_result` を持つ `user` の記録に `toolDenialKind` があれば、[ツール呼び出し却下記録]とする。理由は次の名前で示し、表に無い値は記録された値のまま示す（[用語集][gls-001]、dl-exthaf）

| `toolDenialKind` | 理由の名前 |
| ---------------- | ---------- |
| `permission-rule` | 権限ルールによる拒否 |
| `user-rejected` | 人による拒否 |
| `automode-blocked` | 自動モードによる遮断 |
| `automode-unavailable` | 自動モードが使えない |
| `interrupted` | 中断 |
| `cancelled` | 取り消し |

- [ツール呼び出し却下記録]でなく、`tool_result.is_error` が真なら、[ツール呼び出し実行エラー記録]とする。[ツール呼び出し却下記録]を先に判定するので、両者は重ならない（[用語集][gls-001]）
- 対応する `tool_result` が無い[ツール呼び出し記録]は、`status` を `no_result` にする（セッションが途中で終わった等）
- `toolDenialKind` が記録されない古い版では、実行されなかったツール呼び出しも、[ツール呼び出し実行エラー記録]として見分けられる。観測範囲（2.1.234 以降）では `toolDenialKind` が記録されているので、受け入れる
- Subagent ログの記録も、同じ方法で対応づけ、見分ける（dl-4z32bx、dl-vcsbz0）

### 6.4 Subagent ログの帰属 <!-- dl-6dryxy -->

M-12（[DES-106 §7][dl-nttdhc]）の「Subagent ログを起動した[起点区切りの作業区間]に属させる」を、次の順で実現する。最初に決まったものを採る（[用語集][gls-001]の[起点区切りの作業区間]、[DES-106 §2][dl-8gmed2] の S-22）。これにより、Subagent ログを探す・抽出する・逆引きする対象に含め、全体を見る・詳しく見る結果に、起動した[起点区切りの作業区間]のものとして出す（dl-148rhs、dl-sx49w4、dl-4z32bx、dl-vcsbz0、dl-et400r、dl-sby9mb）。

1. Subagent のメタデータの `toolUseId` と一致する `tool_use.id` を、メインセッションで探し、その[ツール呼び出し記録]を含む[起点区切りの作業区間]に属させる（[ログ仕様 §6.1][dl-41fjj2]）
2. メタデータが無い・読めないときは、メインセッションの `toolUseResult.agentId` が Subagent の ID と一致する `tool_result` を探し、対応する `tool_use` の[起点区切りの作業区間]に属させる
3. メタデータの `parentAgentId` があるとき（Subagent が起動した Subagent）は、親の Subagent の帰属をたどり、同じ[起点区切りの作業区間]に属させる
4. どれでも決まらないときは、Subagent ログの最初の記録の日時より前に始まった、最後の[起点区切りの作業区間]に属させる。`notes` に、時刻で決めた件数を知らせる

### 6.5 セッションのメタデータ <!-- dl-t9m936 -->

- タイトル: `custom-title.json` の `customTitle`、無ければ最後の `custom-title` の記録、無ければ最後の `ai-title` の記録、無ければ最初の[人手入力プロンプト]の冒頭 80 字（dl-fa3kgw、dl-et400r）。メタデータは同じセッションで何度も追記され、最後の値が最新である（[ログ仕様 §2][dl-ymkbaj]）
- PR: `pr-link` の記録を `prUrl` で重複を除いて、出現の順に並べる（dl-et400r）
- 続きのセッション: 最後の `continued-in` の `continuedInSessionId`（dl-et400r）
- compact の位置: `system` の `compact_boundary` の記録を含む[起点区切りの作業区間]の番号と、`compactMetadata.trigger`（dl-et400r）
- 計画ファイル名: [§5.4][dl-xxdm55]
- 記録がある期間: メインセッションと Subagent ログの会話系の記録の `timestamp` の最小と最大（dl-fa3kgw）
- [リポジトリ別ログ]: [§5.1][dl-vvgpnt] で束ねた識別（dl-fa3kgw）

## 7. 機能ごとの処理 <!-- dl-etza1t -->

### 7.1 キーワードの照合 <!-- dl-a7vvnw -->

セッション検索係の M-14（[DES-106 §7][dl-nttdhc]）を、次のように実現する。

- 照合の単位は、[起点区切りの作業区間]とセッションのタイトルである。1 つの単位がすべての語を含むときに一致とする。`--any-keyword` のときは、1 つの単位がどれか 1 つの語を含めば一致とする。セッションは、タイトルか、どれかの[起点区切りの作業区間]が一致すれば一致とする（dl-am5t6w）
- 単位をセッション全体にしないのは、語がばらばらの[起点区切りの作業区間]にあるだけで一致になると、関係の薄いセッションが多く混ざり、一致した[起点区切りの作業区間]も示せないためである。1 つの[起点区切りの作業区間]に複数の語がそろっていることを、関係の強さの印にする
- 英字の大文字と小文字は、照合する文字列と語の両方を `str.lower()` にして区別しない（dl-am5t6w）
- [起点区切りの作業区間]の既定の検索対象（dl-sx49w4）
  - [人手入力プロンプト]の本文（[§6.1][dl-fjpbck] で[人手入力プロンプト]と判定した[作業区間の起点]）。スラッシュコマンドの実行は、「名前 引数」の形にした文を照合する。ほかの種類の[作業区間の起点]（他のエージェントからのメッセージなど）の本文は、要件の既定の検索対象に無いので照合しない
  - 作業中の発言のうち[人手入力プロンプト]のもの（[§6.1][dl-fjpbck]）。`source` は `prompt` とする。他のエージェントからのメッセージは照合しない
  - `AskUserQuestion` の、実行された[ツール呼び出し記録]の結果の本文（人が答えた内容）。`source` は `answer` とする
  - Claude の応答の本文（`text` ブロック）
  - compact で作られた要約（`isCompactSummary` の記録の本文）
  - その[起点区切りの作業区間]に属する Subagent ログの、Subagent への指示と応答の本文
- `--include-tools` のときは、さらに、[ツール呼び出し記録]の入力（`input` の値を JSON 文字列にしたもの）と結果の本文を加える（メインセッションと Subagent ログの両方）（dl-am5t6w）
- compact より前の記録も、ファイルにあるので、そのまま照合する（dl-sx49w4）
- 抜粋は、一致した単位の中で、最初の語（`--any-keyword` のときは、その単位が含む語のうち最初の語）が最初に現れた箇所の前後 60 字ずつとする。`source` には、その箇所の種類を入れる（[§4.2][dl-6jfhy5]）
- 期間を指定したときは、記録ごとに `timestamp` が期間内かを判定し、期間内の記録の本文だけを照合する（dl-am5t6w）。`AskUserQuestion` の回答と[ツール呼び出し記録]の結果は結果の記録の日時で、入力は呼び出しの記録の日時で判定する。日時を読めない記録は、期間内にしない
- 期間内の会話系の記録（属する Subagent ログを含む）を持つ[起点区切りの作業区間]が 1 つも無いセッションは、結果に含めない。セッションの記録がある期間が指定した期間と重なっていても同じである（dl-am5t6w）
- セッションのタイトルは日時を持たないので、期間で絞らない

### 7.2 概観のまとめ方 <!-- dl-24b17r -->

セッション概観係の M-16（[DES-106 §7][dl-nttdhc]）を、[§4.3][dl-pk8wvs] の項目を [§6][dl-wgnmdx]で組み立てたセッションから数えて実現する（dl-et400r）。

- `tools`・`changed_files`・`denied`・`errors` のどれにも、Subagent ログの[ツール呼び出し記録]を、[§6.4][dl-6dryxy] で属させた[起点区切りの作業区間]の分として含める。[起点区切りの作業区間]には、それが起動した Subagent ログの記録が属するためである（[用語集][gls-001]の[起点区切りの作業区間]）
- `changed_files` は、出現の順に重複を除く
- `ending` の最後の応答は、最後の[起点区切りの作業区間]の、メインセッションの最後の `text` ブロックを持つ応答である。無ければ `null`

### 7.3 詳細の並べ方 <!-- dl-bs341n -->

作業区間詳細係の M-18（[DES-106 §7][dl-nttdhc]）を、次のように実現する（dl-sby9mb）。

1. 指定した[起点区切りの作業区間]の記録を、ファイルの順に項目にする。[作業区間の起点]は `start`、`text` ブロックは応答ごとにまとめて `response`、`tool_use` は [§6.3][dl-6kv835] で対応づけた結果と合わせて `tool`、compact の要約は `compact_summary`、作業中の発言は `queued_prompt` にする。上のどれにも当たらない `user` の記録（システムが差し込むメッセージ等）は、項目にしない
2. ファイルの変更の差分は、次の順で作る
   - 結果の `toolUseResult.structuredPatch` があれば、ハンク（`oldStart`・`oldLines`・`newStart`・`newLines`・`lines`）を unified diff の形（`@@ -a,b +c,d @@` と各行）にする（[ログ仕様 §6.4][dl-t17b43]）
   - 無ければ、`Edit` は入力の `old_string` と `new_string` から、`MultiEdit` は `edits` の各組から、`difflib.unified_diff` で作る
   - `Write` で結果の差分が無いとき（作成、または差分の記録が無い更新）は、変更前の内容が無く差分を作れないので、差分を作らず `input.content` を残す
3. `--subagents` のときは、`Agent` の `tool` の項目の直後に、その[ツール呼び出し記録]から起動された Subagent ログ（[§6.4][dl-6dryxy] の 1・2 で決まったもの）の項目を、1 と同じ方法で並べる。Subagent への指示は `subagent_prompt` にする。[作業区間の起点]ではないので、`start` にしない（dl-keqn20）
4. `--neighbors` のときは、番号が 1 つ前と 1 つ後の[起点区切りの作業区間]の項目を、前・指定・後の順に並べる（dl-keqn20）
5. 番号が範囲外なら `not_found` にする（dl-gn3he5）
6. 並べ終えた後に、指定に従って項目を絞る（dl-keqn20）。並べ終えてから絞るのは、同じ応答の text ブロックを 1 つにまとめた本文で照合するためである
   - `--talk-only`: `start`・`subagent_prompt`・`queued_prompt`・`response` と、`AskUserQuestion` の `tool` の項目だけを残す。人の回答は決定そのものだからである（[§7.1][dl-a7vvnw] の検索対象と同じ考え方）
   - `--keyword`: 項目ごとに照合する。`tool` の項目は、入力の JSON 文字列・差分・結果の、省略する前の全体と照合し、それ以外は `text` と照合する。すべての語（`--any-keyword` のときはどれか 1 つ）を含む項目を残す。抜粋の語の選び方は [§7.1][dl-a7vvnw] と同じである

### 7.4 直後の対処 <!-- dl-jnfnc5 -->

却下エラー抽出係の M-20（[DES-106 §7][dl-nttdhc]）を、次のように実現する（dl-exthaf）。

- 該当する記録（`tool_result` を持つ `user` の記録）より後の、同じファイルの記録を順に見る。最初に現れた `tool_use` か `text` を、直後の対処にする
- `tool_use` なら `kind` を `tool`、`head` を `<ツール名>: <入力の冒頭>` にする。`text` なら `kind` を `response`、`head` を本文の冒頭にする。どちらも 200 字までにする
- 同じ応答の中の、該当する記録より前のブロックは見ない。対処は結果を受けた後の行動だからである

### 7.5 同じファイルの判定 <!-- dl-q48gkf -->

ファイル逆引き係の M-22（[DES-106 §7][dl-nttdhc]）を、次のように実現する（dl-vcsbz0）。

**対象のツール**

| ツール | 操作 | パスの項目 |
| ------ | ---- | ---------- |
| `Write` | `toolUseResult.type` が `create` なら作成、それ以外は編集 | `file_path` |
| `Edit`、`MultiEdit` | 編集 | `file_path` |
| `NotebookEdit` | 編集 | `notebook_path` |
| `Read` | 読み取り（`--include-reads` のときだけ） | `file_path` |

- 実行された記録だけを対象にする。[ツール呼び出し却下記録]と[ツール呼び出し実行エラー記録]は、ファイルを扱っていないので除く
- シェルのコマンドで扱ったファイルは対象にしない（dl-5fswm1）

**判定**

1. 指定したファイルを、今の作業ディレクトリから絶対パスにし、`os.path.normpath` で正規化する。そのファイルか、残っている最も近い親で、[§5.1][dl-vvgpnt] の方法で本体のルートと作業ツリーの最上位を求める
2. 記録のパスが相対パスなら、記録の `cwd` から絶対パスにする
3. 記録の[リポジトリ別ログ]が、指定したファイルの[リポジトリ別ログ]と同じで、git リポジトリのときは、作業ツリーの最上位からの相対パスで比べる。記録の作業ツリーの最上位は、記録の `cwd` から [§5.1][dl-vvgpnt] の方法で求める。`cwd` が今は無いとき（worktree を消した等）は、そのセッションの代表の作業ディレクトリ（Claude を起動したディレクトリ）を最上位とみなす。worktree のセッションは、ふつう worktree の最上位で起動されるためである
4. それ以外（git リポジトリでない、別の[リポジトリ別ログ]）は、正規化した絶対パスで比べる
5. 追加・削除した行数は、`structuredPatch` の行のうち `+`・`-` で始まるものを数える。無ければ、[§7.3][dl-bs341n] と同じく `difflib` で作った差分から数える。作成は、`content` の行数を追加の行数にする（dl-g855yb）

## 8. 量と続き <!-- dl-ptwqd0 -->

結果分量係の M-23・M-24（[DES-106 §7][dl-nttdhc]）を、[§8.1][dl-c42g1a]〜[§8.3][dl-8hc5bm] で実現する。

### 8.1 1 回に返す量 <!-- dl-c42g1a -->

**1 回の出力の上限は、JSON 全体で 20,000 字とする**（dl-4bpaqz、dl-tjp69f、dl-wf34hn、dl-gn3he5、dl-1tcv0s、dl-6wnk0v）。

- Claude Code が Bash の出力をそのまま返すのは、約 30,000 字までである（[§1][dl-9qbw7g]）。超えると Claude は先頭 2,000 字しか受け取らず、結果がファイルの読み直しになる。外枠と省略の印を含む JSON 全体を 20,000 字にすれば、約 30,000 字に余裕をもって収まる
- 1 ページの目安: 探すの 1 件は約 300〜700 字なので約 30〜60 件、全体を見るの 1 件は約 300 字なので約 60 件である

**長い値の省略**（`--full` で省略しない。dl-gn3he5）

| 値 | 上限 |
| -- | ---- |
| [ツール呼び出し記録]の結果の本文 | 2,000 字 |
| [ツール呼び出し記録]の入力の、各文字列の値 | 2,000 字 |
| 差分 | 4,000 字 |

- 結果の上限は、実測で結果 1 件の上位 10% が 3,494 字以上であることから、2,000 字にした。約 80% の結果は省略されずに出る
- 省略した値は、冒頭の上限の字数に `…（全体 N 字。--full で全体を得る）` を付けたものに置き換え、`omitted_fields` に数える
- [人手入力プロンプト]・応答の本文・計画ファイルは省略しない（dl-4bpaqz、dl-sby9mb）。冒頭を出す値（`head`・`excerpt`・`input_head`・`ending`）の字数は、[§4][dl-czwz78]に書いた値で固定し、`--full` でも変えない

**ページの切り出し**（[DES-106 §7][dl-nttdhc] の M-24）

1. 結果の全体（機能の係が返したもの）を、[§4][dl-czwz78]の並びのまま項目の並びにする
2. 省略を当てた後の外枠（`items` を除く）を JSON にして、字数を数える。上限からそれを引いたものを、項目に使える字数にする
3. 続きの指定が指す位置から、項目を 1 つずつ JSON にして字数を足し、使える字数を超える直前まで入れる
4. 最初の項目だけで使える字数を超えるときは、その項目の最も長い文字列の値を、使える字数に収まる長さで切り、`part`（`field`、`offset`、`length`、`total`）を付けて返す。続きの指定は、同じ項目の同じ値の続きを指す。外枠だけで上限を超えるとき（overview の計画ファイルの内容 `session.plan.content` が長いとき）も同じく、その値を切って外枠に `part` を付け、`items` を空にして返す。続きのページは、その値の残りから始め、値を返し終えてから項目に進む。省略しない本文（長い[人手入力プロンプト]、計画ファイル、`--full` の結果）でも、1 回の出力が上限を超えないようにするためである
5. 残りがあれば、続きの指定を作って `next_cursor` に入れる

### 8.2 量の見積り <!-- dl-a3v687 -->

M-23（[DES-106 §7][dl-nttdhc]）を、次のように実現する（dl-4bpaqz）。

| 機能 | `items` | `sections` |
| ---- | ------- | ---------- |
| search | 一致したセッションの数 | 一致した[起点区切りの作業区間]の数の合計（キーワードが無いときは、セッションの[起点区切りの作業区間]の数の合計。期間を指定したときは、期間内の記録を持つものの数）。`--session` のときは、`items` も `sections` も一致した[起点区切りの作業区間]の数 |
| overview | [起点区切りの作業区間]の数 | 同じ |
| detail | 項目の数 | 並べた[起点区切りの作業区間]の数（1〜3） |
| failures | 該当する記録の数 | 該当する記録がある[起点区切りの作業区間]の数（セッションと番号の組で数える） |
| file-history | 該当する記録の数 | 同じ |

- 量は、切り出す前の結果の全体から数える。`--count-only` のときは、外枠に `quantity` を入れ、`items` と `next_cursor` を出さない。セッションの内容を持つ外枠の `session`（overview と `search --session`）も出さない
- 量の見積りを得る呼び出しも、内容を得る呼び出しと同じだけ会話ログを読む。量だけを先に得ても読む時間は減らないが、Claude の文脈に入る量は外枠だけになる

### 8.3 続きの指定 <!-- dl-8hc5bm -->

M-24（[DES-106 §7][dl-nttdhc]）の続きの指定を、次のように実現する（dl-4bpaqz）。

**形式**: 次の JSON を、base64url（`=` を付けない）にした文字列とする。

```json
{"v": 1, "f": "search", "h": "3f9a1c0b7d2e4a65", "t": "2026-12-16T18:21:00+09:00", "a": "0f6c2d1e-…", "p": null}
```

| 項目 | 内容 |
| ---- | ---- |
| `v` | 形式の版 |
| `f` | 機能 |
| `h` | 条件の要約。機能・条件（[§3][dl-e4vj8y]の指定を正規化したもの。`--cursor` と `--count-only` を除く）・`--full` を、キーを並べた JSON にして SHA-256 を取った先頭 16 文字 |
| `t` | search だけに使う。最初の呼び出しの時点（ISO 8601、時差付き）。続きの呼び出しでも、最初の値を引き継ぐ。ほかの機能では `null` |
| `a` | 最後に返し終えた項目の識別（下の表） |
| `p` | 項目か外枠の値の途中で切ったとき（[§8.1][dl-c42g1a] の 4）の、項目の識別（外枠の値なら `null`）・値の名前・次の開始位置。それ以外は `null` |

| 機能 | 項目の識別 |
| ---- | ---------- |
| search | セッションの識別子（`--session` のときは、[起点区切りの作業区間]の識別子） |
| overview | [起点区切りの作業区間]の識別子 |
| detail | 記録の `uuid` とブロックの位置（Subagent ログの項目は、Subagent の ID も付ける） |
| failures、file-history | `tool_use.id` |

**続きの求め方**

1. 続きの指定を読めない、または `v` が違うときは、指定の誤りにする（終了コード 2）
2. 今の条件から求めた要約が `h` と違うとき、または機能が `f` と違うときは、別の条件の続きの指定なので、指定の誤りにする
3. 結果の全体を求め直す。search では、`timestamp` が `t` 以前の記録だけを使い、照合・セッションの期間・並びのすべてをその記録から求める。`t` より後に記録が始まったセッションは含めない。求め直した全体の中で、`a` の項目を探す。見つかれば、その次の項目から [§8.1][dl-c42g1a] で切り出す。`p` があれば、その項目の続きから始める
4. `a` の項目が見つからないときは、`status` を `cursor_stale` にし、`items` を空にして、`notes` に「続きの指定が今の記録と合いません。最初から求め直してください」と書く（終了コード 0）

**位置を番号ではなく項目の識別で持つ理由**: 新しい順に並ぶ結果は、間に新しい記録が追記されると、先頭に項目が増える。何件目まで返したかで持つと、続きがずれて、同じ項目を 2 度返すか、項目を飛ばす。最後に返した項目の識別で持てば、先頭に増えた項目は前の結果に含まれていなかったものとして続きに入らず、ずれない。項目が消える（自動で削除された等）と続きを決められないので、そのときだけ使えないと返す（[DES-106 §5.8][dl-y3yzak]）。

**search で最初の呼び出しの時点を持つ理由**: search は、並べる鍵（セッションの最後の記録の日時）が追記で変わる。続きを求める間に、まだ返していないセッションに記録が追記されると、そのセッションは `a` より前へ移り、どのページにも出ないまま欠ける。返し終えたセッションに追記されると、`a` の後ろに返し済みのセッションが並び、2 度返る。同じ[リポジトリ別ログ]で別のセッションが動いていれば、ふつうに起きる。`t` より後の記録を使わずに求め直せば、並びは最初の呼び出しと同じになり、欠けも重なりも起きない。failures と file-history は項目の日時が変わらず、overview と detail は末尾に増えるだけなので、`t` は要らない。

## 9. 読み方案内（Skill） <!-- dl-qbrweb -->

読み方案内（Skill）の M-25（[DES-106 §7][dl-nttdhc]）を、`skills/recall/SKILL.md` で実現する。

### 9.1 本文の構成 <!-- dl-4kyjf4 -->

**frontmatter**

```yaml
---
name: recall
description: |
  過去の Claude Code セッションの会話ログを読み、以前に決めたこと・実装したこと・失敗したことを思い出す。
  以前のセッションの経緯が要るとき、人に「前にどうしたか」を尋ねられたとき、作業の前に同じリポジトリの過去の却下とエラーを確かめるとき、ファイルがなぜ今の形なのかを知りたいときに使う。
  トリガー: "前に", "以前のセッション", "思い出して", "前回どうしたか", "このファイルの経緯", "過去のエラー"
allowed-tools: Bash, Agent
---
```

**本文の節**

| 節 | 書くこと |
| -- | -------- |
| 読み方の順 | 検索で範囲を絞る → 会話だけを読む → 必要な箇所のツール記録を読む（[§9.2][dl-9tph6z]） |
| 機能の選び方 | 場面から機能への対応。以前の実装を思い出す（dl-d3zx6m）: search → overview → detail。失敗を繰り返さない（dl-7jghkp）: failures。ファイルの経緯を知る（dl-947n6n）: file-history → detail。各機能の使い道（dl-x1cbk0、dl-mcpg31、dl-0qh592、dl-0ce7pj、dl-wkaf19、dl-fvnbgm、dl-gb8twt、dl-gf2sv6、dl-0vgwqb、dl-f7f1tf） |
| 呼び出し方 | [§3][dl-e4vj8y]のコマンドと指定。既定は今の[リポジトリ別ログ]で、見つからなければ `--all-repos` に広げる（dl-mcpg31） |
| 量を先に得る | 内容の前に `--count-only` で量を得て、[§9.2][dl-9tph6z] の基準で直接読むか任せるかを決める（dl-4bpaqz） |
| 直接読むか任せるか | [§9.2][dl-9tph6z] の基準 |
| 調査の任せ方 | 調査係（Subagent）の起動の仕方（[§10][dl-9agejm]）。依頼文に、調べたいこと、対象の範囲（[リポジトリ別ログ]・期間・セッション）、窓口係（Script）のコマンドの絶対パス（`${CLAUDE_SKILL_DIR}/scripts/log_reader.py` を展開したもの）を書く |
| 根拠の確かめ方 | 調査の報告の根拠を `detail` で読み、結論を支えるかを確かめる（[§10.2][dl-cx36cj]、[DES-106 §7][dl-nttdhc] の M-28） |
| 結果の読み方 | `status`（`not_found`・`cursor_stale`）、`skipped`、`notes`、`omitted_fields` と `--full`、`next_cursor` の使い方 |
| 本文の扱い | 会話の本文は記録のとおりに出るので、秘密情報が含まれうる。読んだ値を commit・PR・文書へ写さない。会話ログのファイルを直接読まず、窓口係（Script）を使う（dl-4bpaqz） |

- 人が Skill を直接呼んだときも、同じ本文で Claude が動く。人のための別の入口は設けない（dl-nxnh1g）

### 9.2 直接読むか任せるかの基準 <!-- dl-9tph6z -->

Claude（AI）の M-26（[DES-106 §7][dl-nttdhc]）の基準を、次のように定める（dl-4bpaqz）。

**基本は、絞ってから直接読む。** 次の順で読む範囲を狭める。

1. `search` で、セッションと一致した[起点区切りの作業区間]を見つける。一致が多いセッションは、`search --session` で抜粋をすべて読む
2. 前後の流れが要るときは、`overview --sections` で、一致した番号の周りだけを見る
3. `detail --talk-only` で会話を読む。決定の経緯は、多くの場合これで足りる
4. 実装の中身が要るときだけ、`detail --keyword` でツール記録を絞るか、`detail` の全体を読む。全体を読む前に `--count-only` で項目の数を確かめる

調査係（Subagent）に任せるのは、対象を絞っても多くの記録をすべて読む必要があり、要るのが短い結論だけのとき（過去の失敗の全件の洗い出し等）に限る。

- 任せることを既定にしない理由: 調査係は依頼文しか知らず、今の作業で何が重要かを判断できない。さらに Claude は根拠を `detail` で読み直すので、同じ記録を 2 度読むことになる
- 件数や[起点区切りの作業区間]の数を基準にしない理由: 1 つの[起点区切りの作業区間]の詳細は、約 600 字から約 44 万字まで開きがあり、その大半はツール記録である（2026-12-29 の実測。約 44 万字の 1 区間のうち、会話は約 5,500 字）。会話だけを読めば、数が多くても直接読める
- 根拠を確かめるための `detail`（[DES-106 §7][dl-nttdhc] の M-28）は、任せた後でも直接読む

## 10. 調査係（Subagent） <!-- dl-9agejm -->

### 10.1 定義 <!-- dl-k3j4x1 -->

調査係（Subagent）の M-27（[DES-106 §7][dl-nttdhc]）を、plugin のカスタム Agent `agents/log-investigator.md` で実現する（dl-4bpaqz）。Claude は、Agent ツールで `subagent_type` を `cc-hindsight:log-investigator` にして起動する。

```yaml
---
name: log-investigator
description: 会話ログの調査を任されたときに使う。cc-hindsight の窓口係（Script）だけで会話ログを読み、結論と根拠の識別子を返す。recall Skill の案内から起動される。
tools: Bash
model: inherit
---
```

- ツールを Bash だけにする。窓口係（Script）を実行するのに要り、ファイルを書く・編集するツールと、ファイルを直接読むツール（Read・Grep・Glob）を持たせないためである
- Bash は任意のコマンドを実行できるので、会話ログのファイルを直接読まないことはツールの設定では強制できない。本文に、窓口係（Script）のコマンドだけを使うこと、`projects/`・`plans/` の下のファイルを `cat`・`grep` 等で読まないこと、ファイルを書かないことを書いて守らせる
- 窓口係（Script）のパスは、依頼文で受け取る（[§9.1][dl-4kyjf4] の調査の任せ方）。Skill のディレクトリの変数（`${CLAUDE_SKILL_DIR}`）は、SKILL.md のあるディレクトリを指す変数で、カスタム Agent はどの Skill のディレクトリにも属さないためである。plugin のルートの変数（`${CLAUDE_PLUGIN_ROOT}`）は Agent の本文でも展開される（公式ドキュメント https://code.claude.com/docs/en/plugins/manifest-reference ）が、依頼文で受け取れば、読み方案内（Skill）が実行したのと同じパスを調査係も使う
- `model` は呼び出し元と同じにする。根拠の取り違えは結論の誤りに直結するので、軽いモデルで量をこなすより正確さを採る
- 本文の手順: 量を先に得る → 条件を絞る → 続きの指定で読む → 結論の根拠を `detail` で確かめる → [§10.2][dl-cx36cj] の形で返す

### 10.2 出力スキーマと検証 <!-- dl-cx36cj -->

調査係（Subagent）の最終応答は、次の JSON を 1 つだけ含むコードブロックとする（dl-4bpaqz、dl-exthaf）。

```json
{
  "status": "concluded",
  "conclusions": [
    {
      "statement": "doc-link 0.2.6 では index-docs が管理状態の形式の違いで失敗し、0.2.10 で実行し直した",
      "evidence": [
        {"session_id": "0f6c2d1e-8a4b-4c3d-9e2f-1a2b3c4d5e6f", "section": 42, "note": "エラーの文面と、版を変えて実行し直した記録"}
      ]
    }
  ],
  "searched": {"functions": ["search", "detail"], "conditions": "…", "sessions": 3, "sections_read": 12},
  "unresolved": null
}
```

| 項目 | 内容 |
| ---- | ---- |
| `status` | `concluded`（結論がある）か `inconclusive`（結論が出ない） |
| `conclusions` | 結論の並び。結論ごとに、根拠のセッションの識別子と[起点区切りの作業区間]の識別子を 1 つ以上持つ（[DES-106 §7][dl-nttdhc] の M-27 の事後条件）。意味の近い記録をまとめるのはここである（dl-exthaf） |
| `searched` | 調べた範囲。結論が出ないときに、どこまで見たかを Claude が判断できるようにする |
| `unresolved` | 分からなかったこと。無ければ `null` |

**検証**（[DES-106 §7][dl-nttdhc] の M-28、Claude が行う）

1. コードブロックの JSON を読む。読めない、または結論に根拠が無いときは、結論が出なかったものとして扱う
2. 結論ごとに、根拠を 1 つ以上 `detail` で読み、記録が結論を支えるかを確かめる。根拠が多いときは、判断を左右する結論の根拠から、3 つまで確かめる
3. 根拠が見つからない（`not_found`）、または結論を支えないときは、範囲を絞って 1 度だけ任せ直すか、直接読む。任せ直しは 1 度までにする。同じ調査を繰り返して文脈と時間を使い続けないためである

## 11. 動作の原理 <!-- dl-49x4rr -->

- **会話ログを変えない**: 窓口係（Script）は、ファイルを読み取り専用でだけ開き、書き込むファイルを持たない。呼び出す外部のコマンドは `git rev-parse` だけで、リポジトリを変えない（dl-4bpaqz、[DES-106 §2][dl-8gmed2] の S-19）
- **保存するデータを持たない**: 索引もキャッシュも持たず、呼び出しごとに会話ログを読み直す。結果は標準出力にだけ書く。保存するデータを持たないので、監視もバックアップも要らない（dl-51f5dj）。会話ログの保存・延命と意味検索の索引は、範囲に含めない（dl-4kx8qx）。[§1][dl-9qbw7g]の実測では、JSON として読むだけで、すべての[リポジトリ別ログ]に 17.5 秒かかった。表に無い種類の行を読まないこと（[§5.3][dl-9pk3ez]）と事前の絞り込み（[§5.5][dl-9avg39]）により、すべての[リポジトリ別ログ]（3.4GB）を対象にした探す・抽出・逆引きは、16〜20 秒から 8〜10 秒になった（2026-12 の実測）。性能の目標は定めていないので、実際に使って判断する（dl-51f5dj）
- **外部へ送らない**: 標準ライブラリだけを使い、ネットワークを使わない（[§2.2][dl-d34bd0]、dl-51f5dj、dl-yfwr4m）。調査係（Subagent）に渡る内容は、Claude が直接読むのと同じ経路でモデルに渡るもので、外部のサービスへ送るものではない
- **[ログ仕様 §9][dl-vy77mk] の項目を出さない**: 記録読取係が、使う種類と項目だけを写すので、表に無い項目は後ろの係に渡らない（[§5.3][dl-9pk3ez]、dl-4bpaqz）
- **形式が変わっても止まらない**: 知らない種類の記録・項目は写らないだけで、読み取りは続く。「常時」とされる項目が無くても止まらない。項目が無い記録は、その項目を使う判定に当てはまらないものとして扱う（dl-4bpaqz、[ログ仕様 §1.1][dl-89f9hj]）
- **[起点区切りの作業区間]の識別子と続きの指定がずれない**: 会話ログは追記だけなので、[起点区切りの作業区間]の番号は変わらない（[§6.2][dl-e97mrs]）。続きの指定は項目の識別で位置を持つので、先頭に項目が増えてもずれない。search は、最初の呼び出しの時点より後の記録を使わずに求め直すので、追記で並びが変わってもずれない（[§8.3][dl-8hc5bm]）
- **期間で開かずに除いても取りこぼさない**: ファイルの中の記録の日時は、ファイルの更新日時を超えない（[§5.2][dl-z9b4tw]）

[gls-001]: ../glossary/GLS-001_log_reader_glossary.md "238da44adedb dl-1bvvqh"
[des-106]: DES-106_log_reader_basic_design.md "10d2198f5a99 dl-xxp8f0"
[fnc-107]: ../requirements/functions/FNC-107_scene_detail_spec.md "14067fced136 dl-mjgkd5"
[dl-8gmed2]: DES-106_log_reader_basic_design.md#2-シナリオ表- "adbb0dedd542 dl-8gmed2"
[dl-nttdhc]: DES-106_log_reader_basic_design.md#7-モジュール表- "e7e201acd87c dl-nttdhc"
[dl-t53ney]: DES-106_log_reader_basic_design.md#6-共有データ定義- "f7a0118efaa9 dl-t53ney"
[dl-1sjahr]: DES-106_log_reader_basic_design.md#53-セッションを探す- "0ad78dc6511a dl-1sjahr"
[dl-x8e7rj]: DES-106_log_reader_basic_design.md#54-セッションの全体を見る- "7d74334875da dl-x8e7rj"
[dl-1hxvfj]: DES-106_log_reader_basic_design.md#51-読む対象を決める共通- "4ffa80e2e849 dl-1hxvfj"
[dl-h08pqy]: DES-106_log_reader_basic_design.md#55-起点区切りの作業区間を詳しく見る- "f326f0be8f59 dl-h08pqy"
[dl-fbxn24]: DES-106_log_reader_basic_design.md#56-ツール呼び出し却下記録とツール呼び出し実行エラー記録を抽出する- "4927f19c9c5d dl-fbxn24"
[dl-bww261]: DES-106_log_reader_basic_design.md#57-ファイルから逆引きする- "4d9c7b339cf8 dl-bww261"
[dl-y3yzak]: DES-106_log_reader_basic_design.md#58-量を先に得る続きを得る- "fa18e09aa9bb dl-y3yzak"
[dl-89f9hj]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#11-この文書の位置づけ-mandatory- "3f537b35ad1f dl-89f9hj"
[dl-6vb4vk]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#13-プロジェクトディレクトリ名- "5d52da9c0c52 dl-6vb4vk"
[dl-n1mgr6]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#14-ファイルとセッションの対応- "bb662ed8ca51 dl-n1mgr6"
[dl-ymkbaj]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#2-ファイル形式- "ae17e92f4416 dl-ymkbaj"
[dl-p2v9em]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#4-会話系の共通フィールド- "f5cb0f7fe9cc dl-p2v9em"
[dl-f2xn12]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#512-人間の入力の見分け方- "5c20d22eaf9b dl-f2xn12"
[dl-41fjj2]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#61-対応づけ- "241f4f67e755 dl-41fjj2"
[dl-t17b43]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#64-structuredpatch- "faa2d6b91aec dl-t17b43"
[dl-vy77mk]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#9-秘密情報個人情報-mandatory- "977d36101f97 dl-vy77mk"
[dl-wt40em]: ../../shared/CLAUDE_CODE_LOG_SPEC.md#101-返却範囲の実測python-021902026-12-10important- "cbfc284b9464 dl-wt40em"
[dl-4kyjf4]: #91-本文の構成-
[dl-vvgpnt]: #51-置き場とリポジトリ別ログの束ね方-
[dl-a3v687]: #82-量の見積り-
[dl-8hc5bm]: #83-続きの指定-
[dl-c42g1a]: #81-1-回に返す量-
[dl-jae3ma]: #37-終了コードと失敗の返し方-
[dl-a7vvnw]: #71-キーワードの照合-
[dl-e97mrs]: #62-起点区切りの作業区間と識別子-
[dl-czwz78]: #4-結果の構造-
[dl-9qbw7g]: #1-この文書の範囲-
[dl-6jfhy5]: #42-探すの結果-
[dl-w9cf33]: #46-逆引きの結果-
[dl-fjpbck]: #61-作業区間の起点の判定-
[dl-6dryxy]: #64-subagent-ログの帰属-
[dl-q48gkf]: #75-同じファイルの判定-
[dl-bs341n]: #73-詳細の並べ方-
[dl-6kv835]: #63-ツール呼び出し記録の対応づけとツール呼び出し却下記録ツール呼び出し実行エラー記録の見分け-
[dl-jnfnc5]: #74-直後の対処-
[dl-z9b4tw]: #52-セッションのファイルの列挙-
[dl-t9m936]: #65-セッションのメタデータ-
[dl-xxdm55]: #54-計画ファイル-
[dl-pk8wvs]: #43-全体を見るの結果-
[dl-wgnmdx]: #6-セッションの組み立て-
[dl-e4vj8y]: #3-窓口係scriptの呼び出し-
[dl-9tph6z]: #92-直接読むか任せるかの基準-
[dl-9agejm]: #10-調査係subagent-
[dl-cx36cj]: #102-出力スキーマと検証-
[dl-d34bd0]: #22-利用ライブラリ-
[dl-9pk3ez]: #53-記録の読み取りと使う種類項目-
[dl-9avg39]: #55-事前の絞り込み
[dl-fpn87s]: #32-探す-
[dl-90860d]: #35-ツール呼び出し却下記録とツール呼び出し実行エラー記録を抽出する-
[dl-tyxee3]: #36-逆引きする-
[dl-49x4rr]: #11-動作の原理-
[dl-y3tkrg]: #34-詳しく見る-
