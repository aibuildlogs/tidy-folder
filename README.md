# Tidy Folder

Tidy a messy folder in one go, on a Mac or a Windows PC: your Desktop or Downloads, sorted into neat folders, with a plan you check first and an undo if you change your mind.

![Tidy Folder tidying a demo Desktop](docs/preview.png)

![Replay of the tidy: a messy desktop sorted into folders](docs/demo.gif)

## Start here (no coding needed)

1. Install Claude Code from [claude.com/claude-code](https://claude.com/claude-code).
2. Open a terminal: the **Terminal** app on a Mac, **PowerShell** on Windows. Type `claude` and press Enter.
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

1. Check for Python 3.9 or newer.
   - Mac: run `xcode-select -p`. If it fails, ask the person to run `xcode-select --install` in Terminal and wait until they say it has finished. That provides Python and Git.
   - Windows: run `python --version`. If it is missing (Windows then offers the Microsoft Store), ask the person to run `winget install --id Python.Python.3.12` in PowerShell, wait until it finishes, and open a new terminal. Git is already there: Claude Code on Windows needs Git for Windows.
2. Run `git clone https://github.com/aibuildlogs/tidy-folder ~/.claude/skills/tidy-folder`. If that folder already exists, run `git -C ~/.claude/skills/tidy-folder pull` instead.
3. Start the page in the background (it keeps running until stopped): `python3 ~/.claude/skills/tidy-folder/scripts/tidy.py serve --open --demo`. On Windows use `python` instead of `python3`.
4. Read the URL it printed. If the browser did not open, share that URL with the person.
5. Tell them three plain lines: the page is open on a practice folder of fake files; to tidy a real folder, press "Choose another folder" or ask "tidy my Desktop"; nothing moves until they press Tidy, and Undo puts back every file that is still where the tidy put it.

Then follow `SKILL.md`.

## What it sorts

- **Screenshots**, **Images**, **Videos** (including screen recordings), **Audio**
- **Documents**, split by what they are: Resumes, Bills & Invoices, Receipts, Statements, Payslips, Tax, IDs, Other
- **Spreadsheets**, **Presentations**, **eBooks**, **Design**, **Fonts**, **Code**
- **Installers**, **Archives**, **Other**

It only creates the folders that actually get files. You can also sort by year or by month. For documents it works out the purpose from the file name, and if that is not enough it reads the document's text, on your own computer.

## Your files are safe

- **Plan first.** You see exactly what will move where before anything happens.
- **Nothing moves until you press Tidy** (or say yes in chat).
- **It never overwrites or deletes anything.** If two files share a name, one gets "(2)" added.
- **Undo puts back every file that is still where the tidy put it.** If you moved, renamed or deleted a file afterwards, or a file is locked, Undo lists it instead of guessing, and a second Undo retries only those.
- **Identical files are pointed out, not deleted:** when two files have exactly the same content, the plan says so. Both still move, and you decide what to do with the spare copy.
- **Left alone:** folders, hidden files, Mac apps, shortcuts and aliases, downloads still in progress, files that another program has open, and key or certificate files (unless you ask).
- **Files that live only in iCloud or OneDrive are never downloaded.** They are sorted by name alone.
- **It refuses code projects**, your home folder, system folders and hidden settings folders.
- **It runs only on your computer.** Nothing is uploaded. The page only listens on your own machine, and each launch uses a private token.

## On Windows

Everything above works the same on Windows 10 and 11, with these differences:

- If OneDrive keeps your Desktop or Documents, Tidy Folder follows it there.
- Files that Windows itself hides (desktop.ini, Thumbs.db, anything marked hidden or system) and `.lnk` shortcuts stay where they are.
- "Open in Explorer" and "Choose folder" use Windows' own dialogs.
- Schedules are not available on Windows yet. The Schedules screen says so.
- Document contents are read with a small built-in reader for PDF and Word files. It only sees plain text: scanned PDFs, many PDFs exported by design and office programs, and `.doc` or `.rtf` files are sorted by their names.
- `.exe` and `.msi` files go to Installers.

## Using it again

Ask Claude: "open Tidy Folder", or "tidy my Downloads". To open the page without Claude:

- Mac: double-click **Open Tidy Folder.command**. It lives at `~/.claude/skills/tidy-folder/Open Tidy Folder.command`, inside a folder that Finder hides: in Finder choose Go, then Go to Folder, and paste that path, or press Cmd-Shift-. (full stop) to show hidden folders.
- Windows: double-click **Open Tidy Folder.cmd**. Paste `%USERPROFILE%\.claude\skills\tidy-folder` into the address bar of a File Explorer window to get there.

## What changed since last time

Each time it looks at a folder it remembers what was there. The next plan starts with "Since your last tidy": what was added, removed or changed. Ask Claude "what changed in my Downloads?" or see it in the page.

## Schedules (beta, Mac only)

Ask Claude "check my Downloads every Sunday at 10", or use the Schedules screen in the page. A schedule only makes a plan and shows a Mac notification when there is something to tidy. **It never moves files on its own.** You come back and approve a fresh plan. Schedules are in beta: they have not yet been tested on every Mac. macOS may ask for permission the first time a scheduled check reads a folder. If the check log shows "Operation not permitted", the simplest fix is to remove the schedule. Granting access to Python affects every Python script on this Mac, so only do that if you understand it.

## Running it by hand

These work without Claude (Python 3.9+, run from `~/.claude/skills/tidy-folder`; on Windows type `python` instead of `python3`, and `$HOME\Downloads` instead of `~/Downloads`):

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

## New in 1.2.0

- The plan lists files with identical content, so you can spot re-downloads. Nothing is deleted.

## New in 1.1.0

- Runs on Windows as well as a Mac.
- Shortcuts (`.lnk`, `.url`, `.webloc`) stay where they are, like aliases.
- Windows screenshot names ("Annotation …", "Capture.png") count as screenshots.
- A folder your system marks hidden, or one inside such a folder, is refused.
- `Desktop` or `Downloads` on its own means the one in your home folder.

## Uninstall

1. On a Mac, remove your schedules: `python3 scripts/tidy.py schedule remove ~/Downloads` (once per folder; `schedule list` shows them).
2. Delete the folders `~/.claude/skills/tidy-folder` and `~/.claude/tidy-folder` (on Windows they are inside `C:\Users\<you>`). The second one holds your undo history, so undo anything you want back first.
3. If you installed it as a plugin, type `/plugin uninstall tidy-folder` inside Claude Code instead of deleting the skills folder.

## Requirements

macOS or Windows 10/11, Python 3.9 or newer (a Mac prompts you to install it with `xcode-select --install`; on Windows use `winget install --id Python.Python.3.12` or python.org), and Claude Code. It also works without Claude through the page or the commands above. The test suite (`python3 -m unittest discover -s tests`) has been run on macOS, Windows and Linux.

## Contributing

Bug reports and pull requests are welcome.

- Found a problem? [Open an issue](https://github.com/aibuildlogs/tidy-folder/issues). Say whether you are on a Mac or Windows, your Python version (`python3 --version`), and what the plan or the page showed. Never paste your undo log or real file names you would not want public.
- For anything bigger than a small fix, open an issue first so we agree on the shape before you write it.
- Keep the rules that make it safe: files are moved, never deleted or overwritten; a plan is shown and the person says yes before anything moves; every move is logged so Undo can put it back. A change that weakens one of these will not be merged.
- Standard library only. No dependencies, no build step, no CI; the maintainer runs the tests by hand before merging.
- Add or update a test in `tests/` and run the whole suite before you send a pull request: `python3 -m unittest discover -s tests` (on Windows, `python`). It takes about a minute and should report no failures.
- Keep personal data out of the repo: no real names, no paths from your own machine, no file names from your own folders. The tests use `/Users/x` and `C:/Users/x`.
- Reports from real Windows PCs are especially useful: the Windows side has only been exercised in tests so far.

## License

MIT. See [LICENSE](LICENSE).
