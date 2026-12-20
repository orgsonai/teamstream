# Teamstream

English · [日本語](README.ja.md) · [简体中文](README.zh.md)

Teamstream is a terminal app that connects Claude Code, Codex and the Google Antigravity CLI (agy) to the same working directory and lets you use them from one screen. The AI you choose carries out your request directly, and several AIs can hand over planning, review and building only when that is needed. The public replies of the AIs and the additions and decisions you type appear in one timeline. Other ACP agents, such as OpenCode, can join too.

This app was put together roughly with AI. Expect some rough edges.

![Claude Code, Codex and agy answering the same question in turn](docs/demo.gif)

## Start

You need Python 3.10 or later and the CLIs of the AIs you use, already logged in. It runs in Linux and other terminals. No extra Python packages are needed.

`-h` or `--help` shows examples, how to choose the AIs, and the commands and keys. After starting, `/help` shows how to use the app, and `F1`, `Ctrl+K` or `/keys` shows the list of shortcuts.

Start it from the root of the repository. You can name the project to work on and where to save the notes.

~~~sh
python3 teamstream.py --cwd /path/to/project --lang en
~~~

On a new start in a terminal you first choose the AIs. `2` is Claude Code alone, `1 3` is Codex and agy. Then enter a model ID for each AI, or press Enter for the default model of its CLI. Claude Code also accepts aliases such as `sonnet` and `opus`.

Type `a` in that list to add a participant. To start the same kind of AI under another name, give the type and a name. For any other ACP v1 agent, choose the type `acp` and a name, and enter a start command such as `opencode acp`. It then appears in the list with a number. Choose by number or name, or press Enter for everyone in the list. If you used the same project before, Enter starts the same participants and models as last time (unless an ACP participant was among them).

To name them on the command line, pass the type of AI to `--agent`, and a participant name with a model ID to `--model`. `--all` starts the three standard AIs.

~~~sh
python3 teamstream.py --cwd /path/to/project \
  --agent claude --agent codex --model claude=sonnet --model codex=gpt-6.2-sol
~~~

Repeat `--agent name=type` to start the same kind of AI under different names, and use those names in `--model`. `--acp name '<command>'` adds another ACP v1 agent. A model can be set for an ACP agent only if it offers a choice of models.

~~~sh
python3 teamstream.py --cwd /path/to/project \
  --agent design=claude --agent editor=codex --agent review=agy \
  --acp extra 'opencode acp' --notebook /path/to/new-team-notes.md
~~~

Without `--notebook`, the notes are saved as Markdown in a folder for each project under `$XDG_STATE_HOME/teamstream/` (`~/.local/state/teamstream/` if unset). The full path is shown at the start and in `/status`. If you name a file, it must be a new one.

Claude Code and agy start in their own automatic approval modes by default. This applies to a normal start, `--resume` and `/join`. Operations judged safe go ahead, and those that need your approval appear above the input. If another mode is set in agy itself, that one is used. Codex follows its own settings. The current permission mode is shown in the line of each AI at the bottom. If you chose a permission mode with `/mode` or `Shift+Tab`, later starts use that one. With `--no-auto`, this start uses the permission settings of each CLI. With `--auto`, this start uses the automatic approval modes.

## Update

Check your version with `python3 teamstream.py --version`. It also appears on the first line at startup and in `/status`. The latest version and its changes are on [Releases](https://github.com/orgsonai/teamstream/releases).

At startup, Teamstream checks GitHub once for the latest version. If there is a newer one, it says `Version 1.0.1 is out (you have 1.0.0). /update to update`. `/status` shows it too. Without a connection, it says nothing.

Type `/update` to update to the latest version, then `/quit` and start again. Files you changed are kept; if they get in the way, the update stops and says why.

If you did not `git clone` Teamstream, download it again from Releases.

## Change the display language

The screen is available in Japanese, English and Simplified Chinese. Until you choose one, it is English.

| Input | What it does |
| --- | --- |
| `/lang` | Choose the language from a list. |
| `/lang en`, `/lang zh`, `/lang ja` | Change it now, and keep it for later starts. |
| `l` in the list at the start | Change it before starting, and keep it for later starts. |
| `--lang en` | Change it for this start only. |

From the next request on, the AIs are also told to reply in that language. Text already in the conversation stays as it is. The headings and categories in the file of the shared notes, and the instructions that Teamstream gives to the AIs, are in Japanese in every language. The names and the form of the commands are the same in all languages. The setting is saved in `$XDG_STATE_HOME/teamstream/settings.json`.

## Make a request

The name to the left of the input (such as `Team together>` or `claude>`) is who receives what you type. At the start it is `Team together`, or the AI itself when only one takes part.

| Input | What it does |
| --- | --- |
| `Fix the tests` | The AI shown starts working. |
| `@codex Find out what this affects` | Asks the named AI. `@claude @codex <text>` sends it to each of them. |
| `Tab` | Changes the target: Team together → each AI → Everyone separately. What you have typed stays. While candidates for `/` or `@` are shown, it completes them instead. |
| `@codex`, `@all`, `/team` | From now on, plain input goes to Codex, to everyone separately, or to the team. |
| `/context`, `@claude /context` | Sends a command or skill of a CLI such as Claude Code. If Teamstream has a command of the same name, that one wins; with `@name` it goes to the CLI. |
| `Fix the error handling in @src/app.py` | Points at a file. Type after `@` to get the file names of the project as candidates. |
| `!npm test` | Runs a command in the project directly and attaches the output to the next request to the current target. `Esc` stops it. |

There are two ways to ask several AIs. While one of them is chosen, a line above the input says what will happen.

| Shown at the input | What happens | Good for | To use it once |
| --- | --- | --- | --- |
| `Everyone separately>` | Every AI answers the same request on its own. You get one answer per AI. | Comparing views or research | `@all <text>` |
| `Team together>` | One AI starts. To bring in the others, write in the request who does what. There is one result. | Everyday work | — |

While one of these two is chosen, commands such as `/model` and `/clear` need an `@name`.

## Read the screen

What an AI writes starts with `▸ claude` and stays in the conversation line by line as it is written. Only the paragraph being written moves at the bottom. Explanations, plans and reviews are not shortened.

When the work ends, a thick colored line `━━ ↑ Answer from claude ━━` is drawn right below the last reply. What you want to read is the reply above that line. In team work, `━━ ↑ Team result ━━` marks the final result. For earlier answers loaded on resuming and for `/last`, the heading stands above the text.

`●` marks operations. Changes to files keep the beginning of the diff; commands and lookups are gathered into one line between two pieces of text. Read gathered operations in full with `F2` or `/view name`. Notes between the AIs take one line.

What is meant for you to read has the normal color: text by the AIs, your requests, questions and approvals. Operations, diffs, notes between the AIs, thoughts and the lines of idle AIs are gray. `/diff` shows diffs in color.

If a request or an operation of another AI comes in while an AI writes, its text goes on below `▸ claude continued`. When several AIs write at the same time, they are shown one at a time; text that had to wait follows after the reply before it.

`/last` shows the last answer of each AI again.

### See only the summary

`F5`, `Ctrl+L` or `/summary` opens a page with the gist of each AI's last reply, request by request. Steps on the way, operations and notes are left out. The newest request is at the bottom; go back with `↑` and `↓`. New replies are added while the page is open. The same key or `Esc` closes it.

The gist is the first paragraph of the reply, items that start in bold, and questions to you. It is taken from the text of the reply, so it uses none of your AI allowance. `/summary N` shows the full text of the request with that number in the summary. The latest 300 messages count, including those of a resumed conversation.

To follow what happened in between, press `t` on that page to switch to the timeline. It lists the replies of all AIs from old to new, with the time, starting with the latest 20. Choose how far to go back with `/summary last=50`, from 1 to 300. Short steps on the way take one gray line and are not counted. The choice lasts until you quit, also for the next `Ctrl+L`. `t` or `/summary last=off` returns to the summary.

The list of keys, the help, `/status`, `/diff`, `/last`, `/history`, the work log, the choice of models and the like open on a page of their own. `Esc` or `q` closes it and returns to the conversation, where nothing of it remains. The AIs go on working meanwhile, and approvals and questions appear in the bottom line. Move through long pages with `↑`, `↓`, `PgUp` and `PgDn`.

Messages about changed settings and received requests appear above the input for a few seconds.

What you type while Claude Code, Codex or agy works is passed into the running work without waiting for its end. If the work ends before that, it is carried out as the next request. For other ACP agents it waits as the next request.

The conversation keeps the text of the AIs and the changes to files. Commands and lookups are gathered into one `●` line. `F2` shows their input and output in full.

You can paste text of several lines as it is. `Ctrl+J`, `Alt+Enter`, or `\` at the end of a line followed by Enter starts a new line. `Esc` interrupts the work, `Ctrl+C` clears the input. With an empty input `Ctrl+C` interrupts the work, and pressing it again within 2 seconds quits.

Typing `/` or `@` shows candidates above the input. `Tab` completes; you can also choose with `↑` and `↓` and press Enter. `Ctrl+R` searches what you sent in this project before. Your input is kept after quitting.

The terminal bell and a notification tell you when work of more than 10 seconds ends and when a question or an approval arrives. The notification uses the notification sequence of terminals (OSC 777), so it only appears where that is supported. This also works over ssh. With tmux or the like in between, only the bell may arrive. `/bell off` turns off both and keeps them off for later starts, and `/bell on` brings them back. `--no-bell` turns them off for one start only.

## Change the model, effort, permissions and conversation

Without `@name`, these apply to the current target.

| Input | What it does |
| --- | --- |
| `/model`, `/model opus`, `/model @codex model` | Changes the model. Without a value, choose from a list; type to narrow it down. |
| `/effort`, `/effort high` | Changes the effort. |
| `Shift+Tab`, `/mode plan` | Changes the permission mode. |
| `/clear` | Empties the context and starts a new conversation. The screen and the shared notes stay. |
| `F4`, `/order @codex @claude` | Changes the order of the AIs, which is used on screen, by `Tab` and for the roles in a team. |

| Permission mode | Meaning |
| --- | --- |
| `default`, ask first | Claude Code and agy ask in their standard way. Codex returns to the settings it started with. |
| `acceptEdits`, auto-accept edits | Files in the project are edited without asking. |
| `plan`, plan only | Looks into it and returns a plan without changing anything. Claude Code asks you to approve the plan: `y` carries it out, `a` carries it out and also accepts edits, and any text asks for changes to the plan. |
| `auto`, auto | Goes ahead with operations judged safe and asks only when needed. |

For Codex, the permission mode, model and effort change with the next request. If you change them while it works, later instructions are not mixed into the running work but carried out after it with the new settings.

The permission mode and effort you choose are saved with each conversation and restored by `--resume` and `/resume`. A new conversation takes them over from the previous one in the same project, for the AIs with the same name. When you approve a plan of Claude Code and it leaves the plan mode, the mode it changes to is saved. When you change the model of Codex, the effort returns to the default of the new model.

## Shared rules of a project

A `TEAMSTREAM.md` in the project (`--cwd`) holds working rules for Claude Code, Codex, agy and any ACP participants. `/rules init` creates a template. Write down the goal, who covers what, when work counts as done, and when to ask for a decision or confirmation. `/rules` shows where the file is and its state.

The rules are sent with the first request to each AI and with the next request after you edit them, also after joining and resuming. They apply whether sharing of notes is ON or OFF. To save tokens they may have up to 6,000 bytes of UTF-8. The `AGENTS.md` and `CLAUDE.md` of each CLI work as before. Progress and the conversation are recorded in the shared notes and the history file.

## Resume

`--resume` opens the last notes and AI conversations of the same project.

~~~sh
python3 teamstream.py --cwd /path/to/project --resume
~~~

Open a particular one with `--resume /path/to/team-notes.md`. The `.teamstream.json` next to the notes restores the project, the sharing setting and the conversation of each AI. Earlier instructions, public replies and shared notes are loaded onto the screen and can also be read with `/history`; `Esc` returns to the conversation. The start commands of ACP agents are saved in the Teamstream state directory of this device and used when resuming there. For a session from an old version or another device without that record, pass the original `--acp` argument.

Resuming uses the AIs and models from when you last quit. To go on with others, add `--agent` or `--model` to `--resume`.

The conversation is saved in a `.chat.jsonl` in the folder of the notes. If an old session has none, the public messages that Codex and Claude Code still have on this device are loaded by the saved conversation IDs. Up to 300 recent entries each of the conversation and of the shared notes are loaded. For notes of an old version without conversation IDs, name the project and pass the full path of the notes to `--resume`.

While Teamstream runs, `/resume` opens the list of conversations of the same project. If no question is waiting, `←` in an empty input does the same. Choose with `↑` and `↓`; Enter restores the participants, models, efforts and permission modes of that conversation. Ctrl+G closes the list. Switching stops the work that was running in the conversation you leave.

Name a conversation with, for example, `/rename Sync bug fix`. The name appears in the status and in the list.

### Resume requests that were cut off

Running requests, waiting requests and the progress of `/long` are saved in a `.queue.json` next to the notes. They survive when the terminal or the app closes suddenly. When you open the same conversation with `--resume` or `/resume`, the number of requests that were cut off appears at the bottom. They do not start by themselves.

| Input | What it does |
| --- | --- |
| `/queue` | Shows requests that were cut off, running or waiting. |
| `/queue run` | Resumes them in their original order. An AI that was in the middle of one is told to check what is done and go on. |
| `/queue run @codex` | The named AI takes over all of them, with the last report of the AI before it. |
| `/queue clear` | Drops them. |

`/long` goes on with the turns that were left. `/team` starts again from the plan. Requests canceled with `Esc` or the first `Ctrl+C` are not kept. Use `/quit` to close and keep the work.

## Let AIs join and leave during work

| Input | What it does |
| --- | --- |
| `/join claude sonnet` | Claude Code joins with Sonnet. Without a model ID, the saved choice or the default of the CLI is used. |
| `/join reviewer=codex` | Codex joins under the name `reviewer`. |
| `/join-acp extra "opencode acp"` | An ACP agent such as OpenCode joins. To choose a model, put its ID after the start command. If it needs a login, choose how in the question panel (if the CLI offers login methods). |
| `/kick reviewer` | Stops the connection and the work of the named AI. |

Then ask it with, for example, `@reviewer Look into this`. An AI that joins while sharing is ON receives the recent shared notes of this start with its next request. Removing an AI keeps its notes and its saved conversation. If one of the same name and type joins later, it resumes that conversation.

## Use the notes

| Input | What it does |
| --- | --- |
| Type `Look into it with the new conditions` and press `Ctrl+T` | Interrupts the running work of the target and puts this before the waiting requests. `/interrupt @agy <text>` does the same. |
| `/parallel @claude --read-only Look into the specification` | Asks for a read-only investigation, which can run alongside other read-only ones. |
| `/parallel @codex src/parser tests/parser -- Fix loading` | Runs parts side by side whose paths do not overlap. |
| `/decide Keep the existing format of the settings` | Records a decision of yours, which is delivered first while sharing is ON. |
| `/note The change is about loading the settings` | Records a note of yours. |
| `/share on`, `/share off` | Turns sharing on or off. The default is ON; start with it OFF with `--no-share`. A change during the conversation is kept when you resume. |
| `Ctrl+O`, `/share toggle` | Toggles sharing. |
| `F6`, `Ctrl+P`, `/short toggle` | Lets requests go on until done, or stop after a number of replies. Set the number as in `/short max=5`. |
| `F2`, `/view all` | Opens the full work log. |
| `F1`, `Ctrl+K`, `/keys` | Shows the list of shortcuts, also during work. |
| `Ctrl+Y`, `F3`, `/thoughts` | Shows or hides the thought summaries and progress that the CLIs publish. |
| `/view notes`, `/view claude` | Opens the shared notes or the work log of one AI. |
| `/history` | Shows the saved instructions, public replies and shared notes. |
| `/status`, `/quit` | Shows what runs and waits; quits, and closes the CLIs that were started. |

Both requests and answers may have several lines. If your terminal can send `Ctrl+Enter`, that key also confirms.

An ordinary additional instruction is passed into the running work. Use an interruption to make an AI stop and do something else. Without `@name` it goes to the current target. The priority request starts when the interruption is complete and the paths are free. Requests that were already waiting keep waiting.

`↑` and `↓` recall requests you sent before, and earlier answers in the answer panel. Answers typed as hidden input are not saved. In input of several lines these keys move by line, and reach the history from the first and last line. With several candidates, each Tab moves to the next.

The AIs are told how to write notes at the start. `[[memo: The old settings can be read too. config.py:42]]` shares information with everyone. `[[memo @editor: Please look into loading the old format]]` on a line of its own is a request for work to the named AI while sharing is ON. It is accepted once the closing brackets have arrived, and the screen and the notes show who asked whom. If that AI is idle and the paths are free, it starts right away; if the paths overlap, the request waits. Addressed notes from an AI that plans, reviews or builds in team work only share information and add no work.

An AI can make up to 4 requests per turn. Addressed notes from an AI that was itself asked arrive as information, such as results. If an AI ends its reply without a note, one short excerpt from the beginning of its public reply is recorded, only while sharing is ON.

## Work on one request as a team

### Work together without roles

Choose "Team together" with Tab, or type `/team` without an instruction. Nobody is assigned to plan, review or build; the AI that worked last starts right away. What one AI can finish alone, it finishes alone.

When a division of work or another view helps, that AI asks others. The results return to it, and it finishes the work. It can ask for up to 4 things at a time. An AI that was asked does not ask further ones. You can also write in the request whom to involve and how to divide it, as in "have codex look into it".

If you do not say how to divide it, the AI that starts works alone, to save usage. To have several AIs work on it, write **who does what**, as in "claude designs, codex builds" or "after codex builds it, have claude check it". Writing only "the two of you" does not decide a division.

Before work that changed files is committed, pushed or installed, another AI looks over the changes once.

While sharing is OFF, the AI that starts works alone.

A request goes on by itself until the AI writes `[[done]]` on the last line of a reply. That line is not shown in the conversation. The AI is told each time to write `[[done]]` when everything is done, when it needs your decision, or when it keeps failing in the same way. Without it the work goes on, so it does not stop by chance. When the AI asks a question, the question is put on hold and the work goes on. There is no limit on turns. This is the same for "Team together" and for a request to one AI. To stop after a number of replies, switch to short with `F6` (`Ctrl+P`) or `/short on`. In short, the work stops when the replies reach the number, with or without `[[done]]`. The number is 3 by default; change it as in `/short max=5`. The first line at the bottom shows `go on ∞` or `go on up to 3`. Your choice is kept for the next start. Input in between becomes an additional instruction, and `Esc` or "stop everything" stops it at any time.

### Build in parallel with one AI in charge

Stay in "Team together" and write the division into the request.

~~~text
claude is in charge. Let codex build the screen and agy the storage side by side, and claude puts it together at the end
~~~

The AI in charge gives each one its paths and its part. Parts whose paths do not overlap run at the same time, the others one after another. When all results are in, the AI in charge checks them and finishes. It waits while the others work. The paths are an instruction to the AIs, not a technical limit on writing. To be sure who is in charge, use `/long @claude <text>`.

### Go on until the work is done

Any request already goes on until it is done, so use `/long` to choose the AI that starts or the number of turns for one request. It runs as "Team together", with no limit on how often it asks other AIs. The number of the current turn is shown at the bottom.

| Input | Turns |
| --- | --- |
| `/long <text>` | Until the AI writes `[[done]]`. No limit on turns, whatever `/short` is set to. |
| `/long @claude <text>` | claude starts, and it goes on until `[[done]]`. |
| `/long max=100 <text>` | Up to the number given |

Give the AI that starts and the number together, as in `/long @claude max=20 <text>`. Even before the number is reached, it ends when the AI reports the end, when a reply fails, or when you stop it.

What you type meanwhile becomes an additional instruction. Stop at any time with `Esc` or "stop everything", and wrap up with "hand off". As it runs for long, it also uses much of your allowance.

### Work carefully in fixed steps

Use `/team <text>` for a request that must go through a plan and a review. These steps never start by themselves, not even in "Team together".

Assign the roles with `/roles`. If nothing is set, the first AI in the order (`F4`, `/order`) plans and builds, and all others review.

| Input | What it does |
| --- | --- |
| `/roles` | Choose who plans, reviews and builds from a list. |
| `/roles plan=claude review=agy build=codex` | Set the roles at once. You can also set only some of them. |
| `/roles review=claude,agy`, `/roles review=none` | Choose the reviewers, or leave the review out. |
| `/roles reset` | Restore the default. |
| `/team @claude <text>` | This time, let the named AI plan and build. |

The roles are kept when you resume. While an AI with a role is not connected, the default applies. The AI that planned does not review. An AI that only builds can also review the plan.

1. The planning AI looks into the project and presents a plan.
2. The others read the same plan and return gaps and concerns.
3. The building AI receives the plan and the comments, decides and builds. If every review failed, it stops before building.

If the request is only an answer to a question, a handoff, a commit or a push, the planning AI returns "No plan needed", and the building AI does it right away without a review.

The current step and who does it are shown at the bottom and in `/status`. After you answer a question, the same step goes on. Plans and reviews are handed over even while sharing is OFF. Decisions you add with `/decide` during the work are passed to the later steps. Quitting the app stops the running work.

What you type during team work goes to the AI of the current step and to the later steps. You can also add to a working AI with `@name`. `/team` and requests with `@name` to an AI that is not working wait until the team work ends. While the team waits for your answer to a question, requests to other AIs start right away.

### Run parts side by side

If the parts write to different places, name the files or directories with `/parallel @name path -- <text>`, separated by spaces. Parts that overlap, such as a file and its parent directory, wait for each other. The paths are also part of the instruction to the AI. An ordinary request starts after the other turns that use the project have ended.

Use `/parallel @name --read-only <text>` to run investigations side by side. If you know where to look, `/parallel @name --read-only docs -- <text>` can run alongside work that edits other places.

All AIs use the same working directory. Within one Teamstream the turns of the AIs run one at a time, individual requests included. An AI that waits for your answer or approval gives up its place, so another one can work first; if you answer meanwhile, two AIs may run at the same time. Use `/now` to start a request without waiting for another AI. If you edit the same files from another terminal or app, choose the moment with care.

### Change the same files side by side

`/worktree [@name] <text>` makes a copy of the project (a git worktree) and carries out the request there. Meanwhile the other AIs and you can go on in the project itself. The project has to be a Git repository, and Git 2.40 or later is needed.

| Input | What it does |
| --- | --- |
| `/worktree @claude Fix the settings screen` | Another Claude Code named `claude-w1` works in the copy. Up to 4 can run at the same time. |
| `@claude-w1 <text>` | Sends an additional instruction to it while it works. |
| `/worktree` | Shows the copies that are left and where they are. |
| `/worktree merge N` | Merges the changes of a copy that is left into the project. |
| `/worktree drop N` | Discards a copy that is left, together with its changes. |

The copy starts from the current state, uncommitted changes included. A newly started AI of the same type does the work, with the same model and permission mode. It does not know the conversation so far, so write what it needs into the request.

When the work is done, the changes are merged at the next break of the other AIs, and the copy is removed. They are not committed, and `/undo run` takes them back. If the same places changed in the project too, the same AI first brings both sides together in the copy. Marks of a conflict are never written to the files of the project.

- **What the copy lacks:** files that Git ignores, such as installed packages and settings. Tests and builds may not run there.
- **When it stops early:** a copy with changes is kept. `/worktree` shows it, also after quitting and restarting.
- **What is written to the repository:** the data about the copy and the contents of files used for comparing go into `.git`. No branch is created.

### When the usage limit runs short

You are told once when 90% of the 5-hour window or 98% of the weekly window is used.

- **"Team together" and `/long`:** at the next break another AI, the first suitable one in the order, takes over. It also does when the limit is reached in the middle. It receives the full request and the last report of the AI before it, and the count of `/long` goes on.
- **`/team`:** another AI takes over planning or building if the allowance is short. The review goes on with the opinions that arrived.
- **A request to one AI:** nobody takes over by themselves. The request that hit the limit and those waiting for that AI are kept. Hand them to another AI with `/queue run @name`, or go on with `/queue run` once the limit has reset.

This also applies if you named the AI, as in `/long @claude <text>`. Several Claude Code or Codex participants under different names count as sharing one allowance and do not take over from each other. If nobody can take over, team work is kept in `/queue` too. ACP agents that do not report their usage count as having enough.

## Answer questions from the AIs

A question does not stop the work. It goes on hold, and the AI is told to go on with what does not depend on it without waiting for the answer. For the parts that do, it makes an assumption or leaves them for later, and says which in its result. "Question on hold" appears above the input. When you answer later, the answer reaches that AI as an additional instruction, and it corrects what differs from its assumption. `/skip` closes the question without an answer. Only questions that cannot be passed, such as logging in or hidden input, still wait for your answer. What follows works for questions on hold and for those that wait.

When a question arrives, its number, the AI and the text appear in the conversation, and "Question on hold" or "Waiting for answer" above the input. Open the `Answer>` panel with `←` if the input is empty, or with `Ctrl+N` if you are typing. `/questions` opens it too. If it is already open, a new question appears by itself. `Shift+←` also works, though some terminals do not send it. Choose with `↑` and `↓` or by number and confirm with Enter. Where several choices are allowed, Space sets a check and Enter confirms. "Your own answer" lets you write text.

While the answer is empty, `Ctrl+N` goes to the question of another AI; so does `←` while choices are shown. Long questions and choices can be read in full in the conversation. Esc or Ctrl+G returns to the request you were typing.

You do not have to answer. A question that waits for an answer is closed when you send another instruction to the AI that asked, and the new instruction comes first. A question on hold stays. Requests to other AIs start with the question left open. `/skip` or `/skip N` leaves the answer out and lets the AI go on with its own assumptions.

Besides the question feature of the CLIs, you can answer `[[question: text]]` and lists under a heading such as "Questions" in a public reply. Those appear after the AI has finished its reply, one after another if there are several. When all answers are in, they are sent as the next request to that AI only. On resuming, the latest unanswered questions of this kind are restored from the saved conversation.

With `--plain`, see questions with `/questions` and answer with `/answer N <text>`. Questions that ask for hidden input can be answered in the panel of the normal screen.

## Interrupt, compact and review

| Input | What it does |
| --- | --- |
| `/stop`, `/stop @claude` | Interrupts the running work of the AI. You can go on in the same conversation. Waiting requests are carried out in turn. |
| `Esc`, `/stop all` | Interrupts all AIs and the team, and cancels the waiting requests. |
| "stop everything", "stop" | Same as `Esc`: stops at once and asks nothing of the AIs. |
| "hand off", "hand off and push", `/finish` | Stops all work and waiting requests, and asks only the one AI that knows the state of the work to wrap up, without plan or review. You can say what to do, as in `/finish commit and push`. Asked as "hand off when the current work is done", it does not interrupt and wraps up after the current turn. |
| "resume", "continue" | After a wrap-up, goes on with the requests that the wrap-up stopped, where they left off. The same as `/queue run`. |
| `/compact`, `/compact @claude` | Summarizes the conversation of the AI with the feature of its CLI, after the current work and in the order requested. |
| `/diff`, `/diff "path with spaces"` | Shows the Git diff and the untracked files of the project. Paths start at the project. |
| `/review @reviewer Focus on compatibility` | Asks the AI to review the uncommitted changes of the project. The focus may be left out. |

What you type counts as such a request only if it consists of nothing but words for stopping, handing off, committing and pushing, and words like "please". "Implement the stop button" or "Tell me when it is finished" are ordinary requests. "Commit and push" alone goes into the running work, or to one AI if nothing runs.

The team request in progress and the waiting requests at a wrap-up stay in `/queue`. After a wrap-up, teamstream does not send "go on" by itself. Answers to questions and plain input get one reply from the AI that knows the state of the work, and no new team work starts. The bottom line shows that the work is wrapped up. Send "resume" or `/queue run` to go on. A new request with `/team` or `/long` also ends the wrap-up.

Interrupting works for Codex, Claude Code and ACP agents. Compacting works for Claude Code, Codex and ACP agents that offer `/compact`. The next request after that includes `TEAMSTREAM.md` and some of the recent decisions and notes shared since the start. Notes are included while sharing is ON.

## Undo the changes of a request

| Input | What it does |
| --- | --- |
| `/undo` | Shows the files and the diff that changed in the last request. Nothing is changed yet. |
| `/undo run` | Takes those changes back. Repeat it to go back one request at a time. |
| `/undo redo` | Brings them back again, until an AI changes files the next time. |

The state of the files is noted before an AI starts and after it ends, and only the difference is taken back. Uncommitted changes from before the request stay. Files that changed after the request are left alone and named. The AIs are told about it with the next request.

- **What counts as one:** AIs whose work overlapped in time count as one. So does the whole work of a team. Files that you change yourself during the work are part of it.
- **Which files:** files in the project folder that belong to a Git repository. Left out are files that Git ignores, untracked files above 20 MB, nested repositories and everything outside the project.
- **Git history:** commits, branches and the staging area do not change. If the AI committed, the restored files become uncommitted changes. A push or any other effect outside cannot be undone.
- **How long:** the latest 50 are kept until you close the conversation. They are in a temporary folder; nothing is written to the repository.

## Status bar and work log

The bottom shows the project, whether sharing and thoughts are on, and one line for each AI. Lines of working AIs have a color. Usage reads `ctx 59.3% 593k/1.00M | 5h 13% ↻3h25m | 7d 68% ↻1d23h` in every display language: `ctx` is the share of the context the conversation uses, with its tokens; `5h` and `7d` are the used shares of your five-hour and weekly limits; `↻` is the time left until a limit resets, shown only if the CLI reports it. The shares of the limits are green below 70%, orange from 70% and red from 90%, also in `/status`. An old figure from before the window reset has no color. In `/status`, `—` means that the CLI has not reported a value yet. Claude Code reports the size of its context when a reply is complete. On a narrow screen, F4 changes which AI is shown first, and `/status` shows everyone.

A request appears in the conversation with the name of its target. One that cannot start yet shows "Request queued" and the reason. The elapsed time is shown during work, and the character left of the name turns. When an operation needs your approval, its number and how to answer stay above the input.

Your requests and answers have a gray background. `**Bold**` is shown in bold, and paragraphs and lines of code are kept. `F2` or `/view all` shows the input and output of tools in full. `Ctrl+Y`, `F3` or `/thoughts` shows or hides the thought summaries and progress that the CLIs publish; they appear in the conversation from then on, and earlier ones can be read with `F2`. Headings are purple for Claude, light blue for Codex and green for agy. The shared notes record notes, decisions and short excerpts of public replies.

The log stays in the normal scrollback of the terminal. When the number of columns changes with the font size or the orientation, the conversation is drawn again in the new width after about 2 seconds (up to the latest 4,000 lines). This clears the scrollback first, including what was there before Teamstream started. Go back with the scroll bar or mouse wheel of your terminal, or by swiping. The input and the status are at the very bottom. `--plain` uses ordinary line output for automation.

Markdown tables in replies are shown as a list, with the column names in bold and indented text. Links show their name and open from it on terminals that support that. Links to files of the project show only the name and line, as in `config.py:42`. Code is shown in color without its marks, and headings and numbered items get an empty line before them. The original Markdown is kept in the history.

Turning sharing OFF stops new notes from the AIs and the delivery of waiting ones, and cancels requests between AIs that have not started. Notes already recorded and input already given to a CLI remain. Your own notes are recorded in the file even while it is OFF. The order of sharing and the allowance for notes depend on the conversation of each AI.

## When notes arrive during work

| AI | How it receives notes |
| --- | --- |
| Codex | Passed into the running turn with `turn/steer` of the App Server. |
| agy | Passed into the running turn by steering with an additional ACP `session/prompt`. At the moment a turn changes it may count as the next turn. |
| Claude Code | The hooks `PostToolUse` and `PostToolUseFailure` add notes after a tool ran. If it ends its reply without using a tool, they come with your next request. |
| Other ACP v1 agents | They can post during a reply. Notes for them come with your next request. |

A normal note has up to 600 bytes of UTF-8; an AI receives up to 2 at once and 4 per turn. The number of tokens depends on the model. Recent duplicates from the same author are left out, and idle AIs receive notes with their next request, which limits extra turns and context. Up to 12 wait for each AI. Beyond that, normal notes leave the queue but stay in the file. Your decisions are delivered before normal notes.

An operation waiting for approval is shown above the input. `y` and Enter allows it, `n` and Enter refuses it. Where `a` is shown, you can allow it for the whole conversation. With several, you answer the one shown. If you send another instruction instead, the operation is not carried out and the new instruction comes first. `/approvals` shows the full text, and `/allow N`, `/always N` and `/deny N` answer by number. The sandbox and permission settings of the CLIs apply. Forms of approval and questions that this terminal cannot handle are reported to the CLI as unsupported.

## Interfaces used

- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Claude Code streaming output](https://code.claude.com/docs/en/headless#stream-responses) and [hooks](https://code.claude.com/docs/en/hooks#posttooluse)
- [Claude Code usage limit fields](https://code.claude.com/docs/en/statusline#rate-limit-usage)
- [Claude Code permission modes](https://code.claude.com/docs/en/permission-modes) and [questions to the user](https://code.claude.com/docs/en/agent-sdk/user-input)
- [Antigravity CLI over ACP](https://antigravity.google/docs/acp/) and [model usage](https://antigravity.google/docs/cli/commands/usage/)
- [ACP turns and streaming](https://agentclientprotocol.com/protocol/v1/prompt-turn)
- [OpenCode over ACP](https://opencode.ai/docs/cli/acp/)
