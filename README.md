# Teamstream

Claude Code、Codex、Google Antigravity CLI（agy）を同じ作業ディレクトリで並行起動する、端末用の共有メモです。AIが公開応答に書いた短いメモと、利用者が入力した追記・判断が、同じ時系列に並びます。

## 起動

Python 3.10 以降と、利用するAIのログイン済みCLIが必要です。Linux と Android の z2term を想定しています。Pythonの追加パッケージは不要です。

リポジトリ直下から起動します。作業対象とメモの保存先を指定できます。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --share
~~~

参加者を指定しなければ `codex`、`claude`、`agy` の3つを起動します。`--agent 名前=種類` を繰り返すと同じ種類のAIを複数起動できます。`--acp 名前 '起動コマンド'` で別の ACP v1 対応AIも参加できます。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --share \
  --agent design=claude --agent editor=codex --agent review=agy \
  --acp extra 'opencode acp' --notebook /path/to/new-team-notes.md
~~~

`--notebook` を省くと、起動時に表示する `/tmp` のMarkdownファイルへ書き込みます。保存先を指定する場合は新しいファイル名を使います。起動ごとに新しい会話を開き、メモは終了後もファイルに残ります。`/tmp` の保存期間は端末に依存します。

## メモを使う

| 入力 | 動作 |
| --- | --- |
| `/all 変更案を調べ、根拠のファイルと行をメモしてください` | 全員に同時に依頼します。 |
| `@agy 既存の設定との互換性を確認してください` | 指定したAIに依頼します。作業中なら次の依頼として保留します。 |
| `/decide 既存の設定形式を維持します` | 利用者の判断を記録し、共有ONの間は優先配信します。 |
| `/note 変更対象は設定の読み込み部分です` | 利用者のメモを記録します。通常の文章入力も同じです。 |
| `/share on`、`/share off` | 共有を切り替えます。既定はOFFです。 |
| `/status`、`/quit` | 稼働状況と保留件数を見ます。終了時は起動したCLIも閉じます。 |

AIにはメモの書式を開始時に伝えます。`[[memo: 旧設定も読める。config.py:42]]` は全員に、`[[memo @editor: 旧形式の分岐を残してください]]` は指定した担当へ届きます。投稿の閉じ括弧まで出た時点で画面とファイルに追記します。未完の文や通常の応答、ツールログはモデル間の共有に使いません。

共有をOFFにするとAIからの新規投稿と保留中の配信が止まります。記録済みのメモとCLIへ渡った入力は残ります。利用者自身のメモはOFF中もファイルに記録します。共有順序とメモの受信枠は各AIの会話に依存します。編集を依頼する場合は、同じファイルに複数の担当を割り当てないようにしてください。

## 作業中に届くタイミング

| AI | メモの受信 |
| --- | --- |
| Codex | App Server の `turn/steer` で稼働中のターンに渡します。 |
| agy | ACP の追加 `session/prompt` によるステアリングで稼働中のターンに渡します。処理の切り替わりと重なると次のターンとして扱われる場合があります。 |
| Claude Code | `PostToolUse` と `PostToolUseFailure` フックで、ツールの実行後にメモを追加します。ツールを呼ばずに応答を終えた場合は、次に人が依頼するときに渡します。 |
| その他の ACP v1 | 応答の途中から投稿できます。受信したメモは次に人が依頼するときに渡します。 |

通常メモは1件600 UTF-8バイト、受け手に一度に2件、1ターンに4件まで渡します。トークン数はモデルによって変わります。最近の同文投稿を省き、待機中のAIには次の依頼と一緒に渡すことで、会話の往復とコンテキストの増加を抑えます。保留はAIごとに12件です。枠を超えた通常メモはキューから外れ、元の投稿はメモファイルに残ります。利用者の判断は通常メモより先に取り出します。

操作を承認する場合は画面に出る番号を `/allow 番号` または `/deny 番号` に渡します。CLIのサンドボックスと権限設定が適用されます。現在の端末で扱えない承認・質問方式は、CLI側へ未対応として返ります。

## 連携仕様

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Claude Code のストリーミング出力](https://code.claude.com/docs/en/headless#stream-responses) と [フック](https://code.claude.com/docs/en/hooks#posttooluse)
- [Antigravity CLI の ACP 接続](https://antigravity.google/docs/acp/)
- [ACP のターンとストリーミング](https://agentclientprotocol.com/protocol/v1/prompt-turn)
- [OpenCode の ACP 接続](https://opencode.ai/docs/cli/acp/)
