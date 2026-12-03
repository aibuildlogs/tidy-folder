# tidy-folder reference

Run everything as `python3 "<skill dir>/scripts/tidy.py" <command>` (`python` instead of `python3` on Windows). State lives in `~/.claude/tidy-folder/` (on Windows `C:\Users\<you>\.claude\tidy-folder\`; override with the `TIDY_FOLDER_STATE` environment variable).

## Platforms

- macOS: everything.
- Windows 10 and 11: everything except schedules. The page's folder picker and "Open in Explorer" use Windows' own dialogs. `Desktop`, `Downloads` and the other known folders are found where Windows keeps them, even when OneDrive has moved them. Output is UTF-8.
- Linux: the commands and the page work and are tested; there is no folder picker and no schedules.

## Commands

| Command | What it does |
| --- | --- |
| `plan <folder> [--by none\|year\|month] [--include-keys] [--full]` | Print what would move. Moves nothing. Saves the plan and a snapshot. `--full` lists every file. `--include-keys` also plans key/certificate files into `Keys & Certificates/`. |
| `adjust <plan id> [--to NAME DEST] [--skip NAME]` | Change a saved plan (repeatable), then prints it again. |
| `apply <plan id>` | Move the files in the plan, one at a time, never overwriting. Prints the run id. Needs the exact id from the plan summary: `latest` and plans made by a scheduled check are refused. |
| `undo [run id] [--dry-run]` | Put back every file that is still where the tidy put it. `--dry-run` shows what would happen. Lists files that were missing, came back as "(restored)", or could not be put back (the run then stays `partial`; run undo again after fixing the cause and only those are retried). |
| `history [--folder <folder>]` | List past runs, or one folder's snapshots. |
| `changes <folder>` | What changed in the folder since its last snapshot. Saves nothing. |
| `schedule add <folder> --every day\|week\|month --at HH:MM [--weekday sun..sat] [--day N] [--by ...] [--no-load]` | Create a plan-and-notify LaunchAgent (Mac only; refused elsewhere). `--no-load` writes it without starting it. |
| `schedule list` / `schedule remove <folder-or-label>` | Show or remove schedules. |
| `scheduled-run <folder>` | What the schedule runs. Never moves files. Not for manual use. |
| `serve [--open] [--demo] [--folder <folder>] [--port N]` | Start the local page. Prints the URL with a token and blocks until Ctrl-C. Port 8777, or the next free one. |

Exit codes: 0 success, 2 the request was refused (unsafe folder, bad argument), 1 any other error. Errors print as `error: ...` on stderr.

## What each category holds

- Screenshots: screenshots from macOS or Windows (flagged by macOS, or named like one: "Screenshot …", "Screen Shot …", "CleanShot …", "Annotation …", "Capture.PNG"). Images, Videos (including screen recordings), Audio.
- Documents, split by purpose: Resumes, Bills & Invoices, Receipts, Statements, Payslips, Tax, IDs, Other. Purpose comes from the file name first, then from the document's text, read on this computer: with macOS's own tools on a Mac (pdftotext when installed, else Spotlight's importer), and with a small built-in reader for PDF and Word (.docx) files elsewhere. The built-in reader sees only plain text, so scanned PDFs and PDFs with embedded subset fonts are judged by name. Low-confidence documents go to Documents/Other.
- Spreadsheets, Presentations, eBooks, Design, Fonts, Code.
- Installers (dmg, pkg), Archives (zip and similar), Other.
- `--by year` adds `<Category>/2026/`; `--by month` adds `<Category>/2026/11 Nov/`. The date is the file's created date.
- Only folders that receive files are created. The keyword lists are in `rules.json`.

## Always left in place

Folders, hidden files (dot-files, and on Windows anything with the hidden or system attribute, desktop.ini and Thumbs.db), Mac apps and bundles (on Windows, `.exe` and `.msi` files are installers and go to Installers), symlinks, aliases and shortcuts (.lnk, .url, .webloc), unfinished downloads (.crdownload, .part, .download), and key/certificate files (.p8 .pem .key .p12 .pfx .cer .crt .mobileprovision .env .ppk .jks .keystore .asc .gpg .kdbx .ovpn, and files named `credentials` or `id_rsa` and similar), which are listed under "Needs your attention". Files with identical content are listed under "Identical files" (the `duplicates` key of the plan JSON: groups of names with their size); every copy still moves as planned and nothing is deleted. Files are compared only when their sizes match, first by a 64 KB sample from each end and then by a full SHA-256; empty files, files over 1 GB and cloud placeholders are not compared. Files that exist only in iCloud or OneDrive (not downloaded) are never opened, so they are sorted by name and extension only. A file that another program has open cannot be moved on Windows; it is listed as skipped. It refuses your home folder, the top of a disk, system folders (`/System`, `/Library`, `/usr` and so on; `C:\Windows`, `Program Files`, `ProgramData` on Windows), hidden settings folders such as `~/.ssh` or `AppData`, and anything inside a git repository or code project.

## Where state lives

`~/.claude/tidy-folder/` holds `plans/`, `runs/` (the undo logs), `snapshots/<folder>/`, `logs/` (schedule logs) and demo folders. Schedules (beta, Mac only) are `~/Library/LaunchAgents/com.tidy-folder.<name>.plist`. If a scheduled check log shows "Operation not permitted", the simplest fix is to remove the schedule; granting access to Python affects every Python script on this Mac.

## Uninstall

1. Remove every schedule: `schedule list`, then `schedule remove <folder>` for each.
2. Delete `~/.claude/skills/tidy-folder` and `~/.claude/tidy-folder`. (Deleting the state folder removes the undo history, so undo anything you want back first.)

## Installing as a plugin (what the docs say)

Checked against the Claude Code docs: https://code.claude.com/docs/en/plugins-reference (the manifest reference), https://code.claude.com/docs/en/plugin-marketplaces (create a marketplace) and https://code.claude.com/docs/en/plugins/marketplace-reference.md.

- The standard layout table says: a plugin with `SKILL.md` at its root, no `skills/` directory and no `skills` key loads as a single skill. The `skills` manifest field also accepts `"."` for the plugin root.
- A marketplace entry's `source` may be `"./"` (or `"."`), meaning the plugin is at the marketplace root, so one repo can be both marketplace and plugin.
- So this repo includes `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` (source `./`) with no files moved. `claude plugin validate .` passes (only a missing-icon notice). Install with `claude plugin marketplace add aibuildlogs/tidy-folder` then `claude plugin install tidy-folder@tidy-folder`.
- Caveats from the docs: a plugin's skill is namespaced by the plugin name; a root `CLAUDE.md` is not loaded as context in a plugin (the clone route below is what that file is for); a root `SKILL.md` makes Claude Code fetch every git submodule (this repo has none). The plugin route has not been tested end to end.
- The clone route (`git clone` into `~/.claude/skills/tidy-folder`) remains the primary, tested install path.
