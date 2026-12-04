<p align="center">
  <img src="raycast/assets/granola2obsidian.png" width="128" alt="granola2obsidian icon">
</p>

<h1 align="center">granola2obsidian</h1>

<p align="center">
  Automatic, local sync of <a href="https://granola.ai">Granola</a> meeting notes into an Obsidian vault on macOS.<br>
  Works on the free Granola plan: no API key, no export step.
</p>

Every 20 minutes it checks Granola for new meetings and writes one Markdown note per meeting (AI summary plus transcript) into your vault.

## How it works

1. **Auth is delegated.** [granola-cli](https://github.com/magarcia/granola-cli) does its own browser sign-in and stores its session in the macOS Keychain. It refreshes its own tokens. This script never reads or stores a token.
2. **Fetch.** The script shells out to the CLI:
   - `granola meeting list -o json` for ids, titles and timestamps
   - `granola meeting enhanced <id> -o markdown` for the AI summary
   - `granola meeting transcript <id>` for the transcript
3. **Write.** New meetings become `<vault>/<notes folder>/YYYY-MM-DD_Title.md`.
4. **Schedule.** A launchd agent runs the script on a timer. It is not a daemon: it starts, runs for a few seconds and exits. It comes back after a reboot or login.

### Note format

```markdown
---
granola_id: 00000000-0000-0000-0000-000000000000
title: "Weekly sync"
type: combined
created: 2026-01-01T15:00:00.000Z
updated: 2026-01-01T15:30:00.000Z
attendees: []
---
## Note

(AI summary, exactly as Granola renders it)

## Transcript

You: ...

Participant: ...
```

The script never adds tags or a `tags:` line. If you type a `#tag` at the top of a note in Granola it is kept as is, unless you set `GRANOLA2OBSIDIAN_STRIP_LEADING_TAG=1`.

### What it will and will not touch

| Situation | Behaviour |
|---|---|
| Note with that `granola_id` already existed before the first run | Never rewritten |
| Meeting has no note in the vault | Created |
| Note created by this script, later changed in Granola | Overwritten with the new version |
| Note moved to another folder inside the vault | Still recognised (whole vault is scanned for `granola_id`), not duplicated |
| Note created by this script, then deleted from the vault | Not recreated |
| Meeting has no AI summary yet | Skipped, picked up on a later run |
| Vault folder missing (drive not mounted) | Run fails safely, nothing is written |

State lives in `~/.granola2obsidian_state.json`, outside the vault, so it does not sync between machines. If your vault is shared across computers, install this on one of them only.

## Requirements

- macOS with `/usr/bin/python3` (ships with the Xcode Command Line Tools). Standard library only, nothing to pip install.
- Node.js, for granola-cli.
- Optional: [Raycast](https://raycast.com), for the extension in `raycast/`.
- A Granola account.

## Setup

```sh
# 1. Install the CLI and sign in (opens a browser)
npm install -g granola-cli
granola auth login
granola auth status          # should print "Authenticated"

# 2. Configure
cp .env.example .env         # then set GRANOLA2OBSIDIAN_VAULT_DIR

# 3. Preview, then run once by hand
/usr/bin/python3 granola2obsidian.py --dry-run
/usr/bin/python3 granola2obsidian.py

# 4. Schedule it (every 20 minutes)
./install.sh
```

`./install.sh 600` uses a different interval in seconds. `./uninstall.sh` removes the schedule and leaves notes, state and logs alone.

If you move this folder, run `./install.sh` again.

## Usage

```sh
/usr/bin/python3 granola2obsidian.py              # real run
/usr/bin/python3 granola2obsidian.py --dry-run    # writes nothing, prints the plan
/usr/bin/python3 granola2obsidian.py --history    # last 15 runs
/usr/bin/python3 granola2obsidian.py --history 50
```

Only one run happens at a time: a manual run that overlaps a scheduled one exits immediately.

In a terminal the script prints what it does. When it is not attached to a terminal (launchd, pipes) it prints only errors. Force either with `-v` or `-q`.

## Configuration

Set these in `.env` (gitignored) or as environment variables. Environment variables win.

| Variable | Default | Meaning |
|---|---|---|
| `GRANOLA2OBSIDIAN_VAULT_DIR` | required | Vault root |
| `GRANOLA2OBSIDIAN_NOTES_FOLDER` | `Meetings` | Subfolder for new notes. Must exist. |
| `GRANOLA2OBSIDIAN_STRIP_LEADING_TAG` | `0` | `1` drops a leading `#tag` line from the summary |
| `GRANOLA_BIN` | auto | Path to `granola`. Auto-detected from `PATH`, then the newest nvm Node that has it, then Homebrew. |
| `GRANOLA2OBSIDIAN_STATE_FILE` | `~/.granola2obsidian_state.json` | State file |
| `GRANOLA2OBSIDIAN_LOG_DIR` | `./logs` | Run history and error log |
| `GRANOLA2OBSIDIAN_SKIP_DIRS` | `Assets,Templates` | Vault folders not scanned for existing notes |
| `GRANOLA2OBSIDIAN_NOTIFY` | `1` | macOS notification when runs fail |

## Logs and failures

Everything is in `logs/` (gitignored):

| File | Content |
|---|---|
| `history.jsonl` | One JSON line per run: time, status, counts, duration, titles created or updated, error message |
| `errors.log` | Failed runs only, with tracebacks for unexpected errors |
| `launchd.out.log`, `launchd.err.log` | Raw output of scheduled runs |

Statuses: `ok`, `partial` (some meetings failed, retried next run), `error`, `auth_error`.

You get a macOS notification:

- as soon as sign-in is lost (once, not every run)
- on the third failed run in a row for anything else, so a network blip or a drive that mounts slowly after login stays quiet

### Raycast extension (optional)

The sync does not need Raycast. Everything above works with the script and launchd alone, and you can ignore the `raycast/` folder entirely. It is only a nicer way to look at the history and trigger a run.

`raycast/` holds a small local Raycast extension with three commands:

| Command | What it does |
|---|---|
| Granola Sync History | List of past runs with a detail pane. Shows runs with changes or failures by default; the dropdown switches to all runs. Enter opens a created note in Obsidian. `Cmd+R` syncs now. |
| Sync Granola with Obsidian | Runs the sync and lists the notes it created or updated; Enter opens one in Obsidian |
| Granola Sync Status | Menu bar item: last sync status, recent notes, Sync Now. Turns red when the last run failed. |

![Sync history in Raycast](docs/screenshots/history.png)

![Running a sync from Raycast](docs/screenshots/sync.png)

<img src="docs/screenshots/menu-bar.png" width="260" alt="Menu bar item">

Install it once (needs Node 22.22 or newer and Raycast running):

```sh
cd raycast
npm install
npm run dev      # imports the extension into Raycast; stop it with Ctrl+C, the extension stays
```

The extension finds `granola2obsidian.py` by itself, from the launchd agent that `./install.sh` created. If you did not install the schedule, set the path in the extension preferences. To show the menu bar item, run "Granola Sync Status" once.

The extension only calls the script (`--history N --json` and a normal run), so all logic stays in Python.

### When sign-in is lost

The CLI refreshes its own session, so normal token expiry needs nothing from you. If the session is revoked, a browser sign-in is required and cannot be automated. You get a notification, runs are recorded as `auth_error`, and the fix is:

```sh
granola auth login
```

The next scheduled run picks up where it left off.

## Limitations

- It relies on Granola's internal API through an unofficial CLI. A change on Granola's side can break it until the CLI is updated.
- Edits you make in Obsidian to a note created by this script are overwritten if the same meeting later changes in Granola.
- `attendees` is always empty.
- macOS only (launchd, Keychain, notifications).

## Disclaimer

This is an independent project. It is not affiliated with, endorsed by or supported by Granola or Obsidian.

## Security

- No credentials are stored in this repo or read by the script. The session lives in the macOS Keychain, owned by granola-cli.
- `.env` and `logs/` are gitignored. They hold your vault path and meeting titles.
- The script only makes network calls through granola-cli, to Granola.

## License

[MIT](LICENSE)
