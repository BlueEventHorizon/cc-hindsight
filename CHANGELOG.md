# Changelog

## [0.2.4] - 2026-12-27

### cc-hindsight

- **docs**: `recall` skill と調査係の説明に、Bash で行った変更は `file-history` に出ないこと（`search --include-tools` で探すこと）を書いた。

### marketplace

- **chore**: cc-hindsight 0.2.4 のリリースに伴い marketplace バージョンをバンプ

## [0.2.3] - 2026-12-27

### cc-hindsight

- **fix**: `search` の期間指定を、記録の日時で絞るようにした。一致する作業区間は期間内の記録で一致したものになり、期間内の記録が無いセッションは返さない。
- **fix**: `search` にキーワードを指定せず期間を指定したときも、期間内の作業区間の番号（`matched_section_numbers`）を返すようにした。

### marketplace

- **chore**: cc-hindsight 0.2.3 のリリースに伴い marketplace バージョンをバンプ

## [0.2.2] - 2026-12-27

### cc-hindsight

- **feat**: Claude の作業中に入力した発言を、`search` と `detail`（`queued_prompt`）で読めるようにした。他のセッションからのメッセージは `detail` で読める。
- **feat**: `AskUserQuestion` への回答を、既定の検索対象にした。

### marketplace

- **chore**: cc-hindsight 0.2.2 のリリースに伴い marketplace バージョンをバンプ。

## [0.2.1] - 2026-12-26

### cc-hindsight

- **feat**: `recall` skill に、引数のヒント（`argument-hint`）を付けた。

### marketplace

- **chore**: cc-hindsight 0.2.1 のリリースに伴い marketplace バージョンをバンプ。あわせて、marketplace に版（`metadata.version` と plugin 項目の `version`）を持たせた。

## [0.2.0] - 2026-12-24

### cc-hindsight

- **feat**: `search` が、一致した作業区間の番号をすべて返す（`matched_section_numbers`）。
- **feat**: `search` に、語のどれか 1 つを含めば一致とする指定（`--any-keyword`）を足した。
- **feat**: `overview` に、作業区間の範囲の指定（`--sections`）を足した。
- **feat**: `search`・`failures`・`file-history` に、今のセッションを除く指定（`--exclude-current`）を足した。
- **feat**: スラッシュコマンドで始まる作業区間の起点を「/名前 引数」の形で示す。
- **perf**: 使わない種類の行を読まず、結果に入りえないセッションを事前に除く。
- **chore**: MIT ライセンスを追加した。

## [0.1.0] - 2026-12-23

### cc-hindsight

- **feat**: 初版。過去の会話ログを読む `recall` skill（`search`・`overview`・`detail`・`failures`・`file-history`）と、調査を任せる agent `log-investigator`。
- **fix**: 改名したリポジトリの会話ログを、今のリポジトリとして読む。
