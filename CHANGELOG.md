# Changelog

## [v2.6.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.5.2...v2.6.0) - 2026-12-24

- fix: get_ticket_audits でリスト形式の値とエラー文の氏名・住所をマスクする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/31
- feat: get_kb_article で記事の HTML と公開状態を取得できるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/32
- feat: チケットの添付ファイルを一覧表示し、画像を見られるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/34
- feat: チケットに添付された CSV・テキスト・PDF の中身を読めるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/35

## [v2.5.2](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.5.1...v2.5.2) - 2026-12-24

- feat: チケットにタグを追加する add_ticket_tags を追加する by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/28
- fix: 公開中のヘルプ記事の変更を既定で拒否し、記事用の許可設定を分ける by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/30

## [v2.5.1](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.5.0...v2.5.1) - 2026-12-17

- fix: get_ticket_audits で満足度コメントなどの自由記述を伏せ、ID や英語の表示を名前・日本語にする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/26

## [v2.5.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.4.0...v2.5.0) - 2026-12-17

- feat: チケットの変更履歴 (audit) を取得する get_ticket_audits を追加する by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/24

## [v2.4.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.3.0...v2.4.0) - 2026-12-03

- feat: 記事にも画像を入れられるようにし、画像ごとに大きさを指定できるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/22

## [v2.3.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.2.0...v2.3.0) - 2026-12-03

- feat: 社内メモの本文にアイコン画像をアップロードして入れられるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/20

## [v2.2.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.1.0...v2.2.0) - 2026-12-03

- feat: add_internal_note で本文を HTML でも投稿できるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/18

## [v2.1.0](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.0.2...v2.1.0) - 2026-11-10

- feat: 返信下書きと実際の返信を比較できるようにする by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/13
- feat: チケットのカスタムフィールドの定義一覧・絞り込み・一覧表示 by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/14
- fix: 必須設定が空のとき、開けない認可 URL ではなく直し方を返す by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/15

## [v2.0.2](https://github.com/OhshiroC/zendesk_mcp_server/compare/v2.0.1...v2.0.2) - 2026-11-09

- feat: get_ticket でチケットのカスタムフィールドを返す by @rnakamura224 in https://github.com/OhshiroC/zendesk_mcp_server/pull/5
- feat: チケットに社内メモを投稿する add_internal_note を追加する by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/11

## [v2.0.1](https://github.com/OhshiroC/zendesk_mcp_server/commits/v2.0.1) - 2026-11-09

- setup for Claude Code plugin by @handlename in https://github.com/OhshiroC/zendesk_mcp_server/pull/1
- feat: .mcpb バンドルをビルド可能にする by @handlename in https://github.com/OhshiroC/zendesk_mcp_server/pull/2
- feat: Zendesk 応答の個人情報(PII)をマスクする by @handlename in https://github.com/OhshiroC/zendesk_mcp_server/pull/3
- feat: Zendesk 応答の氏名・住所をマスクする by @handlename in https://github.com/OhshiroC/zendesk_mcp_server/pull/4
- Feature/oauth by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/7
- SSL 証明書検証を有効化する by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/8
- fix: Windows で stdio が UTF-8 にならず MCP 通信が壊れる問題を修正 by @OhshiroC in https://github.com/OhshiroC/zendesk_mcp_server/pull/9
- feat: tagpr と release の workflow で .mcpb を配布する by @handlename in https://github.com/OhshiroC/zendesk_mcp_server/pull/6
