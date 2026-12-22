# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## AI Interaction Language [MANDATORY]

**すべての対話は日本語で実施すること**
- 技術用語・英単語はそのまま使用可能
- ソースコードのコメントも必ず日本語で記述

## Project Overview

Claude Code の会話ログ（`~/.claude/projects/` 配下の JSONL）を Claude 自身が読み、過去の作業記録を思い出せるようにする Claude Code plugin（Skill + script）を開発する。

- 旧来の macOS SwiftUI アプリ（CCMonitor）は廃止した。過去の実装は git 履歴に残っている
- ログ形式の仕様は `specs/shared/CLAUDE_CODE_LOG_SPEC.md` にまとめてある。要件定義は `specs/log-reader/` にある。次の工程は設計（`/forge:start-design`）

## Required Reading [MANDATORY]

### 作業タスク実施の基本フロー

```
作業タスクを受け取る
    ↓
rules/ からルール文書を特定する（/forge:query-db-rules で検索する）
    ↓
specs/ から要件定義書・設計書を特定する（/forge:query-db-specs で検索する）
    ↓
必要となる文書セット**全て**読む（または、subagentに渡す）
    ↓
作業タスクを実行
```

文書の置き場は `.doc_structure.yaml` で宣言している。

## Critical Documentation Structure

```text
specs/                              # プロジェクト仕様（要件定義書・設計書）
├── {feature}/                      # Feature単位のディレクトリ
│   ├── requirements/               # 要件定義書
│   ├── glossary/                   # 用語集
│   ├── design/                     # 設計書
│   └── plan/                       # 開発計画
└── shared/                         # 共有文書（ログ形式仕様）

rules/                              # 開発ルール（遵守必須）
└── core/project_rule.md            # このプロジェクト固有の決まり（言語・ファイルヘッダー・優先順位・役割分担）
```

文書の書式・書き方・レビュー観点は、forge の内蔵文書（要件・設計・計画の書式、文書スタイル指針、レビュー観点）に従う。`rules/` には、forge に無いこのプロジェクト固有の決まりだけを置く。

```text

.claude/.temp/                      # 一時ファイル保存（git管理外）
```

## Important Constraints [MANDATORY]

- **Japanese comments required** in source code（全コードコメントは日本語）
- **要件定義書（specs/{feature}/requirements/）が最優先**（すべてのドキュメントに優先）
- **文書不整合の即時報告** [MANDATORY]: `rules/`、`specs/`、`.claude/` 内の文書で不整合・矛盾を発見した場合、作業を中断して最優先でユーザーに報告すること
- **ログの本文を直接読まない**: ログには秘密情報（認証情報・アカウントID等）が含まれる。調査・処理は script で行い、出力は構造・件数・必要な抜粋に限る
- **既存コード参考必須**: 新規コード作成前に、既存の類似実装を検索して参考にすること
- **検索インデックスの更新**: `specs/` の文書を追加・変更・削除したら `/forge:update-db-specs` を、`rules/` の文書なら `/forge:update-db-rules` を実行し、検索インデックスを最新にすること
- **ファイルヘッダーのCreated by**: git config user.nameの値を使用

## important-instruction-reminders

Do what has been asked; nothing more, nothing less.
NEVER create files unless they're absolutely necessary for achieving your goal.
ALWAYS prefer editing an existing file to creating a new one.
NEVER proactively create documentation files (*.md) or README files. Only create documentation files if explicitly requested by the User.
