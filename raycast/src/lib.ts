import { getPreferenceValues } from "@raycast/api";
import { execFile, execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export type Status = "ok" | "partial" | "error" | "auth_error";

export type Note = {
  action: "created" | "updated";
  title: string;
  id: string;
  /** File name without extension, empty when unknown. */
  file: string;
};

export type Run = {
  ts: string;
  status: Status;
  docs: number;
  created: number;
  updated: number;
  skipped: number;
  errors: number;
  message: string;
  duration_s: number;
  notes: Note[];
};

export type History = { vault: string; log_dir: string; runs: Run[] };

type Prefs = { scriptPath?: string; pythonPath?: string };

/**
 * The script path comes from the preference when set, otherwise from the
 * launchd agent that install.sh created, so there is nothing to configure.
 */
function findScript(): string {
  const { scriptPath } = getPreferenceValues<Prefs>();
  if (scriptPath) return scriptPath;
  const agents = join(homedir(), "Library", "LaunchAgents");
  if (existsSync(agents)) {
    for (const name of readdirSync(agents)) {
      if (!name.endsWith("granola2obsidian.plist")) continue;
      const match = readFileSync(join(agents, name), "utf8").match(/<string>([^<]*granola2obsidian\.py)<\/string>/);
      if (match && existsSync(match[1])) return match[1];
    }
  }
  throw new Error("granola2obsidian.py not found. Run ./install.sh, or set its path in the extension preferences.");
}

async function runScript(args: string[]) {
  const { pythonPath } = getPreferenceValues<Prefs>();
  return execFileAsync(pythonPath || "/usr/bin/python3", ["-B", findScript(), ...args], {
    maxBuffer: 16 * 1024 * 1024,
    timeout: 10 * 60 * 1000,
  });
}

/** Newest run first. */
export async function getHistory(limit: number): Promise<History> {
  const { stdout } = await runScript(["--history", String(limit), "--json"]);
  const history = JSON.parse(stdout) as History;
  history.runs.reverse();
  return history;
}

/**
 * Synchronous variant for the menu bar command. Raycast unloads a menu bar
 * command almost immediately, so the data has to be there on the first render.
 * Reading the history takes a few milliseconds.
 */
export function getHistorySync(limit: number): History {
  const { pythonPath } = getPreferenceValues<Prefs>();
  const stdout = execFileSync(
    pythonPath || "/usr/bin/python3",
    ["-B", findScript(), "--history", String(limit), "--json"],
    { encoding: "utf8", maxBuffer: 16 * 1024 * 1024, timeout: 15000 },
  );
  const history = JSON.parse(stdout) as History;
  history.runs.reverse();
  return history;
}

export type SyncOutcome = { busy: true } | { busy: false; run?: Run };

/** Runs a real sync. The script records the result itself, so we read it back. */
export async function runSync(): Promise<SyncOutcome> {
  try {
    await runScript(["-q"]);
  } catch (error) {
    // 75 = another run holds the lock. Other non-zero codes are failed runs,
    // already written to the history by the script.
    if ((error as { code?: number }).code === 75) return { busy: true };
  }
  const history = await getHistory(1);
  return { busy: false, run: history.runs[0] };
}

export function obsidianUrl(vault: string, file: string) {
  return `obsidian://open?vault=${encodeURIComponent(vault)}&file=${encodeURIComponent(file)}`;
}

export function isFailure(run: Run) {
  return run.status !== "ok";
}

export function hasChanges(run: Run) {
  return run.created > 0 || run.updated > 0;
}

export function statusLabel(status: Status) {
  return { ok: "OK", partial: "Partial", error: "Failed", auth_error: "Sign-in needed" }[status] ?? status;
}

export function summarize(run: Run) {
  if (run.status === "auth_error") return "Sign-in needed";
  if (run.status === "error") return "Failed";
  const parts: string[] = [];
  if (run.created) parts.push(`${run.created} created`);
  if (run.updated) parts.push(`${run.updated} updated`);
  if (run.errors) parts.push(`${run.errors} failed`);
  return parts.length ? parts.join(", ") : "Nothing new";
}

export function timeAgo(ts: string) {
  const seconds = Math.max(0, (Date.now() - new Date(ts).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}
