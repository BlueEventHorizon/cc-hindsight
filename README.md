# cc-hindsight

Claude Code の会話ログを Claude 自身が読み、過去の作業記録を思い出せるようにする Claude Code plugin（`cc-hindsight`）です。

## 目的

Claude Code は会話ログを `~/.claude/projects/{エンコードしたプロジェクトパス}/{session_id}.jsonl` に記録します。
本 plugin は、このログから次のことをできるようにします。

- 今の作業に関係する過去のセッションを探す
- セッションの要点（指示・判断・変更したファイル・エラー）を圧縮して読む
- 必要な箇所だけを詳しく読む

## 必要なもの

- Claude Code
- Python 3.9 以上（標準ライブラリだけを使う）
- git 2.31 以上（リポジトリ単位で会話ログを束ねるため）

## インストール

Claude Code のセッションで次を実行します。

```text
/plugin marketplace add BlueEventHorizon/cc-hindsight
/plugin install cc-hindsight@cc-hindsight
/reload-plugins
```

Claude Code 2.1.275 以上では、1 つにまとめられます: `/plugin install cc-hindsight --marketplace BlueEventHorizon/cc-hindsight`

手元の clone から入れるときは、1 行目を `/plugin marketplace add <clone したディレクトリ>` にします。

### インストールの範囲

| 範囲    | 対象                               | 記録先                        |
| ------- | ---------------------------------- | ----------------------------- |
| user    | 自分の、すべてのプロジェクト       | `~/.claude/settings.json`     |
| project | このリポジトリの共同作業者全員     | `.claude/settings.json`       |
| local   | 自分の、このリポジトリだけ         | `.claude/settings.local.json` |

- セッションの `/plugin install` では、範囲を画面で選びます
- シェルの `claude plugin install cc-hindsight@cc-hindsight` は、`--scope` を付けなければ user になります
- project は有効化の設定だけを共有します。共同作業者は各自 `claude plugin install cc-hindsight@cc-hindsight --scope project` を 1 度実行します

### インストールせずに試す

リポジトリのルート（`.claude-plugin/plugin.json` のあるディレクトリ）を指定して起動します。`skills/recall/` などを指定すると、調査係が読み込まれず、名前も変わります。

```text
claude --plugin-dir <このリポジトリのルート>
```

## 使い方

- `/cc-hindsight:recall <知りたいこと>` で呼び出します。「前にどうしたか」「このファイルの経緯」などを尋ねると、Claude が自動で呼び出すこともあります
- Claude は、検索で範囲を絞り、会話だけを読んでから、必要な箇所のツール記録を読みます。多くの記録をすべて読んで短い結論だけが要るときは、調査係 `cc-hindsight:log-investigator` に任せます
- 機能は 5 つです: `search`（セッションを探す）・`overview`（セッションの全体）・`detail`（作業区間の中身）・`failures`（却下とエラー）・`file-history`（ファイルの経緯）。使い方は `skills/recall/SKILL.md` にあります

会話ログには秘密情報が含まれえます。読んだ本文を commit・PR・文書へ写さないでください。

## ディレクトリ構成

```text
.claude-plugin/  # plugin と marketplace の定義
skills/recall/   # 読み方案内（SKILL.md）と script（scripts/）
agents/          # 調査係（log-investigator）
tests/           # script のテスト（python3 -m unittest discover -s tests）
evals/           # Skill の eval（claude plugin eval . --scaffold --allow-tools Bash Skill --ablation none）
specs/           # 要件定義書・設計書・用語集、ログ形式仕様
rules/           # このプロジェクト固有の決まり
```

以前の macOS アプリ版は廃止しました。実装は git 履歴に残っています。
