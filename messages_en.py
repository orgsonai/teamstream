"""English texts. The key is the Japanese text in the source, with its numbered fields."""

TEXT = {
    "別フォルダで作業中のAIのモデルは変えられません":
        "The model of an AI in a separate folder cannot be changed",
    "{0} は別フォルダの依頼専用です。追加の指示は @{0} <text> で送ってください":
        "{0} is there only for the request in its separate folder. Add instructions with @{0} <text>",
    "未取り込み":
        "not merged",
    "別フォルダの作業":
        "Work in separate folders",
    "/worktree merge N で作業先に取り込む · /worktree drop N で捨てる":
        "/worktree merge N brings it into the project · /worktree drop N discards it",
    "別フォルダの作業はありません。始めるには /worktree [@name] <text>":
        "There is no work in separate folders. Start some with /worktree [@name] <text>",
    "/worktree で番号を確認して、/worktree {0} N で指定してください":
        "See the numbers with /worktree, then use /worktree {0} N",
    "{0} が作業中です。止めるには /stop @{0}":
        "{0} is still working. Stop it with /stop @{0}",
    "作業先に参加しているAIを指定してください":
        "Name an AI that takes part in the project",
    "別フォルダで同時に作業できるのは{0}件までです":
        "At most {0} requests can run in separate folders at the same time",
    "別フォルダ #{0} を捨てました":
        "Discarded separate folder #{0}",
    "別フォルダの作業を始められませんでした":
        "Could not start the work in a separate folder",
    "{0} が別フォルダで始めます {1}":
        "{0} starts in a separate folder {1}",
    "変更は別フォルダに残しています。取り込むには /worktree merge {0}、捨てるには /worktree drop {0}\n{1}":
        "The changes are kept in the separate folder. Merge them with /worktree merge {0} or discard them with /worktree drop {0}\n{1}",
    "{0} の作業が途中で終わりました":
        "The work of {0} ended early",
    "{0} の作業が終わりました。ファイルの変更はありません":
        "{0} has finished without changing any files",
    "同じ箇所が作業先でも変わっていました。{0} が別フォルダで直します: {1}":
        "The same places changed in the project too. {0} sorts it out in the separate folder: {1}",
    "競合の印が残っています: {0}":
        "There are still conflict marks in: {0}",
    "別フォルダ #{0} の変更は、作業先の作業の区切りで取り込みます":
        "The changes of separate folder #{0} are merged at the next break of the work in the project",
    "別フォルダ #{0} の変更を作業先に取り込みました（{1}ファイル）。取り消すには /undo run":
        "Merged the changes of separate folder #{0} into the project ({1} files). /undo run takes them back",
    "別フォルダ #{0} の変更は、すでに作業先にあります":
        "The project already has the changes of separate folder #{0}",
    "取り込めなかったファイル: {0}":
        "Files that could not be merged: {0}",
    "同じ箇所が作業先でも変わっていました。次のファイルの印を直してから、もう一度 /worktree merge {0} を使ってください: {1}\n{2}":
        "The same places changed in the project too. Resolve the marks in these files, then use /worktree merge {0} again: {1}\n{2}",
    "取り込んでいない別フォルダの作業が{0}件あります。/worktree で確認できます":
        "Work in {0} separate folders has not been merged. See /worktree",
    "{0} の作業が終わりました":
        "{0} has finished",
    "{0} の作業が止まりました":
        "{0} has stopped",
    "{0} が承認を待っています":
        "{0} is waiting for your approval",
    "{0} が質問への回答を待っています":
        "{0} is waiting for your answer",
    "/undo、/undo run、/undo redo のどれかを指定してください":
        "Use /undo, /undo run or /undo redo",
    "AIの作業が終わってから /undo を使ってください":
        "Use /undo after the AIs have finished",
    "やり直せる取り消しはありません":
        "There is nothing to redo",
    "変更を記録できないため取り消せません: {0}":
        "Nothing to undo, because the changes could not be recorded: {0}",
    "取り消せる変更はありません。この起動でAIがファイルを変えた依頼が対象です":
        "There is nothing to undo. Only requests in which an AI changed files since this start count",
    "この依頼の変更を取り消すには /undo run":
        "/undo run takes back the changes of this request",
    "この間にコミットまたはブランチの切り替えがあります。Git の履歴は変えず、ファイルだけを戻します":
        "There was a commit or a change of branch meanwhile. Only the files go back, the Git history stays",
    "取り消す変更  残り{0}件":
        "Changes to undo, {0} left",
    "取り消しました（{0}ファイル）: {1}":
        "Undone ({0} files): {1}",
    "取り消しを元に戻しました（{0}ファイル）: {1}":
        "Redone ({0} files): {1}",
    "後から変わったか、記録の対象外のため、触らなかったファイル: {0}":
        "Left alone, because they changed later or are not recorded: {0}",
    "ファイルはすでにその状態です":
        "The files already are in that state",
    "この接続はモデルの切り替えに対応していません": "This connection cannot change the model",
    "この接続は思考量の切り替えに対応していません": "This connection cannot change the effort",
    "この接続は権限モードの切り替えに対応していません": "This connection cannot change the permission mode",
    "この接続は新しい会話への切り替えに対応していません": "This connection cannot start a new conversation",
    "この接続は作業の中断に対応していません": "This connection cannot interrupt work",
    "この接続は作業中の追加指示に対応していません": "This connection cannot take instructions during work",
    "この接続は会話の圧縮に対応していません": "This connection cannot compact the conversation",
    "CLI との接続が終了しました": "The connection to the CLI has ended",
    "未対応のクライアント要求: {0}": "Unsupported client request: {0}",
    "この ACP エージェントはモデル選択を公開していません": "This ACP agent offers no choice of models",
    "CLI の接続が閉じています": "The connection to the CLI is closed",
    "Codex の設定に未対応の項目があります。項目名は次の行を確認してください。":
        "The Codex settings contain an unsupported entry. The next line names it.",
    "利用できないモデル: {0}。選択肢: {1}": "Model not available: {0}. Choices: {1}",
    "利用できない思考量: {0}。選択肢: {1}": "Effort not available: {0}. Choices: {1}",
    "Codex のターンが始まるまで保留": "Waiting for the Codex turn to start",
    "Codex のターンは終了しています": "The Codex turn has ended",
    "このクライアントは ACP v1 に対応しています": "This client supports ACP v1",
    "ACP が会話 ID を返しませんでした": "ACP returned no session ID",
    "この接続で使えない権限モードです: {0}": "Permission mode not available on this connection: {0}",
    "この ACP 接続先は /compact を公開していません": "This ACP agent does not offer /compact",
    "agy のターンは終了しています": "The agy turn has ended",
    "Claude のターンは終了しています": "The Claude turn has ended",
    "CLI の通信エラー: {0}": "Communication error with the CLI: {0}",
    "実行": "Run",
    "この操作には今回のみ許可する選択肢がありません": "This operation offers no way to allow it just once",
    "Claude から圧縮の完了通知がありませんでした": "Claude did not report that compacting finished",
    "要求エラー": "request error",
    "Codex からの追加権限要求を却下しました": "Refused a request by Codex for more permissions",
    "ログインしない": "Do not log in",
    "ログインが必要です。方法を選んでください（{0}）": "A login is needed. Choose how to log in ({0})",
    "ログインしていません: {0}": "Not logged in: {0}",
    "ログインを始めました。ブラウザが開いたら、そこで続けてください": "Login started. If a browser opens, continue there",
    "ログインできませんでした: {0}": "Could not log in: {0}",
    "ログインしました": "Logged in",
    "この ACP エージェントは会話の再開に対応していません": "This ACP agent cannot resume conversations",
    "なし": "none",
    "ACP がモデル変更を確認しませんでした: {0}": "ACP did not confirm the model change: {0}",
    "自動承認に切り替えられませんでした: {0}": "Could not switch to automatic approval: {0}",
    "Claude との接続が終了しました": "The connection to Claude has ended",
    "応答を検討中": "Thinking about the reply",
    "Claude CLI エラー": "Claude CLI error",
    "完了": "completed",
    "応答": "Response",
    "{0} を表示できません: {1}": "Could not show {0}: {1}",
    "応答なし": "no response",
    "、": ", ",
    "{0}  {1}/{2}  ↑↓ 選択 · Enter 決定 · 入力で絞り込み · Esc":
        "{0}  {1}/{2}  ↑↓ choose · Enter confirm · type to filter · Esc",
    "作業先に未コミットの変更はありません": "The project has no uncommitted changes",
    "未コミットの差分": "Uncommitted changes",
    "ステージ済みの差分": "Staged changes",
    "未ステージの差分": "Unstaged changes",
    "差分が長いため途中まで表示しました。/diff <path> で絞り込めます":
        "The diff is long, so only part of it is shown. Narrow it down with /diff <path>",
    "未追跡ファイル\n": "Untracked files\n",
    "未追跡ファイル一覧は途中まで表示しました": "Only part of the untracked files is shown",
    "Git 終了コード {0}": "Git exit code {0}",
    "以前の返信": "Earlier replies",
    "ほか{0}件": "{0} more",
    "質問 {0}": "Question: {0}",
    "{0} が作業中": "{0} is working",
    "\n… {0:,} バイト省略 …\n": "\n… {0:,} bytes left out …\n",
    "回答を1〜8000バイトで入力してください": "An answer must have 1 to 8000 bytes",
    "Space または番号で選択してください": "Choose with Space or a number",
    "表示されている選択肢の番号を入力してください": "Enter the number of one of the choices shown",
    "この質問は選択肢を1つだけ選べます": "This question takes only one choice",
    "{0} が計画 → {1}{2} が実装": "{0} plans → {1}{2} builds",
    "{0}分{1:02}秒": "{0}m{1:02}s",
    "{0}秒": "{0}s",
    "途中まで": "Incomplete",
    "{0} の{1}": "{0} · {1}",
    "既定に戻す": "Back to default",
    "決定": "Done",
    "同じ依頼に {0} が1人ずつ回答 · 比較向け。変更の依頼はチームか1人へ":
        "{0} each answer the same request · for comparing. Send changes to the team or to one AI",
    "{0}{1} · 共有 {2} · 思考 {3}{4}  {5}": "{0}{1} · sharing {2} · thoughts {3}{4}  {5}",
    "質問 #{0} · {1}（{2}/{3}）": "Question #{0} · {1} ({2}/{3})",
    "チーム作業 順番待ち @{0}": "Team work in queue @{0}",
    "会話を再開  {0}/{1}  ↑↓ 選択 · Enter · Esc": "Resume a conversation  {0}/{1}  ↑↓ choose · Enter · Esc",
    " · Ctrl+N 次の質問": " · Ctrl+N next question",
    "送信": "send",
    "次の項目": "next item",
    " · Space 選択": " · Space select",
    "↑↓ 移動{0} · Enter {1} · Esc 閉じる{2}": "↑↓ move{0} · Enter {1} · Esc close{2}",
    "Teamstream  作業先 {0}": "Teamstream  project {0}",
    "Enterで前回と同じ": "Enter for the same as last time",
    "Enterで一覧の全員": "Enter for everyone in the list",
    "{0} がレビュー → ": "{0} reviews → ",
    "作業開始": "Work started",
    "チームの結果 · {0}": "Team result · {0}",
    "{0} の回答": "Answer from {0}",
    "会話を圧縮しています": "Compacting the conversation",
    " 依頼保留 {0}件": " queued: {0}",
    "{0} 返信": "{0} reply",
    "{0} の作業を並行して始めます。同じファイルの同時編集に注意してください":
        "Starting {0} side by side with the others. Watch out for edits to the same file",
    "表示言語 {0}": "Display language: {0}",
    "AIの優先順 {0}": "Order of the AIs: {0}",
    "チームの担当": "Team roles",
    "レビューの担当（Enter で付け外し）": "Reviewers (Enter to add or remove)",
    "チームに追加": "Add to team",
    "入力はチーム作業への追加の指示になります · 締めるには「引き継ぎして」か /finish · Esc で中断":
        "Your input is added to the team work · /finish to wrap up · Esc to interrupt",
    "{0} が一人で始めます · ほかのAIにも頼むなら、誰が何をするかを書きます":
        "{0} starts alone · to bring in the others, say who does what",
    "依頼": "Request",
    "版数を表示して終了": "Show the version and exit",
    "最新版の版数を読めません: {0}": "Cannot read the latest version: {0}",
    "git clone した Teamstream ではないため、自動では更新できません。{0} から取得してください": "This Teamstream is not a git clone, so it cannot update itself. Get it from {0}",
    "（最新 {0}。/update で更新）": " (latest {0}; /update to update)",
    "/update は引数なしで使います": "Use /update without arguments",
    "新しい版 {0} があります（今は {1}）。/update で更新できます": "Version {0} is out (you have {1}). /update to update",
    "最新版を確認できませんでした: {0}": "Could not check the latest version: {0}",
    "最新版 {0} を使っています": "You have the latest version, {0}",
    "{0} に更新しています": "Updating to {0}",
    "更新できませんでした: {0}": "Could not update: {0}",
    "{0} に更新しました。/quit で閉じて起動し直すと新しい版になります": "Updated to {0}. /quit and start again to use it",
    "途中参加の接続を開始しました": "Connecting to join the team",
    "チームから除名しました": "Removed from the team",
    "共有 {0}": "Sharing {0}",
    "{0} の回答  {1}": "Answer from {0}  {1}",
    "履歴 会話 {0} 件・共有メモ {1} 件  /history  /help": "History  messages: {0} · shared notes: {1}  /history  /help",
    " ほか{0}件": " and {0} more",
    "承認待ち #{0} {1} {2}{3}": "Waiting for approval #{0} {1} {2}{3}",
    "y 許可 · {0}n 拒否 + Enter · 別の指示を送ると実行せずに優先  /approvals 全文":
        "y allow · {0}n refuse + Enter · another instruction takes priority and skips this  /approvals for all",
    "質問 #{0} を省略しました": "Question #{0} skipped",
    "固定表示の端末画面で /questions を開いて回答": "Open /questions on the full terminal screen to answer",
    "/answer {0} 回答": "/answer {0} <text>",
    "そのまま入力すると {0} に依頼": "typing sends a request to {0}",
    "{0} から質問があります。保留して作業を続けます": "{0} has a question. It is on hold and the work goes on",
    "保留中の質問 #{0} · {1}{2}": "Question on hold #{0} · {1}{2}",
    "← か Ctrl+N で回答 · 作業は続いています  /skip で閉じる": "← or Ctrl+N to answer · the work goes on  /skip to close",
    "回答待ち #{0} · {1}{2}": "Waiting for answer #{0} · {1}{2}",
    "← か Ctrl+N で回答 · {0}  /skip 省略": "← or Ctrl+N to answer · {0}  /skip to skip",
    " · 締め済み 「再開して」で再開": " · wrapped up. Send \"resume\" to go on",
    "今の作業の区切りで、{0} だけで締めます": "When the current work is done, only {0} wraps up",
    "止めた依頼{0}件は、「再開して」か /queue run で続きから再開できます": "{0} stopped requests go on where they left off when you send \"resume\" or /queue run",
    "締めた後は、再開を指示するまで自動では作業を続けません": "After the wrap-up, no work goes on by itself until you resume",
    "締めた状態を解除しました": "No longer wrapped up",
    "ほかの作業を止めて、{0} だけで締めます": "Stopping the other work. Only {0} wraps up",
    "指示は1〜{0:,} UTF-8バイトで入力してください": "An instruction must have 1 to {0:,} UTF-8 bytes",
    "依頼を保留 {0}（チームの順番待ち {1}件）": "Request queued: {0} (waiting for the team: {1})",
    "チーム作業 {0}{1} @{2}": "Team work {0}{1} @{2}",
    "切り替えると現在の作業を停止します": "Switching stops the current work",
    "（現在）": " (current)",
    "（非表示）": " (hidden)",
    "自由入力{0} · Enter {1} · Esc 閉じる{2}": "Your own answer{0} · Enter {1} · Esc close{2}",
    "自由入力": "Your own answer",
    "前回 {0}": "Last time: {0}",
    "  a  AIを追加": "  a  Add an AI",
    "種類は codex、claude、agy、acp から指定してください": "The type must be codex, claude, agy or acp",
    "参加名は英数字で始め、英数字・_・- を1〜24文字使ってください。番号のみ、a、l、q は選択用です":
        "A name has 1 to 24 letters, digits, _ or - and starts with a letter or digit. Plain numbers, a, l and q are used by the menu",
    "すでに一覧にある名前です: {0}": "This name is already in the list: {0}",
    "{0} は codex、claude、agy、または name=type で指定してください": "{0} must be codex, claude, agy or name=type",
    "ACP エージェントの起動コマンドを指定してください": "Give the command that starts the ACP agent",
    "名前は重複不可。英数字で始め、英数字、_、- の1〜24文字で指定してください":
        "Names must be unique and have 1 to 24 letters, digits, _ or -, starting with a letter or digit",
    "起動するAIにモデルを指定してください: {0}": "A model was given for an AI that is not being started: {0}",
    "複数のAIと作業中に使う共有メモ": "Work with several AIs on one screen, with shared notes",
    "AIが作業するディレクトリ": "directory in which the AIs work",
    "この起動で使う表示言語。次回も使うには起動後に /lang": "display language for this start. To keep it, use /lang after starting",
    "新規作成するメモの保存先": "where to create the new notes",
    "既存のメモとAIの会話を再開。省略時は作業先の直近のメモ":
        "resume existing notes and the conversations of the AIs. Without a path: the latest notes of this project",
    "AI間のメモ共有（既定はON）。OFFで始めるには --no-share":
        "share notes between the AIs (default: on). Use --no-share to start with it off",
    "画面下部の固定表示を使わず通常の端末出力": "plain terminal output without the fixed area at the bottom",
    "この起動では端末のベルと通知で知らせない。次回も止めるには起動後に /bell off":
        "no terminal bell or notifications for this start. To keep them off, use /bell off after starting",
    "Claude Code と agy を、それぞれの自動承認モードで起動する（既定はON）":
        "start Claude Code and agy in their automatic approval modes (default: on)",
    "起動する codex、claude、agy を指定。繰り返し指定可": "AI to start: codex, claude or agy. Can be repeated",
    "選択を省略して標準の3種類を起動": "start the three standard AIs without asking",
    "選んだAIのモデルを指定。繰り返し指定可": "model for a chosen AI. Can be repeated",
    "他の ACP v1 エージェントを追加": "add another ACP v1 agent",
    "作業終了": "Work finished",
    "実行 {0}": "Ran {0}",
    "失敗 {0}件": "Failed: {0}",
    "{0} の{1}{2}": "{0}: {1}{2}",
    "新しい会話を始めました。以前の会話の文脈は引き継ぎません": "Started a new conversation. The earlier context is not carried over",
    "会話を圧縮しました": "Conversation compacted",
    "実行中の作業はありません": "Nothing is running",
    "すでに中断を依頼しています": "The interruption has already been requested",
    "対象の作業はすでに終了しています": "That work has already ended",
    "接続は終了しました": "The connection has ended",
    "回答待ち #{0}": "waiting for answer #{0}",
    "承認待ち #{0}": "waiting for approval #{0}",
    "終了": "ended",
    "接続中": "connecting",
    "中断処理中": "interrupting",
    "保留 {0}件": "queued: {0}",
    "モデル未通知": "model not reported",
    "共通ルールを読み込めません {0}\n{1}": "Could not read the shared rules {0}\n{1}",
    "有効": "In use",
    "未作成または空  /rules init でひな形を作成": "Missing or empty  /rules init creates a template",
    "共通ルール": "Shared rules",
    "全員に同じ依頼（別々の回答）": "same request to everyone (separate answers)",
    "参加者が見つかりません: {0}": "No such participant: {0}",
    "{0} は{1}の一覧を公開していません": "{0} does not publish a list for: {1}",
    "（今の作業が終わってから適用）": " (applies after the current work)",
    "{0} の権限モード {1}{2}": "{0} permission mode: {1}{2}",
    "表示言語": "Display language",
    "/summary、/summary N（まとめの番号）、/summary last=N（さかのぼる回答の数）、/summary last=off のどれかを指定してください":
        "Use /summary, /summary N (a number from the summary), /summary last=N (how many replies to go back) or /summary last=off",
    "まだ回答はありません": "No answers yet",
    "参加中のAIがいません。/join で参加できます": "No AI is connected. Add one with /join",
    "チームの担当 {0}": "Team roles: {0}",
    "{0}の担当": "AI for: {0}",
    "!<command> の形で、作業先で実行するコマンドを入力してください": "Enter !<command> to run a command in the project",
    "[利用者] コマンド": "[You] command",
    "チームで協力": "Team together",
    "全員が別々に": "Everyone separately",
    "参加名は英数字で始まる英数字・_・- の1〜24文字で指定してください":
        "A name has 1 to 24 letters, digits, _ or - and starts with a letter or digit",
    "すでに参加しています: {0}": "Already taking part: {0}",
    "{0} は停止中です。停止完了後に参加できます": "{0} is still stopping. It can join again afterwards",
    "[{0}] {1}の宛先を確認してください @{2}": "[{0}] Check the recipient of the {1}: @{2}",
    "AI依頼を送信できません {0}（この作業で送信した依頼が4件）": "Could not hand over work {0} (this turn has already sent 4 requests)",
    "接続終了": "Connection ended",
    "保留枠が満杯": "the queue is full",
    "AI依頼を送信できません {0}（{1}）": "Could not hand over work {0} ({1})",
    "AI依頼を保留 {0}（順番待ち）": "AI request queued {0} (waiting for its turn)",
    "返信": "reply",
    "回答": "answer",
    "チーム依頼": "team request",
    "a 編集も自動で許可 · ": "a also allow edits · ",
    "a この会話の間は許可 · ": "a allow for this conversation · ",
    "質問 #{0} は回答せずに閉じました": "Question #{0} was closed without an answer",
    "回答待ちの質問が複数あります。/skip N で指定してください": "Several questions are waiting. Choose one with /skip N",
    "指定した質問はありません。/questions で確認してください": "No such question. See /questions",
    "そのまま入力で返信": "just type to reply",
    "そのまま入力すると答えずに次の指示": "typing sends a new instruction without answering",
    "非表示で入力する質問です。端末画面の質問欄で回答してください":
        "The answer to this question is hidden. Use the question panel on the terminal screen",
    "質問 #{0} の回答を受け付けました": "Received the answer to question #{0}",
    "承認待ちが複数あります。/approvals で確認し、番号を指定してください":
        "Several approvals are waiting. See /approvals and give a number",
    "指定した承認要求はありません": "No such approval request",
    "この操作は都度の確認が必要です。/allow {0} で今回だけ許可できます":
        "This operation needs approval each time. /allow {0} allows it once",
    "会話中の許可": "approval for the conversation",
    "#{0} の{1}を送信しました": "Sent for #{0}: {1}",
    "チーム作業中の {0} に伝えました": "Passed on to {0}, who is doing the team work",
    "チーム作業の次の段階に伝えます": "It will be passed on to the next step of the team work",
    "依頼先の AI に接続していません。/join で参加できます": "The AI is not connected. Add one with /join",
    "割り込み先を @name で指定してください": "Choose whom to interrupt with @name",
    "作業を中断し、割り込み依頼を優先します": "Interrupting the work for your priority request",
    "割り込み依頼を受け付けました": "Priority request received",
    "作業中の {0} に伝えました": "Passed on to the running work: {0}",
    "依頼を保留 {0}": "Request queued: {0}",
    "担当 @{0} の接続は終了しました": "The connection of @{0} has ended",
    "全体の中断を依頼しました{0} · 保留の取り消し {1}件": "Requested to interrupt everything{0} · queued requests cancelled: {1}",
    "チーム作業 {0} ": "Team work {0} ",
    "変更": "Changes",
    "/long <text>、/long @name <text>、/long unlimited <text>、/long max=100 <text> の形で指定してください":
        "Use /long <text>, /long @name <text>, /long unlimited <text> or /long max=100 <text>",
    "並行依頼 @{0} · 担当範囲が空き次第開始します": "Side-by-side request @{0} · starts as soon as its paths are free",
    "--model {0} は name=model の形で入力してください": "--model {0} must have the form name=model",
    "モデル指定が重複しています: {0}": "The model is given twice: {0}",
    "表示された番号か名前をスペースで区切って指定してください": "Enter the numbers or names shown, separated by spaces",
    "参加名（例 reviewer、Enterで戻る）> ": "Name (e.g. reviewer, Enter to go back)> ",
    "同じ名前で異なる種類の AI は再開できません: {0}": "The same name cannot be resumed with another type of AI: {0}",
    "ディレクトリが見つかりません: {0}": "Directory not found: {0}",
    "このメモは別の Teamstream で開かれています: {0}": "These notes are open in another Teamstream: {0}",
    "会話を再開しました": "Conversation resumed",
    "接続しました": "Connected",
    "接続を終了しました": "Connection closed",
    "接続できません": "Could not connect",
    "作業を中断しました": "Work interrupted",
    "作業を終了しました: {0}": "Work ended: {0}",
    "調査 {0}": "Looked up {0}",
    "新しい会話への切り替えを中断しました": "Switching to a new conversation was interrupted",
    "新しい会話を始められませんでした: {0}": "Could not start a new conversation: {0}",
    "会話の圧縮を中断しました": "Compacting was interrupted",
    "圧縮できませんでした: {0}": "Could not compact: {0}",
    "中断を依頼できませんでした: {0}": "Could not request the interruption: {0}",
    "割り込み依頼がすでに保留中です": "A priority request is already waiting",
    "指示が{0}件保留中です": "Too many instructions are waiting ({0})",
    "順番待ち": "in queue",
    "会話情報を保存できません: {0}": "Could not save the session: {0}",
    "依頼先が「{0}」のときは、@name を付けて対象のAIを指定してください": "While the target is \"{0}\", choose the AI with @name",
    "{0} はまだ接続していません": "{0} is not connected yet",
    "ほかのAIの作業を待っている依頼はありません": "No request is waiting for another AI to finish",
    "権限モードは {0} から指定してください": "Choose the permission mode from {0}",
    "{0} のモデル {1}": "{0} model: {1}",
    "/lang [ja | en | zh] の形で指定してください": "Use the form /lang [ja | en | zh]",
    "まだやり取りはありません": "Nothing has been said yet",
    "最後の回答": "Last answers",
    "{0} の最後の回答": "Last answer from {0}",
    "・": ", ",
    "先頭のAIが計画と実装、残りがレビュー": "the first AI plans and builds, the others review",
    "レビューする": "reviews",
    "外れている": "does not review",
    "チーム作業が終わってから新しい会話を始められます": "A new conversation can start once the team work has ended",
    "{0} の作業が終わったら新しい会話を始めます": "A new conversation starts when {0} has finished its work",
    "（出力なし）": "(no output)",
    "接続を閉じる際にエラーが発生しました: {0}": "Error while closing the connection: {0}",
    "{0} の会話は別の種類の AI に紐づいています。別名を指定してください":
        "The conversation of {0} belongs to another type of AI. Choose a different name",
    "AI依頼を送信できません @{0} → @{1}（共有 OFF）": "Could not hand over work @{0} → @{1} (sharing is OFF)",
    "AI依頼を送信できません @{0} → @{1}（本文は1〜600 UTF-8バイト）":
        "Could not hand over work @{0} → @{1} (the text must have 1 to 600 UTF-8 bytes)",
    "一度に頼めるのは{0}件まで": "at most {0} requests at a time",
    "協力を頼めません {0}（{1}）": "Could not ask for help {0} ({1})",
    "割り込み依頼": "priority request",
    "履歴を表示できません: {0}": "Could not show the history: {0}",
    "承認待ち #{0} {1}\n{2}\n/allow {0}  ": "Waiting for approval #{0} {1}\n{2}\n/allow {0}  ",
    "この質問は省略できません。回答するか /stop で中断してください": "This question cannot be skipped. Answer it or interrupt with /stop",
    "許可": "approval",
    "拒否": "refusal",
    "{0}（接続待ち）": "{0} (connecting)",
    "担当の計画を受け取れなかったため、チーム作業を終了しました": "Team work ended because no plan arrived",
    "計画とレビューを省いて進めます": "Going ahead without a plan and review",
    "レビューを受け取れなかったため、実装に進まずチーム作業を終了しました": "Team work ended before building because no review arrived",
    "チーム作業を完了しました": "Team work finished",
    "担当の完了報告を受け取れなかったため、チーム作業を終了しました": "Team work ended because no final report arrived from the AI in charge",
    "現在の作業ディレクトリの Git 未コミット変更をレビューしてください。対象範囲は作業ディレクトリ以下です。ステージ済みと未ステージの差分を読み、未追跡ファイルのうち変更に関係するものも確認してください。ファイルには変更を加えず、重要な問題からファイル名・行番号、影響、根拠を示してください。":
        "Review the uncommitted Git changes in the current working directory. Only look at this directory and below. Read the staged and unstaged diffs, and also check the untracked files that belong to the change. Do not modify any files. Report the most important problems first, with file name and line number, impact and evidence.",
    "差分を表示できませんでした: {0}": "Could not show the diff: {0}",
    "参加中のAIと担当パス（または --read-only）、指示を指定してください":
        "Give a connected AI, its paths (or --read-only) and an instruction",
    "使い方": "Help",
    "ショートカット": "Shortcuts",
    "共有メモ {0}": "Shared notes {0}",
    "状態": "Status",
    "会話一覧は端末画面で開けます。起動時の --resume でも再開できます":
        "The list of conversations opens on the terminal screen. You can also start with --resume",
    "/view chat、/view all、/view notes、または /view name": "Use /view chat, /view all, /view notes or /view name",
    "/share on、/share off、または /share toggle": "Use /share on, /share off or /share toggle",
    "不明なコマンドです。/help で確認できます": "Unknown command. See /help",
    "Esc 依頼欄へ戻る": "Esc back to the request",
    "もう一度 Ctrl+C で終了": "Press Ctrl+C again to quit",
    "入力は{0:,}文字までです。長い内容はファイルに保存してパスを伝えてください":
        "Input is limited to {0:,} characters. Save longer text to a file and give its path",
    "起動するAI（例 1 3、{0}、qで終了）> ": "AIs to start (e.g. 1 3, {0}, q to quit)> ",
    "/bell on、または /bell off": "/bell on or /bell off",
    "/short on、/short off、/short toggle、または /short max=N": "/short on, /short off, /short toggle or /short max=N",
    "依頼の続け方を保存できません: {0}": "Could not save how long requests go on: {0}",
    "依頼は返信{0}回で止めます": "Requests stop after {0} replies",
    "続きを進めます · {0}回目": "Going on · turn {0}",
    "依頼は終わるまで続けます": "Requests go on until the work is done",
    " · 続ける {0}回まで": " · go on up to {0}",
    " · 続ける ∞": " · go on ∞",
    "返信{0}回で止めました。続けるには「続けて」と送ります。F6 で終わるまで続けるように切り替えられます":
        "Stopped after {0} replies. To go on, send \"continue\". F6 switches to going on until the work is done",
    "ベルと通知 {0}": "Bell and notifications {0}",
    "ベルと通知の設定を保存できません: {0}": "Could not save the setting for the bell and notifications: {0}",
    "権限モード {0} を引き継げませんでした: {1}": "Could not restore the permission mode {0}: {1}",
    "思考量 {0} を引き継げませんでした: {1}": "Could not restore the effort {0}: {1}",
    "表示言語を保存できません: {0}": "Could not save the display language: {0}",
    "ACP v1 の起動コマンド（例 opencode acp、Enterで戻る）> ":
        "Command that starts the ACP v1 agent (e.g. opencode acp, Enter to go back)> ",
    "この端末に ACP 起動コマンドの記録がありません。元の --acp を指定してください: {0}":
        "This device has no record of the ACP start command. Give the original --acp: {0}",
    "{0}件": "{0} commands",
    "中断を依頼しました": "Interruption requested",
    "メモの途中配信: {0}": "Delivering notes during the work: {0}",
    "実行できませんでした: {0}": "Could not run it: {0}",
    "{0} の思考量 {1}": "{0} effort: {1}",
    "計画した本人だけではレビューになりません。別のAIを指定するか、review=none にしてください":
        "A plan cannot be reviewed by its own author alone. Choose another AI or use review=none",
    "担当を保存できません: {0}": "Could not save the roles: {0}",
    "（次のチーム作業から）": " (from the next team work)",
    "今の担当": "current",
    "コマンドを中断しました: {0}": "Command interrupted: {0}",
    "接続を停止しました": "Connection stopped",
    "メモは空白を除いて1〜600 UTF-8バイトで入力してください": "A note must have 1 to 600 UTF-8 bytes, not counting spaces around it",
    "AI依頼": "AI request",
    "メモ": "note",
    "会話履歴を保存できません: {0}": "Could not save the conversation history: {0}",
    "会話履歴を復元できません: {0}": "Could not restore the conversation history: {0}",
    "計画 #{0} の修正を依頼します": "Asking for changes to plan #{0}",
    "承認待ち #{0} は実行せずに、新しい指示を優先します": "Approval #{0} is not carried out. Your new instruction takes priority",
    "実行中の作業はありません。アプリを閉じるには /quit": "Nothing is running. Use /quit to close the app",
    "先の依頼が終了するまで": "until the earlier request has ended",
    "{0}（{1}）": "{0} ({1})",
    "保留していた依頼は宛先の接続が終了しました": "A queued request was dropped because the connection of its AI has ended",
    "完了報告を受け取れなかったため、チーム作業を終了しました": "Team work ended because no final report arrived",
    "{0}回続けたので、ここで一度止めました。続けるには /long 続きをお願いします":
        "Paused here after {0} turns. To go on: /long please continue",
    "@{0} のレビューを受け取れませんでした": "No review arrived from @{0}",
    "入力履歴を保存できません: {0}": "Could not save the input history: {0}",
    "そのまま入力した依頼を全員に送り、別々の回答をもらいます": "Plain input now goes to everyone, and each answers separately",
    "圧縮を予約しました": "Compacting is queued",
    "\n\n追加の観点 {0}": "\n\nAlso look at: {0}",
    "/parallel @name --read-only <text> または /parallel @name path -- <text>":
        "Use /parallel @name --read-only <text> or /parallel @name path -- <text>",
    "公開思考の表示は端末の会話画面で切り替えられます": "Thoughts can be shown or hidden on the conversation screen of a terminal",
    "共通ルールのひな形を作成しました {0}": "Created a template for the shared rules {0}",
    "会話履歴 {0}": "Conversation history {0}",
    "チームの順番待ち {0}件": "Waiting for the team: {0}",
    "{0} / メモ保留 {1} 件 / 受信枠超過 {2} 件 / 指示保留 {3} 件":
        "{0} / notes waiting: {1} / notes dropped: {2} / instructions waiting: {3}",
    "承認待ち": "Waiting for approval",
    "回答待ちの質問はありません": "No question is waiting for an answer",
    "会話名を変更しました   {0}": "Conversation renamed   {0}",
    "引き継ぎをお願いします": "Please prepare a handoff",
    "端末画面を開くと表示を切り替えられます": "Views can be changed on the terminal screen",
    "そのまま入力した依頼を、役割を決めずにチームで協力して進めます":
        "Plain input now goes to the team, which works together without fixed roles",
    "依頼先が「{0}」のときは @name {1} の形で送ってください": "While the target is \"{0}\", send it as @name {1}",
    "質問 #{0} の受付は終了しました": "Question #{0} no longer takes answers",
    " · Ctrl+N 質問を開く": " · Ctrl+N open questions",
    "再開": "Resume",
    "以前の入力": "Earlier input",
    "{0} のモデルID（EnterでCLIの既定モデル）> ": "Model ID for {0} (Enter for the CLI default)> ",
    "種類（codex / claude / agy / acp、Enterで戻る）> ": "Type (codex / claude / agy / acp, Enter to go back)> ",
    "待機": "idle",
    "追加の報告": "Further report",
    "#{0} の全文": "#{0} in full",
    "まとめ  t で時系列 · /summary N で全文": "Summary  t for the timeline · /summary N for the full text",
    "時系列 直近{0}件  t でまとめ": "Timeline, last {0} replies  t for the summary",
    "優先順を保存できません: {0}": "Could not save the order: {0}",
    "/roles plan=claude review=agy,codex build=codex の形で指定してください":
        "Use the form /roles plan=claude review=agy,codex build=codex",
    "{0}は1人を指定してください": "{0} takes exactly one AI",
    "終了コード {0}": "Exit code {0}",
    "共有設定を保存できません: {0}": "Could not save the sharing setting: {0}",
    "{0}（{1} の作業が終わるまで。すぐ始めるには /now）": "{0} (until {1} has finished. /now starts right away)",
    "保留していたチーム依頼は担当者またはレビュー役の接続が終了しました":
        "A queued team request was dropped because the AI in charge or the reviewers are no longer connected",
    "依頼先は1人か @all を指定してください": "Choose one AI or @all as the target",
    "そのまま入力した依頼は {0} に送ります": "Plain input now goes to {0}",
    "本文の質問を取り消しました": "Dropped the question in the text",
    "チーム作業が終わってから圧縮できます": "Compacting is possible once the team work has ended",
    "すでに会話を圧縮しています": "The conversation is already being compacted",
    "Git から応答がありません": "no response from Git",
    "共通ルールは作成済みです {0}": "The shared rules already exist {0}",
    "共通ルールを作成できません {0}\n{1}": "Could not create the shared rules {0}\n{1}",
    "承認待ちの操作はありません": "No operation is waiting for approval",
    "保存先のある会話で名前を設定できます": "Only a conversation that is saved can have a name",
    "/diff [path] の形で指定してください": "Use the form /diff [path]",
    "/team <text>、または /team @name <text> で参加中の実装担当を指定してください":
        "Use /team <text>, or /team @name <text> with a connected AI to build it",
    "入力中の回答があります。Enter で確定、Esc で依頼欄へ":
        "You have started an answer. Enter confirms it, Esc returns to the request",
    "チーム作業が終わった後の依頼先 {0}": "Target after the team work: {0}",
    "入力して依頼  Tab 依頼先  / コマンド  @ 相手・ファイル  ! シェル  Shift+Tab 権限モード  Esc 中断  /help 使い方":
        "Type a request  Tab target  / commands  @ AI or file  ! shell  Shift+Tab permission mode  Esc interrupt  /help",
    "AI依頼を開始 · @{0} から": "Started work handed over by @{0}",
    "到達確認がタイムアウト": "no confirmation of delivery in time",
    "応答がありません": "no response",
    "{0}回目": " (turn {0})",
    "追加の指示を渡せませんでした: {0}": "Could not pass on the added instruction: {0}",
    "ほかのAI": "another AI",
    "会話を再開できません {0}": "Could not resume the conversation {0}",
    "利用者の割り込み依頼を開始": "Started your priority request",
    "圧縮中": "compacting",
    "作業中": "working",
    "{0}  {1}-{2} / {3}行": "{0}  {1}-{2} / {3} lines",
    "公開思考・進捗 {0}": "Thoughts and progress {0}",
    "Esc で閉じる": "Esc to close",
    "項目": "Item",
    "▸ {0} の続き": "▸ {0} continued",
    "  ↑↓ PgUp PgDn で移動": "  ↑↓ PgUp PgDn to move",
    "回答> ": "Answer> ",
    "（まだ何もありません）": "(nothing here yet)",
    "Write {0}（{1}行）": "Write {0} ({1} lines)",
    "直前に表示した変更を適用します": "Applies the change shown just before",
    "… ほか{0}行": "… {0} more lines",
    "実行場所 {0}": "In {0}",
    "書き込み先 {0}": "Writes to {0}",
    "担当パスは作業先の中から指定してください": "The paths must be inside the project",
    "作業先のフォルダ内にある通常のファイルを使ってください": "Use a regular file inside the project folder",
    "UTF-8 で {0:,} バイト以内にまとめてください": "Keep it within {0:,} bytes of UTF-8",
    "この作業先に再開できるメモがありません: {0}\n保存場所が分かっている場合は --resume にメモのフルパスを指定してください。":
        "This project has no notes to resume: {0}\nIf you know where they are, give their full path to --resume.",
    "会話名は1〜80文字の1行で指定してください": "The name must be a single line of 1 to 80 characters",
    "このメモの作業先は {0} です": "These notes belong to the project {0}",
    "Teamstream の共有メモを指定してください: {0}": "Choose a file with Teamstream notes: {0}",
    "利用者": "You",
    "判断": "decision",
    "AIメモ": "AI note",
    "応答抜粋": "excerpt",
    "参加者更新": "participants",
    "計画不要": "No plan needed",
    "確認あり": "ask first",
    "編集を自動許可": "auto-accept edits",
    "計画のみ": "plan only",
    "自動": "auto",
    "モデル": "model",
    "思考量": "effort",
    "権限モード": "permission mode",
    "計画": "Plan",
    "レビュー": "Review",
    "実装": "Build",
    "実装・取りまとめ": "build and wrap-up",
    "計画レビュー": "plan review",
    "作業": "work",
    "協力": "help",
    "作業順待ち": "waiting for its turn",
    "5h枠": "5h",
    "週枠": "week",
    "調査": "Looking up",
    "作業一覧": "Tasks",
    "コマンド": "Command",
    "ツール": "Tool",
    "検索": "Search",
    "操作": "operation",
    "計画の実行": "carry out the plan",
    "ファイル変更": "file change",
    "ツール操作": "tool use",
    "ツール結果": "Tool result",
    "要約": "summary",
    "出力": "output",
    "進捗": "progress",
    "会話": "Conversation",
    "全体": "Everything",
    "共有メモ": "Shared notes",
    "履歴": "History",
    "選択": "Choose",
    "順番待ちを保存できません: {0}": "Could not save the queue: {0}",
    "前回の依頼が{0}件止まっています。/queue で確認、/queue run で再開、/queue clear で取り消せます":
        "Requests left from last time: {0}. /queue shows them, /queue run resumes them, /queue clear drops them",
    "{0} は利用枠の上限に達しました。依頼を{1}件残しています。{2}枠が戻ってから続けるには /queue run":
        "{0} has reached its usage limit. Requests kept: {1}. {2}/queue run continues once the limit has reset",
    "{0} に続きを頼むには /queue run @{0}、": "/queue run @{0} lets {0} go on. ",
    "{0} は{1}を {2:.0f}% 使いました": "{0} has used {2:.0f}% of its {1} limit",
    "。チームの作業は区切りで {0} が引き継ぎます": ". {0} takes over team work at the next break",
    "{0} の利用枠が足りないため、{1} が引き継ぎます": "{0} is short of its usage limit, so {1} takes over",
    "利用枠が戻ったら /queue run で続けられます": "Once the limit has reset, /queue run continues",
    "止まった依頼を{0}件再開します": "Resuming requests: {0}",
    "{0}件は再開できません。宛先のAIが参加していないか、共有が OFF です。/queue run @name で別のAIに頼めます":
        "Could not resume: {0}. Their AI is not connected, or sharing is OFF. /queue run @name gives them to another AI",
    "（途中）": " (unfinished)",
    "/queue、/queue run [@name]、/queue clear の形で指定してください": "Use /queue, /queue run [@name] or /queue clear",
    "止まった依頼はありません": "No request was cut off",
    "止まった依頼を{0}件取り消しました": "Dropped requests: {0}",
    "止まった依頼  /queue run [@name] で再開、/queue clear で取り消し":
        "Cut off  /queue run [@name] to resume, /queue clear to drop",
    "作業中と順番待ち  Esc で取り消し": "Running and waiting  Esc to cancel",
    "順番待ちの依頼はありません": "No request is waiting",
    "前回の会話に止まった依頼が残っています。/resume で会話を開くと再開できます":
        "The previous conversation still has requests that were cut off. Open it with /resume to go on",
    " · 止まった依頼 {0}件 /queue": " · cut off: {0} /queue",
    "依頼の一覧": "Requests",
}

PAGES = {
    "startup": """Examples
  python3 teamstream.py --cwd /path/to/project
  python3 teamstream.py --agent claude --agent reviewer=codex --model claude=sonnet
  python3 teamstream.py --agent codex --acp extra "opencode acp"
  python3 teamstream.py --cwd /path/to/project --resume

Choosing the AIs
  Start from a terminal and choose the AIs by number or name (e.g. 2 or 1 3).
  a adds a standard AI under another name or an ACP v1 agent, l changes the display language. Enter starts the same AIs as last time (everyone at first), q quits.
  Press Enter at the model prompts to use the default model of each CLI.
  With --agent, --all or --acp, nothing is asked at the start.

After starting, /help shows the following.
""",
    "commands": """Teamstream commands
  <text>                           ask the AI shown left of the input. While it works, the text is added to that work
  @name <text>                     ask the named AI
  @all <text>                      send the same request to everyone and get separate answers (for comparing views)
  /roles                           choose who plans, reviews and builds in /team
  /roles plan=name review=name,name build=name  set the roles at once. /roles reset restores the default
  /short on | off | toggle         stop requests after a number of replies (on), or go on until done (off, default). Kept for the next start
  /short max=N                     stop after N replies, and turn the limit on
  /team [@name] <text>             work carefully in fixed steps (plan → review by the others → build)
  @name | @all | /team             without an instruction: change the target of plain input
  /summary                         list the gist of each AI's last reply, request by request
  /summary N                       show request N of the summary with the last replies in full
  /summary last=N                  go back N replies of all AIs, in the order of time. /summary last=off turns it off
  /last                            show the last answer of each AI again
  !<command>                       run a command in the project and attach the result to the next request
  /model [@name] [model]           change the model. Without one, choose from a list
  /effort [@name] [level]          change the effort. Without one, choose from a list
  /mode [@name] [plan | default | acceptEdits | auto]  change the permission mode
  /queue                           show waiting requests, and those cut off by a restart or a usage limit
  /queue run [@name]               resume the requests that were cut off. With @name, that AI goes on with them
  /queue clear                     drop the requests that were cut off
  /now [@name]                     start a request now instead of waiting for another AI to finish
  /clear [@name]                   empty the context and start a new conversation
  /order [@name ...]               change the order of the AIs. Roles not set with /roles go to the first one. Without names, show the order
  /long [@name] [unlimited | max=N] <text>  go on until the work is done. Continues by itself after each stage, side by side with other AIs if useful (Esc interrupts)
                                   without a number it goes on until done, like any request. E.g. /long @claude <text>, /long max=100 <text>
  /parallel @name --read-only <text>  ask for a read-only investigation alongside other work
  /parallel @name path -- <text>   give an AI its own paths, so that separate parts run side by side
  /worktree [@name] <text>         work side by side in a copy of the project and merge the changes at the end, even in the same files
  /worktree | /worktree merge N | /worktree drop N  show the copies that are left, merge one or discard it
  /note <text>                     write to the shared notes
  /decide <text>                   record a decision of yours
  /interrupt [@name] <text>        interrupt the AI and put this request first
  /join name[=type] [model]        let another AI join
  /join-acp name "<command>" [model]  let an ACP agent join
  /kick name                       remove an AI
  /share on | off | toggle         turn sharing of notes between the AIs on or off
  /rules | /rules init             show where the shared rules are, or create a template
  /lang [ja | en | zh]             change the display language and keep it for later starts. Without one, choose from a list
  /bell on | off                   turn the terminal bell and notifications on or off and keep it for later starts
  /keys                            show the list of shortcuts
  /thoughts                        show or hide thoughts and progress
  /view all | notes | name         open the work log of everything, the notes or one AI (Esc closes)
  /history                         show the saved instructions, replies and shared notes
  /resume                          choose a conversation to resume
  /rename <title>                  name the conversation for the list in /resume
  /finish [text]                   stop all AIs and let one of them wrap up, e.g. with a handoff (typing "hand off and push" does the same)
  /stop all                        interrupt all AIs and cancel the queued requests (typing "stop everything" does the same)
  /stop [@name]                    interrupt the running work of one AI
  /compact [@name]                 compact the conversation
  /diff [path]                     show the Git diff and the untracked files of the project
  /undo                            show the files that the AIs changed in the last request
  /undo run | /undo redo           take those changes back, or bring them back again. Files changed later are left alone
  /review [@name] [text]           ask for a review of the changes
  /status                          show running and waiting work
  /update                          update this Teamstream when a newer version is out
  /approvals                       show the operations waiting for approval
  /questions                       open the panel for answering questions
  /answer N <text>                 answer a question directly
  /skip [N]                        leave a question to the AI's own judgement
  y | a | n                        allow the waiting operation, allow it for this conversation, or refuse it
  /allow [N] | /always [N] | /deny [N]  approve or refuse by number
  /quit                            quit""",
    "shortcuts": """Shortcuts
  F1 / Ctrl+K    show this list (/keys)
  F2             open the full work log (Esc closes)
  F5 / Ctrl+L    open the summary: the gist of each AI's last reply, request by request (/summary)
                 press t there to switch to the timeline, which includes the replies in between
  Ctrl+O         turn the shared notes on or off
  F6 / Ctrl+P    let requests go on until done, or stop after a number of replies (/short toggle)
  Ctrl+Y / F3    show or hide thoughts and progress (/thoughts)
  Shift+Tab      change the permission mode of the target AI (/mode)
  Ctrl+R         search earlier input
  Ctrl+N         open a question, or go to the next one (Shift+← also works)
  Esc            close the answer panel or the resume list. In the request line, interrupt all AIs and cancel queued requests
  Ctrl+G         close the answer panel or the resume list
  Ctrl+C         clear the input. When it is empty, interrupt all AIs; press again to quit
  ← (empty)      open the answer panel if there is a question, otherwise the resume list
  ← / →          move the cursor
  ↑ / ↓          history, choices and conversations. Moves by line in input of several lines
  Tab            complete /command, @name or @file. Press again for the next candidate
                 Without candidates, change the target (team → each AI → everyone separately). In the answer panel, move between choices
  F4             rotate the order of the AIs (on screen and for the roles in team work) (/order)
  Space / number in the answer panel, toggle a check or choose
  Enter          send the input or confirm the choice
  Ctrl+Enter     same as Enter, on terminals that support it
  Ctrl+T         send the input as a priority request that interrupts the target
  Ctrl+J / Alt+Enter / \\ at the end of a line + Enter  new line
  Ctrl+← / Ctrl+→  move by word
  Ctrl+W         delete the word before the cursor
  Home / End     start or end of the line (Ctrl+A / Ctrl+E also work)
  Backspace / Delete  delete the character before or after the cursor
  Ctrl+U         delete everything before the cursor
  Ctrl+D (empty) quit Teamstream""",
}
