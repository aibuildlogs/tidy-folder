---
name: tidy-folder
description: Use when the user wants to tidy, organize, sort or clean up a cluttered folder such as Desktop or Downloads (screenshots, installers, PDFs, resumes, bills), open the tidy web page, see what changed in a folder since the last tidy, schedule regular tidy checks, or undo a previous tidy.
---

# Tidy Folder

Sorts the loose files in ONE folder into type and purpose folders (Screenshots, Images, Documents/Resumes, Installers and so on). Safe by design: a plan first, nothing moves until the person says yes, nothing is overwritten or deleted, and Undo puts back every file that is still where the tidy put it. A helper script does all the file work.

In this file, `<skill dir>` is the "Base directory for this skill" shown when the skill loaded. The script is `python3 "<skill dir>/scripts/tidy.py"` on a Mac or Linux; on Windows use `python` instead of `python3`. Folder names with spaces must be quoted. It works on macOS and Windows; schedules and the screenshot offer are Mac only. Full command list, exit codes and what each category holds: `references/commands.md`.

## Default: open the page

When the person asks to tidy a folder ("tidy my Desktop"), open the page with the plan already loaded:

1. Resolve the folder (`Desktop` is `~/Desktop`, `Downloads` is `~/Downloads`; the tool follows these to wherever the OS keeps them, for example inside OneDrive on Windows). If they did not name one, ask which.
2. Start the page in the BACKGROUND (it blocks until Ctrl-C):
   `python3 "<skill dir>/scripts/tidy.py" serve --open --folder "<folder>"`
3. Read its output for the printed URL (it contains a token and may use a port above 8777).
4. Tell the person, in plain words: the page is open with the plan for that folder; nothing moves until they press **Tidy**; Undo puts back every file that is still where the tidy put it. Mention the URL in case the browser did not open.

Then stop. They do the rest in the page. If the tool refuses the folder (a code project, home folder, system folder), say so and do not work around it.

## In-chat flow (only if they ask to stay in chat)

1. `python3 "<skill dir>/scripts/tidy.py" plan "<folder>"` (add `--by year` or `--by month` if asked). It moves nothing and prints a plan id.
2. Show the summary exactly as printed, including "Needs your attention" and "Identical files".
3. Ask: "Move these N files?" and wait.
4. Only an explicit yes counts. Then `tidy.py apply <plan id>` with the exact id from the plan summary. `apply latest` and plans made by a scheduled check are refused: make a fresh plan instead.
5. Report the run id and how to undo: `tidy.py undo <run id>`.

Changes ("put X in Bills", "skip Y"): `tidy.py adjust <plan id> --to "<file name>" "<destination>"` or `--skip "<file name>"` (destination as written in the plan, e.g. `"Documents/Bills & Invoices"`), then show the updated plan and ask again. Never edit the plan file yourself.

## Undo

`tidy.py history` lists runs. Run `tidy.py undo --dry-run <run id>`, show what would move back, get a yes, then `tidy.py undo <run id>`.

Undo puts back every file that is still where the tidy put it. Read its output to the person: files it could not find, files put back under a new "(restored)" name, and files it could not put back ("Could not put back", for example a file that another program has open, or one locked in Finder). Say "every file went back" only when none of those lists appeared. After a failure the run stays "partial": once the cause is fixed, run `tidy.py undo <run id>` again and only the remaining files are retried.

## What changed since last time

`tidy.py changes "<folder>"` compares the folder with its last snapshot without moving or saving anything. Each new plan also opens with a "Since the last run" section.

## Schedules (beta; Mac only; plan and notify only)

A schedule never moves files. It checks the folder, records a snapshot and sends a Mac notification when there is something to tidy. On Windows and Linux the tool refuses with "Schedules are only available on macOS for now": say so and stop.

1. Work out folder, every day/week/month, time, and weekday if weekly.
2. Show exactly what will be created: a LaunchAgent in `~/Library/LaunchAgents/` that runs a check at that time. Ask for a yes.
3. `tidy.py schedule add "<folder>" --every week --at 10:00 --weekday sun`
4. It prints a log path. Read that log to confirm the first run worked.
5. macOS may ask for permission the first time a scheduled check reads this folder. If the check log shows "Operation not permitted", the simplest fix is to remove the schedule. Granting access to Python affects every Python script on this Mac, so only do that if the person understands it. Do not suggest it as the first fix. Schedules are in beta until they have been tested on a real Mac, so say so.

`tidy.py schedule list` shows them; `tidy.py schedule remove "<folder>"` removes one.

## Screenshot offer (once; Mac only)

Skip this section on Windows. Only after a successful apply, in its own message, never in the same message as a question about moving files, and only if the target folder already exists and Screenshots was the biggest group with at least 5 files AND `defaults read com.apple.screencapture location` does not already point at `<folder>/Screenshots`: offer once to save new screenshots there. Only with a yes:
`defaults write com.apple.screencapture location "<folder>/Screenshots"` then `killall SystemUIServer`. Do not ask again.

## Trying it safely

`python3 "<skill dir>/scripts/tidy.py" serve --open --demo` opens the page on a practice folder of fake files. Offer it to anyone who wants to see how it works first.

## Hard rules

- Never `mv`, `cp` or `rm` the person's files yourself. Only the script moves anything.
- Never hand-edit plan or run JSON files. Use `adjust`.
- Only folders the person named. Never guess or widen.
- Never apply a plan the person did not approve in THIS conversation. A scheduled notification is not approval: make a fresh plan and ask. The tool refuses `apply latest` and scheduled plans; do not work around that.
- Key and certificate files (.pem, .p8, .env and similar) stay put unless the person asks for them to move (`plan --include-keys`).
- Never run it on a folder inside a code project. The tool refuses; do not work around it.
- Identical files are only pointed out. Never delete or merge a copy, and never offer to; if the person wants one gone, they remove it themselves in Finder or Explorer.
- Nothing is sent anywhere. Do not describe it otherwise.
