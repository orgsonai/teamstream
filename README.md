# Teamstream

Claude Code、Codex、Google Antigravity CLI（agy）を同じ作業ディレクトリで並行起動する、端末用の共有メモです。AIが公開応答に書いた短いメモと、利用者が入力した追記・判断が、同じ時系列に並びます。

## 起動

Python 3.10 以降と、利用するAIのログイン済みCLIが必要です。通常の Linux 端末と Android の z2term で使えます。Pythonの追加パッケージは不要です。

リポジトリ直下から起動します。作業対象とメモの保存先を指定できます。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --share
~~~

端末から新規起動すると、最初に参加AIを選べます。`2` なら Claude Code だけ、`1 3` なら Codex と agy です。選んだAIごとにモデルIDを入力し、CLIの既定モデルを使う場合は Enter を押します。Claude Code には `sonnet` や `opus` の別名も使えます。

コマンドで直接指定する場合は、`--agent` にAIの種類、`--model` に参加名とモデルIDを渡します。`--all` は標準の3種類を起動します。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --share \
  --agent claude --agent codex --model claude=sonnet --model codex=gpt-6.2-sol
~~~

`--agent 名前=種類` を繰り返すと、同じ種類のAIも別名で起動できます。`--model` にはその名前を使います。`--acp 名前 '起動コマンド'` で別の ACP v1 対応AIも参加できます。ACP エージェントのモデルを指定できるのは、接続先がモデル選択を公開している場合です。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --share \
  --agent design=claude --agent editor=codex --agent review=agy \
  --acp extra 'opencode acp' --notebook /path/to/new-team-notes.md
~~~

`--notebook` を省くと、`$XDG_STATE_HOME/teamstream/`（未設定なら `~/.local/state/teamstream/`）の作業先ごとのフォルダに Markdown を保存します。ファイルのフルパスは起動時と `/status` で確認できます。保存先を指定する場合は新しいファイル名を使います。

## 途中から再開する

同じ作業先で前回のメモとAIの会話を開くには `--resume` を付けます。

~~~sh
python3 26_teamstream/teamstream.py --cwd /path/to/project --resume
~~~

特定の回を選ぶ場合は `--resume /path/to/team-notes.md` で開きます。メモの隣にある `.teamstream.json` を使って、作業先・共有設定・各AIの会話を復元します。前回の指示・公開応答と共有メモは画面に読み込まれ、`/history` でも表示できます。`/view all` で通常の画面に戻れます。追加の ACP を使った回は、元の `--acp` 引数も指定します。

再開時は前回終了時の参加AIとモデル指定を使います。参加AIやモデルを変えて続ける場合は、`--resume` に `--agent` や `--model` を追加します。

会話履歴はメモと同じフォルダの `.chat.jsonl` に保存します。過去の回でこのファイルがない場合は、保存済みの会話IDから、端末に残る Codex と Claude Code の公開メッセージを読み込みます。履歴画面には会話と共有メモをそれぞれ直近300件まで読み込みます。会話IDが保存されていない旧版のメモは、作業先を指定して `--resume` にメモのフルパスを渡せます。

## 作業中に参加・除名する

Teamstream の入力欄で操作します。

| 入力 | 動作 |
| --- | --- |
| `/join claude sonnet` | Claude Code を Sonnet で途中参加させます。モデルIDを省略すると、保存済みの指定またはCLIの既定を使います。 |
| `/join reviewer=codex` | Codex を `reviewer` という名前で参加させます。 |
| `/join-acp extra "opencode acp"` | OpenCode などの ACP 対応AIを参加させます。モデルを指定する場合は、起動コマンドの後ろにモデルIDを付けます。 |
| `/kick reviewer` | 指定したAIの接続・作業を停止します。 |

参加後は `@reviewer 調査してください` のように依頼します。共有ONで参加したAIには、その起動中の直近の共有メモが次の依頼時に届きます。除名しても記録済みのメモと保存済みの会話は残ります。停止後に同じ名前・種類で参加すると、その会話を再開します。

## メモを使う

| 入力 | 動作 |
| --- | --- |
| `変更案を調べ、根拠のファイルと行をメモしてください` | 通常の文章を入力すると全員に同時に依頼します。`/all` を付けても同じです。 |
| `@agy 既存の設定との互換性を確認してください` | 指定したAIに依頼します。作業中なら次の依頼として保留します。 |
| `/decide 既存の設定形式を維持します` | 利用者の判断を記録し、共有ONの間は優先配信します。 |
| `/note 変更対象は設定の読み込み部分です` | 利用者のメモを記録します。 |
| `/share on`、`/share off` | 共有を切り替えます。既定はOFFです。 |
| `/view all`、`/view notes`、`/view claude` | 全体、共有メモ、指定したAIの作業ログを切り替えます。 |
| `/history` | 保存された指示・公開応答・共有メモを表示します。 |
| `/status`、`/quit` | 稼働状況と保留件数を見ます。終了時は起動したCLIも閉じます。 |

AIにはメモの書式を開始時に伝えます。`[[memo: 旧設定も読める。config.py:42]]` は全員に、`[[memo @editor: 旧形式の分岐を残してください]]` は指定した担当へ届きます。投稿の閉じ括弧まで出た時点で画面とファイルに追記します。AIがメモを投稿せずに応答を終えた場合は、共有ONのときに限り、公開応答の先頭から短い抜粋を1件記録します。

## ステータスバーと作業ログ

下部に作業先、共有状態、各AIのモデル名と稼働状態、5時間・週次の**消費率**を表示します。利用枠の `—` は、CLIから値が届いていないことを示します。Claude Code の利用枠はモデル応答後に更新されます。画面が狭い場合は Tab で表示するAIを切り替え、`/status` で全員の状態を表示できます。

依頼を受け付けると「依頼先」に参加名が出ます。作業中は下部バーの名前の左にある1文字が回ります。操作の確認が必要になると、承認番号と操作方法を入力欄の上に固定表示します。

作業ログには、CLIが配信した応答・計画・公開の進捗や要約・ツール実行の情報が流れます。各投稿は `[AI名 · モデル名]` で始まります。モデル名だけを Claude は紫、Codex は水色、agy は緑で表示します。作業ログは画面上で見られます。共有メモに残るのはメモ、利用者の判断、公開応答の短い抜粋です。非公開の推論過程の全文は取得できません。

画面は Page Up / Page Down または上下キーでスクロールできます。固定表示が使えない端末やスクリプトでは `--plain` で従来の行出力を使えます。

共有をOFFにするとAIからの新規投稿と保留中の配信が止まります。記録済みのメモとCLIへ渡った入力は残ります。利用者自身のメモはOFF中もファイルに記録します。共有順序とメモの受信枠は各AIの会話に依存します。編集を依頼する場合は、同じファイルに複数の担当を割り当てないようにしてください。

## 作業中に届くタイミング

| AI | メモの受信 |
| --- | --- |
| Codex | App Server の `turn/steer` で稼働中のターンに渡します。 |
| agy | ACP の追加 `session/prompt` によるステアリングで稼働中のターンに渡します。処理の切り替わりと重なると次のターンとして扱われる場合があります。 |
| Claude Code | `PostToolUse` と `PostToolUseFailure` フックで、ツールの実行後にメモを追加します。ツールを呼ばずに応答を終えた場合は、次に人が依頼するときに渡します。 |
| その他の ACP v1 | 応答の途中から投稿できます。受信したメモは次に人が依頼するときに渡します。 |

通常メモは1件600 UTF-8バイト、受け手に一度に2件、1ターンに4件まで渡します。トークン数はモデルによって変わります。同じ投稿者からの最近の重複を省き、待機中のAIには次の依頼と一緒に渡すことで、会話の往復とコンテキストの増加を抑えます。保留はAIごとに12件です。枠を超えた通常メモはキューから外れ、元の投稿はメモファイルに残ります。利用者の判断は通常メモより先に取り出します。

`/approvals` で承認待ちの操作内容を再表示できます。内容を確認して `/allow 番号` で許可するか、`/deny 番号` で拒否します。保留が1件の場合は番号を省略できます。CLIのサンドボックスと権限設定が適用されます。現在の端末で扱えない承認・質問方式は、CLI側へ未対応として返ります。

## 連携仕様

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Claude Code のストリーミング出力](https://code.claude.com/docs/en/headless#stream-responses) と [フック](https://code.claude.com/docs/en/hooks#posttooluse)
- [Claude Code の利用枠項目](https://code.claude.com/docs/en/statusline#rate-limit-usage)
- [Antigravity CLI の ACP 接続](https://antigravity.google/docs/acp/) と [モデルの利用枠](https://antigravity.google/docs/cli/commands/usage/)
- [ACP のターンとストリーミング](https://agentclientprotocol.com/protocol/v1/prompt-turn)
- [OpenCode の ACP 接続](https://opencode.ai/docs/cli/acp/)
