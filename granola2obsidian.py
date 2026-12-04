#!/usr/bin/env python3
"""
granola2obsidian.py  -  Local, automatic Granola to Obsidian sync.

  * granola-cli (magarcia, v0.2.1+) owns auth and token refresh. This script
    never touches a token; it only shells out to the `granola` binary.
  * Lists meetings as JSON, fetches the AI summary (Markdown) and transcript
    (text), and writes one note per meeting into the vault.
  * Incremental + idempotent. A state file outside the vault tracks
    granola_id -> origin/updated/path/hash. Notes that already existed in the
    vault are recorded as "seed" and never rewritten; only notes this script
    created may be updated later.
  * The whole vault is scanned for granola_id on every run, so notes that were
    moved to another folder are still recognised and never duplicated.

Usage:
  granola2obsidian.py              real run
  granola2obsidian.py --dry-run    write nothing, print the plan
  granola2obsidian.py --history N  show the last N runs (default 15)
  granola2obsidian.py --history N --json   same, as JSON (used by the Raycast extension)
  -v / --verbose               per-meeting log lines (default in a terminal)
  -q / --quiet                 only errors (default when not in a terminal)

Config comes from environment variables or a .env file next to this script
(see .env.example). Python standard library only.
"""

import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------------------
# Config: real environment wins over .env
# ----------------------------------------------------------------------------
def _load_env_file(path):
    values = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
                values[key.strip()] = val
    except FileNotFoundError:
        pass
    return values

_ENV_FILE = _load_env_file(os.path.join(HERE, ".env"))

def cfg(name, default=""):
    return os.environ.get(name) or _ENV_FILE.get(name) or default

def _path(value):
    return os.path.expanduser(value) if value else value

VAULT_DIR = _path(cfg("GRANOLA2OBSIDIAN_VAULT_DIR"))
NOTES_FOLDER = cfg("GRANOLA2OBSIDIAN_NOTES_FOLDER", "Meetings")
STRIP_LEADING_TAG = cfg("GRANOLA2OBSIDIAN_STRIP_LEADING_TAG", "0").lower() in ("1", "true", "yes")
STATE_FILE = _path(cfg("GRANOLA2OBSIDIAN_STATE_FILE", "~/.granola2obsidian_state.json"))
LOG_DIR = _path(cfg("GRANOLA2OBSIDIAN_LOG_DIR", os.path.join(HERE, "logs")))
NOTIFY = cfg("GRANOLA2OBSIDIAN_NOTIFY", "1").lower() in ("1", "true", "yes")
SKIP_DIRS = {d.strip() for d in cfg("GRANOLA2OBSIDIAN_SKIP_DIRS", "Assets,Templates").split(",") if d.strip()}

HISTORY_FILE = os.path.join(LOG_DIR, "history.jsonl")
ERROR_LOG = os.path.join(LOG_DIR, "errors.log")

FILENAME_PATTERN = "{date}_{title}"
LIST_LIMIT = 1000                 # `meeting list` has no paging, only --limit
CLI_TIMEOUT = 120
NOTIFY_AFTER_FAILURES = 3         # non-auth failures: notify on the 3rd in a row
PENDING_RECHECK_DAYS = 2          # summary-less meetings older than this are only
                                  # re-queried when Granola reports them as changed

VERBOSE = sys.stdout.isatty()

def log(msg=""):
    if VERBOSE:
        print(msg, flush=True)

# ----------------------------------------------------------------------------
# Locating granola-cli (no hardcoded node version)
# ----------------------------------------------------------------------------
class Fatal(Exception):
    """Run cannot continue. Recorded in history and the error log."""

class AuthError(Exception):
    pass

class CliError(Exception):
    pass

def _version_key(path):
    m = re.search(r"/v(\d+)\.(\d+)\.(\d+)/", path)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)

def find_granola():
    explicit = _path(cfg("GRANOLA_BIN"))
    if explicit:
        if os.path.exists(explicit):
            return explicit
        raise Fatal("GRANOLA_BIN does not exist: " + explicit)
    found = shutil.which("granola")
    if found:
        return found
    nvm = glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin/granola"))
    if nvm:
        return max(nvm, key=_version_key)      # newest node that has the CLI
    for cand in ("/opt/homebrew/bin/granola", "/usr/local/bin/granola",
                 os.path.expanduser("~/.volta/bin/granola")):
        if os.path.exists(cand):
            return cand
    raise Fatal("granola-cli not found. Install it (npm install -g granola-cli) "
                "or set GRANOLA_BIN.")

_GRANOLA = None

def _cli(*args):
    """Run granola-cli. Returns stdout, or None when the CLI reports
    'not found / no content' (exit 4). Raises AuthError on exit 2."""
    global _GRANOLA
    if _GRANOLA is None:
        _GRANOLA = find_granola()
    env = dict(os.environ)
    # The CLI's shebang is `env node`; node sits next to it under nvm.
    env["PATH"] = os.pathsep.join([os.path.dirname(_GRANOLA), "/opt/homebrew/bin",
                                   "/usr/local/bin", "/usr/bin", "/bin",
                                   env.get("PATH", "")])
    env["NO_COLOR"] = "1"
    env["GRANOLA_PAGER"] = "cat"
    try:
        p = subprocess.run([_GRANOLA] + list(args), env=env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise CliError("timeout: granola " + " ".join(args[:2]))
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace").strip()
    if p.returncode == 0:
        return out
    if p.returncode == 4:
        return None
    if p.returncode == 2 or "Not authenticated" in err:
        raise AuthError(err or "Not authenticated")
    raise CliError("granola %s exit=%d: %s"
                   % (" ".join(args[:2]), p.returncode, err[:300]))

def fetch_documents():
    out = _cli("meeting", "list", "-o", "json", "--limit", str(LIST_LIMIT))
    docs = json.loads(out) if out and out.strip() else []
    if len(docs) >= LIST_LIMIT:
        print("WARNING: list hit LIST_LIMIT=%d, raise it" % LIST_LIMIT,
              file=sys.stderr)
    return [d for d in docs if not d.get("deleted_at")]

def fetch_summary(doc_id):
    out = _cli("meeting", "enhanced", doc_id, "-o", "markdown")
    return (out or "").strip()

def fetch_transcript(doc_id):
    out = _cli("meeting", "transcript", doc_id)
    text = (out or "").strip()
    return "" if text == "No transcript available." else text

# ----------------------------------------------------------------------------
# Note building (must match the CSV-import skill format exactly)
# ----------------------------------------------------------------------------
LEADING_TAG_RE = re.compile(r"^\s*#([A-Za-z0-9_]+)\s*\n+")

def sanitize(t):
    s = t.replace("/", "_").replace("\\", "_").replace(":", "_")
    s = re.sub(r'[*?"<>|]', "", s)
    return re.sub(r"\s+", " ", s).strip()[:180]

def yaml_title(t):
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'

def build_note(doc, summary_md, transcript):
    created = doc.get("created_at", "") or ""
    updated = doc.get("updated_at", "") or created
    title = (doc.get("title") or "Untitled").strip()
    if STRIP_LEADING_TAG:
        summary_md = LEADING_TAG_RE.sub("", summary_md.lstrip(), count=1)
    fm = ["---", "granola_id: " + doc["id"].strip(),
          "title: " + yaml_title(title), "type: combined",
          "created: " + created, "updated: " + updated,
          "attendees: []", "---"]
    body = "\n".join(fm) + "\n## Note\n\n" + summary_md.rstrip() + "\n"
    if transcript:
        body += "\n\n## Transcript\n\n" + transcript.strip() + "\n"
    return body, title, created

# ----------------------------------------------------------------------------
# State + vault
# ----------------------------------------------------------------------------
def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            raise Fatal("State file is unreadable, refusing to guess: " + STATE_FILE)
    return {"ids": {}}   # granola_id -> {origin, updated, path, hash}

def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)

GID_RE = re.compile(r"^granola_id:\s*(\S+)", re.M)

def scan_vault():
    """granola_id -> path for every note in the whole vault."""
    found = {}
    for root, dirs, files in os.walk(VAULT_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in files:
            if not fn.endswith(".md"):
                continue
            p = os.path.join(root, fn)
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    head = f.read(600)
            except Exception:
                continue
            if head.startswith("---"):
                m = GID_RE.search(head)
                if m:
                    found.setdefault(m.group(1), p)
    return found

def _age_days(iso):
    try:
        then = datetime.strptime((iso or "")[:19], "%Y-%m-%dT%H:%M:%S")
        return (datetime.utcnow() - then).total_seconds() / 86400
    except ValueError:
        return 0

def digest(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()

# ----------------------------------------------------------------------------
# The sync itself
# ----------------------------------------------------------------------------
def run(dry):
    """Returns a result dict. Raises Fatal / AuthError when it cannot run."""
    if not VAULT_DIR:
        raise Fatal("GRANOLA2OBSIDIAN_VAULT_DIR is not set. Copy .env.example to .env.")
    folder_abs = os.path.join(VAULT_DIR, NOTES_FOLDER)
    if not os.path.isdir(folder_abs):
        # Never mkdir: a missing folder usually means the drive is not mounted,
        # and a blind run would treat every meeting as new.
        raise Fatal("Vault folder not found (drive not mounted?): " + folder_abs)

    state = load_state()
    ids = state["ids"]
    pending = state.setdefault("pending", {})   # granola_id -> updated_at seen without summary
    in_vault = scan_vault()

    # Any note already in the vault that we did not create is pre-existing and
    # left untouched forever.
    seeded = 0
    for gid, path in in_vault.items():
        if gid not in ids:
            ids[gid] = {"origin": "seed", "path": path}
            seeded += 1

    res = {"docs": 0, "created": 0, "updated": 0, "skipped": 0, "errors": 0,
           "created_titles": [], "updated_titles": [],
           "created_ids": [], "updated_ids": [], "message": ""}
    verb = "would " if dry else ""
    log("granola2obsidian%s" % (" (dry run, nothing is written)" if dry else ""))
    log("  vault notes with granola_id: %d%s"
        % (len(in_vault), (", newly recorded as pre-existing: %d" % seeded) if seeded else ""))

    docs = fetch_documents()
    res["docs"] = len(docs)
    log("  meetings in Granola: %d" % len(docs))

    reasons = {}
    def skip(why):
        res["skipped"] += 1
        reasons[why] = reasons.get(why, 0) + 1

    try:
        for doc in docs:
            gid = (doc.get("id") or "").strip()
            if not gid:
                continue
            label = "%s  %s" % ((doc.get("created_at") or "")[:10],
                                (doc.get("title") or "Untitled").strip())
            updated = doc.get("updated_at", "") or ""
            known = ids.get(gid)

            if known and known.get("origin") != "sync":
                skip("pre-existing, left untouched")
                continue
            if known:
                path = in_vault.get(gid)
                if not path:
                    skip("synced before, note no longer in vault")
                    continue
                known["path"] = path          # follow moves inside the vault
                if updated and updated <= (known.get("updated") or ""):
                    skip("unchanged")
                    continue

            if (not known and pending.get(gid) == updated
                    and _age_days(doc.get("created_at")) > PENDING_RECHECK_DAYS):
                skip("no summary, old meeting, not rechecked until it changes")
                continue

            try:
                summary_md = fetch_summary(gid)
                if not summary_md:
                    pending[gid] = updated
                    skip("no summary yet")
                    log("  - wait    %s  (no summary yet)" % label)
                    continue
                pending.pop(gid, None)
                transcript = fetch_transcript(gid)
            except CliError as e:
                res["errors"] += 1
                res["message"] = res["message"] or str(e)
                print("ERROR %s: %s" % (label, e), file=sys.stderr)
                continue

            content, title, created = build_note(doc, summary_md, transcript)
            h = digest(content)

            if known:
                if h == known.get("hash"):
                    known["updated"] = updated
                    skip("unchanged")
                    continue
                target = known["path"]
                res["updated"] += 1
                res["updated_titles"].append(title)
                res["updated_ids"].append(gid)
                log("  ~ %supdate  %s" % (verb, label))
            else:
                fname = FILENAME_PATTERN.format(date=created[:10],
                                                title=sanitize(title)) + ".md"
                target = os.path.join(folder_abs, fname)
                if os.path.exists(target):   # name clash, keep both
                    target = target[:-3] + "_" + gid[:8] + ".md"
                res["created"] += 1
                res["created_titles"].append(title)
                res["created_ids"].append(gid)
                log("  + %screate  %s%s" % (verb, label,
                                            "" if transcript else "  (no transcript)"))

            if not dry:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
                ids[gid] = {"origin": "sync", "updated": updated,
                            "path": target, "hash": h}
    finally:
        if not dry:
            save_state(state)

    for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
        log("  skipped %4d  %s" % (n, why))
    return res

# ----------------------------------------------------------------------------
# History, error log, notifications
# ----------------------------------------------------------------------------
def read_history(n):
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines[-n:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out

def append_history(entry):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    if os.path.getsize(HISTORY_FILE) > 1000000:     # keep it small
        with open(HISTORY_FILE, encoding="utf-8") as f:
            lines = f.readlines()[-3000:]
        with open(HISTORY_FILE + ".tmp", "w", encoding="utf-8") as f:
            f.writelines(lines)
        os.replace(HISTORY_FILE + ".tmp", HISTORY_FILE)

def append_error(entry, detail=""):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(ERROR_LOG, "a", encoding="utf-8") as f:
        f.write("[%s] %s: %s\n" % (entry["ts"], entry["status"], entry["message"]))
        if detail:
            f.write(detail.rstrip() + "\n")

def notify(title, message):
    if not NOTIFY or sys.platform != "darwin":
        return
    try:
        subprocess.run(
            ["/usr/bin/osascript",
             "-e", "on run argv",
             "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
             "-e", "end run", title, message[:200]],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        pass

def maybe_notify(entry, previous):
    """Auth failures: notify once, when they start. Other failures: notify once,
    on the Nth in a row, so a wifi blip or a slow drive mount stays quiet."""
    status = entry["status"]
    if status == "ok":
        return
    if status == "auth_error":
        if not previous or previous[-1].get("status") != "auth_error":
            notify("granola2obsidian: sign-in needed",
                   "Run `granola auth login` in a terminal.")
        return
    streak = 1
    for old in reversed(previous):
        if old.get("status") in ("ok", "auth_error"):
            break
        streak += 1
    if streak == NOTIFY_AFTER_FAILURES:
        notify("granola2obsidian is failing", entry["message"] or "See logs/errors.log")

def history_json(n):
    """History enriched with where each note lives now, for UIs. Notes are
    addressed by file name so they still open after being moved in the vault."""
    try:
        ids = load_state()["ids"]
    except Fatal:
        ids = {}
    runs = read_history(n)
    for r in runs:
        notes = []
        for action in ("created", "updated"):
            titles = r.get(action + "_titles", [])
            gids = r.get(action + "_ids", [])
            for i, title in enumerate(titles):
                gid = gids[i] if i < len(gids) else ""
                path = (ids.get(gid) or {}).get("path", "")
                notes.append({"action": action, "title": title, "id": gid,
                              "file": os.path.splitext(os.path.basename(path))[0]})
        r["notes"] = notes
    return {"vault": os.path.basename(VAULT_DIR.rstrip("/")) if VAULT_DIR else "",
            "log_dir": LOG_DIR, "runs": runs}

def print_history(n):
    rows = read_history(n)
    if not rows:
        print("No runs recorded yet (%s)" % HISTORY_FILE)
        return
    for r in rows:
        line = "%s  %-10s docs=%-4s created=%s updated=%s skipped=%s errors=%s  %ss" % (
            r.get("ts", "")[:19].replace("T", " "), r.get("status", "?"),
            r.get("docs", "-"), r.get("created", "-"), r.get("updated", "-"),
            r.get("skipped", "-"), r.get("errors", "-"), r.get("duration_s", "-"))
        print(line)
        for t in r.get("created_titles", []):
            print("      + " + t)
        for t in r.get("updated_titles", []):
            print("      ~ " + t)
        if r.get("status") != "ok" and r.get("message"):
            print("      ! " + r["message"])

def main():
    global VERBOSE
    args = sys.argv[1:]
    if "--history" in args:
        i = args.index("--history")
        n = int(args[i + 1]) if len(args) > i + 1 and args[i + 1].isdigit() else 15
        if "--json" in args:
            print(json.dumps(history_json(n), ensure_ascii=False))
        else:
            print_history(n)
        return 0
    dry = "--dry-run" in args
    if "-v" in args or "--verbose" in args:
        VERBOSE = True
    if "-q" in args or "--quiet" in args:
        VERBOSE = False
    unknown = [a for a in args if a not in ("--dry-run", "-v", "--verbose", "-q", "--quiet")]
    if unknown:
        print(__doc__.split("Usage:")[1].split("Config")[0].rstrip())
        return 64

    # One run at a time: a manual run overlapping a scheduled one could
    # otherwise write the same new note twice.
    lock = None
    if not dry:
        lock = open(STATE_FILE + ".lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("Another sync is already running, try again in a moment.",
                  file=sys.stderr)
            return 75

    t0 = time.time()
    entry = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"),
             "status": "ok", "docs": 0, "created": 0, "updated": 0,
             "skipped": 0, "errors": 0, "created_titles": [],
             "updated_titles": [], "created_ids": [], "updated_ids": [],
             "message": ""}
    detail = ""
    try:
        entry.update(run(dry))
        if entry["errors"]:
            entry["status"] = "partial"
    except AuthError as e:
        entry["status"] = "auth_error"
        entry["message"] = "%s. Run: granola auth login" % e
    except (Fatal, CliError) as e:
        entry["status"] = "error"
        entry["message"] = str(e)
    except Exception as e:                       # never die without a record
        entry["status"] = "error"
        entry["message"] = "%s: %s" % (type(e).__name__, e)
        detail = traceback.format_exc()
    entry["duration_s"] = round(time.time() - t0, 1)

    summary = "docs=%d created=%d updated=%d skipped=%d errors=%d (%ss)" % (
        entry["docs"], entry["created"], entry["updated"], entry["skipped"],
        entry["errors"], entry["duration_s"])
    if entry["status"] == "ok":
        log("Done%s: %s" % (" (dry run)" if dry else "", summary))
    else:
        print("FAILED [%s]: %s" % (entry["status"], entry["message"]), file=sys.stderr)
        if detail:
            print(detail, file=sys.stderr)

    if not dry:
        previous = read_history(NOTIFY_AFTER_FAILURES + 1)
        append_history(entry)
        if entry["status"] != "ok":
            append_error(entry, detail)
        maybe_notify(entry, previous)
    return {"ok": 0, "partial": 1, "error": 1, "auth_error": 2}[entry["status"]]

if __name__ == "__main__":
    sys.exit(main())
