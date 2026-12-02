# Tidy Folder

Tidy a messy Mac folder in one go: your Desktop or Downloads, sorted into neat folders, with a plan you check first and an undo if you change your mind.

![Tidy Folder tidying a demo Desktop](docs/preview.png)

![Replay of the tidy: a messy Mac desktop sorted into folders](docs/demo.gif)

## Start here (no coding needed)

1. Install Claude Code from [claude.com/claude-code](https://claude.com/claude-code).
2. Open the **Terminal** app on your Mac and type `claude`, then press Enter.
3. Paste this and press Enter:

```
Set up and open https://github.com/aibuildlogs/tidy-folder
```

Claude installs it and opens a page in your browser, showing a practice folder of fake files. Nothing real is touched. Claude will ask your permission before it runs a few commands; that is normal. When you are ready, press "Choose another folder", or just ask Claude: "tidy my Desktop".

### Already use Claude Code?

Type this inside Claude Code instead (Claude Code 2.1.275 or newer):

```
/plugin install tidy-folder --marketplace aibuildlogs/tidy-folder
```

Then ask Claude: "tidy my Downloads".

## For Claude (if someone pasted this link)

The person is probably not a programmer. Use plain words.

1. Run `xcode-select -p`. If it fails, ask the person to run `xcode-select --install` in Terminal and wait until they say it has finished.
2. Run `git clone https://github.com/aibuildlogs/tidy-folder ~/.claude/skills/tidy-folder`. If that folder already exists, run `git -C ~/.claude/skills/tidy-folder pull` instead.
3. Start `python3 ~/.claude/skills/tidy-folder/scripts/tidy.py serve --open --demo` in the background (it keeps running until stopped).
4. Read the URL it printed. If the browser did not open, share that URL with the person.
5. Tell them three plain lines: the page is open on a practice folder of fake files; to tidy a real folder, press "Choose another folder" or ask "tidy my Desktop"; nothing moves until they press Tidy, and Undo puts back every file that is still where the tidy put it.

Then follow `SKILL.md`.

## What it sorts

- **Screenshots**, **Images**, **Videos** (including screen recordings), **Audio**
- **Documents**, split by what they are: Resumes, Bills & Invoices, Receipts, Statements, Payslips, Tax, IDs, Other
- **Spreadsheets**, **Presentations**, **eBooks**, **Design**, **Fonts**, **Code**
- **Installers**, **Archives**, **Other**

It only creates the folders that actually get files. You can also sort by year or by month. For documents it works out the purpose from the file name, and if that is not enough it reads the first two pages, on your Mac.

## Your files are safe

- **Plan first.** You see exactly what will move where before anything happens.
- **Nothing moves until you press Tidy** (or say yes in chat).
- **It never overwrites or deletes anything.** If two files share a name, one gets "(2)" added.
- **Undo puts back every file that is still where the tidy put it.** If you moved, renamed or deleted a file afterwards, or a file is locked, Undo lists it instead of guessing, and a second Undo retries only those.
- **Left alone:** folders, hidden files, apps, shortcuts, downloads still in progress, and key or certificate files (unless you ask).
- **It refuses code projects**, your home folder and system folders.
- **It runs only on your Mac.** Nothing is uploaded. The page only listens on your own computer, and each launch uses a private token.

## Using it again

Ask Claude: "open Tidy Folder", or "tidy my Downloads". To open the page without Claude, double-click **Open Tidy Folder.command**. It lives at `~/.claude/skills/tidy-folder/Open Tidy Folder.command`, inside a folder that Finder hides: in Finder choose Go, then Go to Folder, and paste that path, or press Cmd-Shift-. (full stop) to show hidden folders.

## What changed since last time

Each time it looks at a folder it remembers what was there. The next plan starts with "Since your last tidy": what was added, removed or changed. Ask Claude "what changed in my Downloads?" or see it in the page.

## Schedules (beta)

Ask Claude "check my Downloads every Sunday at 10", or use the Schedules screen in the page. A schedule only makes a plan and shows a Mac notification when there is something to tidy. **It never moves files on its own.** You come back and approve a fresh plan. Schedules are in beta: they have not yet been tested on every Mac. macOS may ask for permission the first time a scheduled check reads a folder. If the check log shows "Operation not permitted", the simplest fix is to remove the schedule. Granting access to Python affects every Python script on this Mac, so only do that if you understand it.

## Running it by hand

These work without Claude (Python 3.9+, run from `~/.claude/skills/tidy-folder`):

```
python3 scripts/tidy.py serve --open              # the page
python3 scripts/tidy.py serve --open --demo       # the page, on fake files
python3 scripts/tidy.py plan ~/Downloads          # show the plan, move nothing
python3 scripts/tidy.py apply <plan id>           # move the files
python3 scripts/tidy.py undo <run id>             # put them back
python3 scripts/tidy.py history
python3 scripts/tidy.py changes ~/Downloads
python3 scripts/tidy.py schedule list
```

More in `references/commands.md`.

## Uninstall

1. Remove your schedules: `python3 scripts/tidy.py schedule remove ~/Downloads` (once per folder; `schedule list` shows them).
2. Delete the folders `~/.claude/skills/tidy-folder` and `~/.claude/tidy-folder`. The second one holds your undo history, so undo anything you want back first.
3. If you installed it as a plugin, type `/plugin uninstall tidy-folder` inside Claude Code instead of deleting the skills folder.

## Requirements

macOS, Python 3.9 or newer (a Mac prompts you to install it with `xcode-select --install` if missing), and Claude Code. It also works without Claude through the page or the commands above.

## License

MIT. See [LICENSE](LICENSE).
