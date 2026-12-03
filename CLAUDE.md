# Setting up Tidy Folder

Use this when someone pastes this repo's link and asks you to set it up, for example "Set up and open https://github.com/aibuildlogs/tidy-folder". The people asking are usually not programmers. Use plain words and ask one question at a time.

Tell them up front that you will ask their permission before running a few commands, and that this is normal.

1. Check for Python 3.9 or newer first.
   - Mac: run `xcode-select -p`. If it fails, ask them to run `xcode-select --install` in Terminal, wait for it to finish (they tell you), then continue. That also provides the Python 3.9 that Tidy Folder needs.
   - Windows: run `python --version`. If Python is missing (Windows then offers the Microsoft Store), ask them to run `winget install --id Python.Python.3.12` in PowerShell, wait for it to finish, and open a new terminal.
2. Install. If `~/.claude/skills/tidy-folder` does not exist, run `git clone https://github.com/aibuildlogs/tidy-folder ~/.claude/skills/tidy-folder`. If it exists, run `git -C ~/.claude/skills/tidy-folder pull`.
3. Start the page in the BACKGROUND (it keeps running until stopped):
   `python3 ~/.claude/skills/tidy-folder/scripts/tidy.py serve --open --demo` (on Windows, `python` instead of `python3`)
4. Read the URL it printed. If the browser did not open, share that URL with them.
5. Tell them, in about three plain lines:
   - The page is open on a practice folder of fake files, so they can try it safely.
   - To tidy a real folder, press "Choose another folder" in the page, or ask Claude "tidy my Desktop".
   - Nothing moves until they press Tidy, and Undo puts back every file that is still where the tidy put it.

After setup, follow `SKILL.md` for everything else (tidying, undo, schedules). Never move, copy or delete their files yourself.
