---
doc_link_id: dl-q6myca
---

# Claude Code ログファイル仕様書 <!-- dl-k5j41f -->

**バージョン**: 4.2.0
**最終更新**: 2026-12-22
**観測範囲**: Claude Code 2.1.234〜2.1.353（macOS）
**根拠**: `~/.claude/projects/` 全ファイルの構造集計（2,948 ファイル・約 92 万行、2026-12-10。追補: 3,177 ファイル・約 94 万行、2026-12-22）。本文の値は読まず、キー・値の型・区分値・件数のみを集計した。追補では、本文は決まった書き出しに一致するかだけを数えた

---

## 1. 概要 <!-- dl-fn08v6 -->

### 1.1 この文書の位置づけ [MANDATORY] <!-- dl-89f9hj -->

- 本書は公式仕様ではない。実データの構造集計に基づく
- ログ形式は頻繁に変わる。観測範囲の約 3 か月（約 100 バージョン）で、トップレベル type の追加、フィールドの追加・消滅が続いた
- このため、ログを読む実装は次を守る [MANDATORY]
  - 未知のトップレベル type・未知のフィールドを無視して処理を続ける
  - 本書で「常時」と書いたフィールドも、欠落時に停止しない
- 件数・割合は 2026-12-10 時点の観測値であり、仕様値ではない

### 1.2 保存場所とディレクトリ構成 <!-- dl-mp2qqa -->

```
~/.claude/projects/
└── {encoded_project}/                    ← プロジェクト単位（1.3 参照）
    ├── {session_id}.jsonl                ← メインセッションのログ
    ├── {session_id}/                     ← セッション付随ファイル（任意）
    │   ├── subagents/
    │   │   ├── agent-{agent_id}.jsonl    ← Subagent のログ
    │   │   └── agent-{agent_id}.meta.json ← Subagent のメタデータ（8 章）
    │   ├── tool-results/{id}.txt         ← 大きなツール出力の退避先
    │   ├── mcp-tasks/                    ← MCP タスク（公式ドキュメント記載、本環境では未観測）
    │   └── custom-title.json             ← セッションタイトル（customTitle, by, at）
    └── memory/                           ← 自動メモリ（MEMORY.md と個別メモ）
```

- macOS と Linux で保存場所は同じ（公式ドキュメント）
- 環境変数 `CLAUDE_CONFIG_DIR` を設定すると、`~/.claude` の代わりにそのディレクトリを使う
- `memory/` のプロジェクト名は git リポジトリから決まる。同じリポジトリの worktree・サブディレクトリは同じ `memory/` を共有する
- 出典: https://code.claude.com/docs/en/claude-directory.md 、https://code.claude.com/docs/en/sessions.md 、https://code.claude.com/docs/en/memory.md

### 1.3 プロジェクトディレクトリ名 <!-- dl-6vb4vk -->

- 作業ディレクトリの絶対パスの、英数字以外の文字をすべて `-` に置き換えた名前
  - 例: `/Users/foo/data/my_app.v2` → `-Users-foo-data-my-app-v2`
- 200 文字を超える名前は切り詰められ、ハッシュが付く（公式ドキュメント）
- 逆変換はできない。元のパスは、エントリの `cwd` フィールドから得る
- `cwd` は親セッションの作業ディレクトリと一致するとは限らない。観測では、94 ファイル（すべて Subagent）で `cwd` がディレクトリ名と一致しない
  - 82 件: サブディレクトリ等、親子関係にあるディレクトリで動いた
  - 12 件: worktree で動いた
- 作業ディレクトリとプロジェクトディレクトリを改名しても、記録済みのエントリの `cwd` は書き換わらず、古いパスのまま残る（観測: 2026-12、リポジトリの改名時）

### 1.4 ファイルとセッションの対応 <!-- dl-n1mgr6 -->

- メインセッションのファイル名は `sessionId` と一致する（観測 114/114）
- 1 ファイルは原則 1 セッション
- 例外: Subagent の 2 ファイルが、別のメインセッションの `sessionId` を持つエントリを含む。構造からは原因を特定できない。帰属は、ファイルの置き場所（親ディレクトリの `session_id`）で決める

### 1.5 保持期間 [IMPORTANT] <!-- dl-8xrkjh -->

- Claude Code は古いファイルを自動削除する。期間は設定 `cleanupPeriodDays`（既定 30 日、最小 1 日）
- 削除の基準は最終更新からの経過日数。観測では、開始が 2026-08 や 2026-10 でも、最終更新が 30 日以内のセッションは残っている
- `subagents/`・`tool-results/`・`mcp-tasks/` は、親セッションのログと一緒に削除される
- `memory/` は削除されない（空のまま期限を過ぎた場合のみ削除）
- `~/.claude/plans/`（計画ファイル）も自動削除の対象
- 出典: https://code.claude.com/docs/en/claude-directory.md

---

## 2. ファイル形式 <!-- dl-ymkbaj -->

- JSONL（1 行 = 1 JSON オブジェクト、UTF-8）。観測でのパース不能行は 0
- 行は追記順に並ぶ
- 先頭行は `user` とは限らない
  - メインセッションの先頭: `session-owner`, `custom-title`, `last-prompt`, `mode` 等
  - Subagent の先頭: `user`（2,842）、`fork-context-ref`（12）
- メタデータ系のエントリ（タイトル等）は 1 セッション中に何度も追記される。最後の出現が最新値である
  - 観測: 値が変わったセッションで、古い値に戻った例は 0 件
  - 観測: `custom-title.json` の値と、最後の `custom-title` エントリは 26/26 件で一致

---

## 3. トップレベル type <!-- dl-dmk6n5 -->

観測されたトップレベル type は 26 種。

### 3.1 会話系 <!-- dl-v4mbef -->

`uuid` と `parentUuid` で会話の木を作るエントリ。詳細は 5 章。

| type | 件数 | 内容 |
|------|------|------|
| `user` | 97,974 | 人間の入力、ツール実行結果、システムが差し込むメッセージ |
| `assistant` | 125,704 | 応答（text / thinking / tool_use） |
| `system` | 14,538 | 会話の区切り・要約・コマンド実行・エラー等 |
| `attachment` | 334,202 | 文脈として差し込まれる付加情報（hook 結果、編集ファイル等） |

### 3.2 セッションメタデータ系 <!-- dl-21z80s -->

`sessionId` と値のみを持つ小さなエントリ。詳細は 7 章。

| type | 件数 | 内容 |
|------|------|------|
| `ai-title` | 13,219 | 自動生成されたセッションタイトル |
| `custom-title` | 18,721 | 利用者が付けたセッションタイトル |
| `last-prompt` | 23,581 | 最後の人間の入力 |
| `agent-name` | 16,106 | セッション名 |
| `pr-link` | 5,338 | 作成・関連した PR |
| `continued-in` | 5 | 続きのセッション |
| `fork-context-ref` | 12 | フォーク元のセッション |
| `cost-state` | 680 | コスト・所要時間・追加削除行数の累計 |
| `tools-used` | 520 | 使用したツールの一覧 |
| `mode` | 22,648 | モード（観測値は `normal` のみ） |
| `permission-mode` | 21,435 | 権限モード |
| `queue-operation` | 12,651 | 入力キューの操作 |

### 3.3 ファイル履歴系 <!-- dl-8akntz -->

| type | 件数 | 内容 |
|------|------|------|
| `file-history-snapshot` | 6,588 | ファイル変更のスナップショット |
| `file-history-delta` | 1,929 | 変更ファイル単位の差分記録（`trackingPath`, `backup`） |

### 3.4 内部記録系 <!-- dl-vsmzmf -->

会話の内容を読む目的では使わない。秘密情報を含むものがある（9 章）。

| type | 件数 | 内容 |
|------|------|------|
| `api-request` | 63,018 | API リクエストの記録 |
| `api-request-blob` | 65,853 | API リクエスト本体（`hash`, `message`） |
| `api-request-shape` | 3,203 | リクエスト形状 |
| `api-request-route` | 2,702 | 送信経路（`provider`, `credential`） |
| `session-owner` | 16,757 | アカウント・組織の識別子 |
| `bridge-session` | 16,957 | リモート接続の情報 |
| `atis-latch` / `isolation-latch` | 23,243 / 9,341 | 内部状態 |

---

## 4. 会話系の共通フィールド <!-- dl-p2v9em -->

| フィールド | 型 | 説明 |
|-----------|-----|------|
| `type` | string | トップレベル type |
| `uuid` | string | エントリの識別子 |
| `parentUuid` | string / null | 親エントリの `uuid`。観測では 572,204 件中 572,203 件が同じファイル内の前方のエントリを指す |
| `timestamp` | string | ISO 8601（UTC） |
| `sessionId` | string | セッション識別子 |
| `isSidechain` | bool | Subagent 等の分岐会話か |
| `agentId` | string | Subagent 内のエントリで付く |
| `cwd` | string | 作業ディレクトリの絶対パス |
| `gitBranch` | string | Git ブランチ名 |
| `version` | string | Claude Code のバージョン |
| `entrypoint` | string | 起動元（`cli`, `orca`, `sdk-cli`, `claude-desktop`） |
| `userType` | string | 観測値は `external` のみ |
| `slug` | string | セッションの計画ファイル名。`~/.claude/plans/{slug}.md` と対応する（観測 617 件一致。不一致は計画ファイル未作成か自動削除済み）。1 ファイル内で常に 1 値 |
| `session_id` | string | 約 40〜50% に付く。通常は `sessionId` と同じ値。別セッションから続けたセッションの前半では、続ける前のセッションの ID を持つ（観測 18 ファイル）。セッションの識別には `sessionId` を使う |
| `sessionKind` | string | バックグラウンド実行時に `bg` |

---

## 5. 会話系エントリの詳細 <!-- dl-vm4f17 -->

### 5.1 `user` <!-- dl-66bdfn -->

#### 5.1.1 `message.content` の形 <!-- dl-bm86hk -->

`message.content` は文字列または ContentBlock の配列。

| 形 | 内容 |
|----|------|
| 文字列 | 人間の入力、システムが差し込むメッセージ、会話の要約 |
| `[{type: "tool_result"}]` | ツール実行結果（5.1.3） |
| `[{type: "text"}]` | 人間の入力、システムが差し込むメッセージ |
| `[{type: "image"}, {type: "text"}]` | 画像付きの入力 |

#### 5.1.2 人間の入力の見分け方 <!-- dl-f2xn12 -->

次のフィールドで、入力の出どころを判別する。

| フィールド | 観測値 | 説明 |
|-----------|--------|------|
| `isMeta` | true | システムが差し込むメッセージ。人間の入力ではない |
| `promptSource` | `typed`, `queued`, `suggestion_accepted`, `system`, `sdk` | 入力の経路。`typed` / `queued` / `suggestion_accepted` が人間の入力 |
| `origin.kind` | `human`, `peer`, `task-notification`, `coordinator`, `auto-continuation` | 発信元。`peer` は他のエージェント（Subagent の報告を含む） |
| `origin.handback` | true | Subagent の報告（5.1.6） |
| `turnOrigin` | `human`, `peer`, `sdk`, `task_notification`, `auto_continuation` | ターンの起点 |
| `isCompactSummary` | true | 会話の要約（5.1.5） |

- `promptSource` と `origin` が付くのは user エントリの約 8〜9% のみ
- `isMeta` と `promptSource: system` は、他のフィールドと同時に付く。観測では、`origin.kind: task-notification` のエントリ（1,599 件）はすべて `promptSource: system` を持ち、`origin.kind: peer`（2,559 件）と `auto-continuation`（1 件）は `isMeta: true` を持つ。発信元を知るには、`isMeta` と `promptSource` より先に `origin.kind` と `turnOrigin` を見る
- 両方とも無く `isMeta` でもない入力（観測 3,563 件。2026-12-22 の追補でメインセッションに 294 件）は、次のいずれか

| 内容 | 件数 | 見分け方 |
|------|------|---------|
| Subagent への最初の指示 | 2,844 | Subagent のファイルで `parentUuid` が null |
| フォークした Subagent への指示 | 12 | Subagent のファイルで、先頭が `fork-context-ref` |
| スラッシュコマンドの実行表示 | 478 | 本文が `<command-name>` / `<command-message>` で始まる |
| スラッシュコマンドの出力 | 211 | 本文が `<local-command-stdout>` で始まる |
| `/compact` の入力 | 12 | 本文が `/compact` で始まる |
| 中断の通知 | 291（追補） | 本文が `[Request interrupted` で始まる。Esc 等で応答を止めたときに差し込まれる。多くは `interruptedMessageId` を持つ。人間の入力ではない |

#### 5.1.3 ツール実行結果 <!-- dl-r3pt7s -->

```json
{
  "type": "user",
  "message": {"role": "user", "content": [
    {"type": "tool_result", "tool_use_id": "toolu_...", "content": "...", "is_error": true}
  ]},
  "toolUseResult": {},
  "sourceToolAssistantUUID": "..."
}
```

- `tool_use_id` で `assistant` の `tool_use.id` と対応づける
- `content` は文字列または配列
- `is_error` はエラー時に付く
- `toolUseResult` はツールごとの構造化結果。オブジェクト・文字列・配列のいずれか（6.3）
- `sourceToolAssistantUUID` は呼び出し元の assistant エントリの `uuid`

#### 5.1.4 却下・権限判定 <!-- dl-nqxz52 -->

| フィールド | 観測値 | 説明 |
|-----------|--------|------|
| `toolDenialKind` | `permission-rule`, `user-rejected`, `automode-blocked`, `automode-unavailable`, `interrupted`, `cancelled` | ツール呼び出しが拒否された理由。`cancelled` は 2.1.353 で初出（1 件） |
| `toolDenialBeforeRun` / `toolDenialByPerson` / `toolDenialAskedLater` | bool | 却下の補足（観測は `user-rejected`・`automode-blocked` の記録のみ） |
| `permissionDecision.decision` | `accept`, `reject` | 権限判定の結果 |
| `permissionDecision.source` | `config`, `user_temporary`, `user_permanent`, `user_reject`, `hook` | 判定の出どころ |
| `permissionDecision.reasonType` | `classifier`, `rule`, `subcommandResults`, `mode`, `hook`, `other`, `safetyCheck` | 判定の根拠 |
| `interruptedMessageId` | string | 中断された応答 |

#### 5.1.5 会話の要約（compact） <!-- dl-91b4d2 -->

- 会話の圧縮時、要約が `isCompactSummary: true` の user エントリとして記録される（`message.content` は文字列、観測 228 件）
- 同時に `system` の `compact_boundary` が記録される（5.3）

#### 5.1.6 Subagent の報告 <!-- dl-hesat9 -->

- Subagent は、`SubagentHandback` ツール（入力 `message`）で報告を返す。報告は、親のメインセッションに `user` エントリとして届く
- そのエントリは `origin.kind: peer`、`origin.handback: true`、`turnOrigin: peer`、`isMeta: true` を持つ。`origin` は `from`・`name`・`senderTaskId`・`handbackToolUseId`・`handbackReportText`・`body` 等も持つ（本文を含む）
- 観測（2026-12-22）: メインセッションの `origin.kind: peer` 2,685 件はすべて `origin.handback: true`。2,664 件は `origin` の値に同じセッションの Subagent の ID を含む
- `origin` を持たず `turnOrigin: peer` だけを持つエントリが 38 件ある。報告かどうかは構造から判別できない

### 5.2 `assistant` <!-- dl-rf0hy4 -->

#### 5.2.1 構造 <!-- dl-ndxe9q -->

```json
{
  "type": "assistant",
  "message": {
    "id": "msg_...", "role": "assistant", "model": "...",
    "content": [{"type": "tool_use", "id": "toolu_...", "name": "Read", "input": {}, "caller": {"type": "direct"}}],
    "stop_reason": "tool_use",
    "usage": {}
  },
  "requestId": "req_...",
  "apiBlockIndex": 0
}
```

- 1 エントリに 1 ブロック（観測: 63,574 応答中 63,571 応答で全エントリが 1 ブロック）
- 同じ応答のブロックは `message.id` で束ね、`apiBlockIndex` で順序づける
  - 観測: 同じ `message.id` のエントリは、他の応答を挟まず連続する（63,574/63,574）
  - 観測: `apiBlockIndex` は 0 から順に並ぶ（63,425 件。残り 12 件も昇順）
- ブロックの種類: `tool_use`（79,312）、`thinking`（28,788）、`text`（17,611）
- `stop_reason`: `tool_use`, `end_turn`, `stop_sequence`

#### 5.2.2 主な付加フィールド <!-- dl-27z3fd -->

| フィールド | 説明 |
|-----------|------|
| `attributionSkill` | 実行中の Skill（例: `forge:review`） |
| `attributionAgent` | 実行中のエージェント種別（例: `Explore`, `general-purpose`） |
| `attributionPlugin` | 実行中の plugin |
| `requestedModel` / `advisorModel` | 要求したモデル |
| `effort` | 推論の労力（`medium`, `low`） |
| `isApiErrorMessage` / `apiError*` | API エラー時の応答 |
| `thinkingDurationMs` | 思考時間 |

### 5.3 `system` <!-- dl-bypg0y -->

`subtype` で種類を判別する。

| subtype | 件数 | 主なフィールド | 内容 |
|---------|------|---------------|------|
| `stop_hook_summary` | 6,520 | `hookCount`, `hookInfos`, `hookErrors` | Stop hook の実行結果 |
| `turn_duration` | 6,323 | `durationMs`, `messageCount` | ターンの所要時間 |
| `away_summary` | 868 | `content` | 利用者が離れている間の要約 |
| `local_command` | 388 | `content`, `commandRun` | ローカルコマンド（スラッシュコマンド等）の実行 |
| `compact_boundary` | 226 | `compactMetadata`, `logicalParentUuid`, `content` | 会話圧縮の境界 |
| `informational` | 173 | `content`, `tag` | 情報通知 |
| `bridge_status` | 26 | `content`, `url` | リモート接続の状態 |
| `api_error` | 14 | `error`, `retryAttempt`, `maxRetries` | API エラーと再試行 |

- `compactMetadata.trigger`: `auto`（207）、`manual`（21）
- `compactMetadata` は `preTokens`, `postTokens`, `preservedMessages` 等も持つ
- `level`: `suggestion`, `info`, `notice`, `warning`, `error`

### 5.4 `attachment` <!-- dl-zrkj7j -->

`attachment.type` で種類を判別する。件数の 69% は `hook_success`。

| attachment.type | 件数 | 主なフィールド | 内容 |
|-----------------|------|---------------|------|
| `hook_success` | 230,958 | | hook 成功の通知 |
| `edited_text_file` | 1,299 | `filename`, `snippet` | 編集されたファイル |
| `file` | 534 | `filename`, `content`, `displayPath` | 文脈に読み込まれたファイル |
| `compact_file_reference` | 520 | `filename`, `displayPath` | 圧縮後に参照されたファイル |
| `queued_command` | 1,839 | `prompt`, `origin`, `commandMode` | キューに入った入力。Claude の作業中に入力された発言（`commandMode` が `prompt`）は、`user` の記録が作られず、ここにだけ残ることが多い |
| `invoked_skills` | 232 | `skills` | 起動された Skill |
| `nested_memory` | 525 | `path`, `content` | 読み込まれたメモリ・CLAUDE.md |
| `hook_system_message` | 7,088 | `content`, `hookName`, `hookEvent` | hook が出したメッセージ |
| `prompt_snapshot` | 6,294 | `systemPrompt`, `tools` | システムプロンプトのスナップショット |
| `remote_session_change` | 2,807 | `url`, `commit`, `pr` | リモートセッションの変化 |

- 上記以外に、`output_style`, `deferred_tools_record`, `total_tokens_reminder`, `environment`, `date`, `model`, `session_context`, `mcp_instructions_delta`, `instructions`, `credential_org`, `command_permissions`, `skill_listing`, `language` 等がある（観測 30 種以上）

---

## 6. ツール使用の記録 <!-- dl-wgqca8 -->

### 6.1 対応づけ <!-- dl-41fjj2 -->

- `assistant` の `tool_use.id` と、`user` の `tool_result.tool_use_id` が対応する
- `Agent` ツールの呼び出しと Subagent のログは、`agent-{agent_id}.meta.json` の `toolUseId` と、`toolUseResult.agentId` で対応する
- MCP ツールの名前は `mcp__{server}__{tool}`

### 6.2 主なツールの入力（`tool_use.input`） <!-- dl-pw9t5b -->

| ツール | 入力キー |
|--------|---------|
| `Read` | `file_path`, `offset`, `limit`, `pages` |
| `Edit` | `file_path`, `old_string`, `new_string`, `replace_all` |
| `Write` | `file_path`, `content` |
| `Bash` | `command`, `description`, `timeout`, `run_in_background` |
| `Grep` | `pattern`, `path`, `glob`, `output_mode` |
| `Agent` | `description`, `subagent_type`, `prompt`, `run_in_background`, `model` |
| `Skill` | `skill`, `args` |
| `AskUserQuestion` | `questions` |
| `WebFetch` / `WebSearch` | `url`, `prompt` / `query` |

### 6.3 主なツールの結果（`toolUseResult`） <!-- dl-akb24j -->

| ツール | 主なキー | 備考 |
|--------|---------|------|
| `Read` | `type`（`text` / `image` / `file_unchanged`）, `file` | |
| `Edit` | `filePath`, `oldString`, `newString`, `structuredPatch`, `originalFile`, `userModified` | `type` キーは無い |
| `Write` | `type`（`create` / `update`）, `filePath`, `content`, `structuredPatch`, `originalFile` | |
| `Bash` | `stdout`, `stderr`, `interrupted`, `persistedOutputPath` | 大きな出力は `tool-results/` に退避される |
| `Agent` | `status`, `agentId`, `prompt`, `outputFile` | |
| `Skill` | `success`, `commandName` | |
| `AskUserQuestion` | `questions`, `answers` | 利用者の回答を含む |

- `toolUseResult` が文字列の場合がある（観測 2,257 件）
  - エラー時（2,050 件）: `Error: ...` 形式のメッセージ、または `User rejected tool use`。`tool_result.is_error` が true
  - それ以外（207 件）: MCP ツールが返した JSON テキスト

### 6.4 `structuredPatch` <!-- dl-t17b43 -->

```json
{"oldStart": 10, "oldLines": 3, "newStart": 10, "newLines": 4, "lines": [" 変更なし", "-削除行", "+追加行"]}
```

---

## 7. セッションメタデータ系の詳細 <!-- dl-mfv266 -->

| type | フィールド | 説明 |
|------|-----------|------|
| `ai-title` | `aiTitle` | 自動生成タイトル |
| `custom-title` | `customTitle` | 利用者が付けたタイトル。`{session_id}/custom-title.json` にも保存される |
| `last-prompt` | `lastPrompt`, `leafUuid` | 最後の人間の入力と、その時点の末端エントリ |
| `agent-name` | `agentName` | セッション名 |
| `pr-link` | `prNumber`, `prUrl`, `prRepository`, `timestamp` | PR |
| `continued-in` | `continuedInSessionId`, `timestamp` | 続きのセッション |
| `fork-context-ref` | `parentSessionId`, `parentLastUuid`, `contextLength`, `agentId` | フォーク元 |
| `cost-state` | `totalCostUSD`, `totalDuration`, `totalLinesAdded`, `totalLinesRemoved`, `modelUsage` | 累計値 |
| `tools-used` | `tools` | 使用したツール |
| `permission-mode` | `permissionMode` | `auto`, `acceptEdits`, `plan` 等 |
| `queue-operation` | `operation`, `content`, `reason` | `operation`: `enqueue`, `dequeue`, `remove`, `popAll` |

---

## 8. Subagent <!-- dl-mxrtab -->

- ログ: `{session_id}/subagents/agent-{agent_id}.jsonl`。エントリに `agentId` が付く
- メタデータ: `{session_id}/subagents/agent-{agent_id}.meta.json`

| フィールド | 説明 |
|-----------|------|
| `agentType` | エージェント種別 |
| `description` | 起動時の説明 |
| `toolUseId` | 親セッションの `Agent` ツール呼び出しの `tool_use.id` |
| `spawnDepth` / `parentAgentId` | 入れ子の深さと親 |
| `finished` / `isBuiltIn` / `isFork` / `model` / `spawnMode` 等 | 2026-12-22 の追補で観測。`worktreePath` / `worktreeBranch` / `spawnedWithWorktree` は worktree で動いた Subagent（12 件）に付く |
| `model` | 使用モデル |
| `finished` | 完了したか |
| `isFork` / `worktreePath` / `worktreeBranch` | フォーク・worktree で起動した場合 |

---

## 9. 秘密情報・個人情報 [MANDATORY] <!-- dl-vy77mk -->

ログには秘密情報・個人情報が含まれる。ログを読む実装は、次に従う。

- **NEVER** 出力しないフィールド
  - `api-request-route.credential`
  - `session-owner` の `accountUuid`, `organizationUuid`
  - `bridge-session` の `ownerAccountUuid`, `ownerOrganizationUuid`
  - `attachment.type = credential_org` のエントリ
  - `api-request`, `api-request-blob`, `api-request-shape` の本体
  - `prompt_snapshot.systemPrompt`
- 会話に出た本文（ツールの入出力、人間の入力、応答の本文）は、出力してよい
  - API キー・トークン等が混入しうるが、会話の時点でモデルに渡っていた内容であり、読み返しても新たに漏れることはない
  - ただし、読み返した本文は、読み返したセッションのログにも記録される。元のログが自動削除（1.5）された後も残る

---

## 10. 公式の読み取り API（Claude Agent SDK）[IMPORTANT] <!-- dl-gx9z93 -->

公式ドキュメントは、transcript のエントリ形式を Claude Code の内部仕様とし、版ごとに変わるため直接解析する script は壊れうると明記している。読み取りには Agent SDK の関数が推奨されている。

| 関数（Python / TypeScript） | 取得できるもの |
|---------------------------|---------------|
| `list_sessions` / `listSessions` | セッション一覧（`sessionId`, `summary`, `customTitle`, `firstPrompt`, `gitBranch`, `cwd`, `tag`, `createdAt`, `lastModified`, `fileSize`）。本文は含まない |
| `get_session_info` / `getSessionInfo` | 1 セッションの上記情報 |
| `get_session_messages` / `getSessionMessages` | メッセージ（`type`, `uuid`, `session_id`, `message`（生の内容）, `parent_tool_use_id`, `parent_agent_id`）。Python は user / assistant のみ |
| `list_subagents` / `listSubagents` | Subagent の一覧 |
| `get_subagent_messages` / `getSubagentMessages` | Subagent のメッセージ |

- 対応版: Python `claude-agent-sdk` 0.1.46 以降（Subagent 系は 0.1.60 以降）、TypeScript `@anthropic-ai/claude-agent-sdk` 0.2.53 以降（Subagent 系は 0.2.89 以降）。CHANGELOG による

### 10.1 返却範囲の実測（Python 0.2.190、2026-12-10）[IMPORTANT] <!-- dl-wt40em -->

- `get_session_messages` は、セッションの全履歴ではなく、**最後の会話圧縮以降の現在の会話の枝**だけを返す
  - 圧縮のあるセッション（20 件）: 返却の先頭は最後の要約（`isCompactSummary`）で、それ以前は返らない。最大のセッションでは user / assistant 29,659 件中 208 件のみ
  - 圧縮の無いセッション: `isMeta` のエントリを除き、ほぼ全件を返す
  - 全 113 セッション合計: user / assistant 121,008 件中 11,985 件（約 10%）
- `SessionMessage.message` は API のメッセージ形式（`role`, `content` 等）。エントリの `timestamp`, `cwd`, `gitBranch`, `toolUseResult`, `toolDenialKind` 等は含まれない
- メインセッションのメッセージでは `parent_tool_use_id` / `parent_agent_id` は常に null。`get_subagent_messages` の結果では `parent_tool_use_id` が付く
- `list_subagents` はエージェント ID の文字列のリストを返す（ファイル数と一致: 683/683）
- `list_sessions` は全 113 セッションを 0.1 秒で返す。`summary`, `first_prompt`, `custom_title`, `created_at`, `last_modified` 等を含む
- 結論: SDK は会話の再開に必要な文脈を読む用途に合う。圧縮前の履歴・付加情報を含む全履歴を読むには、ファイルの直接解析が必要
- 出典: https://code.claude.com/docs/en/agent-sdk/sessions.md 、https://code.claude.com/docs/en/agent-sdk/python.md 、https://code.claude.com/docs/en/agent-sdk/typescript.md 、各 SDK の CHANGELOG
