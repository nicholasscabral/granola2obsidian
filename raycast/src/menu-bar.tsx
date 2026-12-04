import { Color, Icon, launchCommand, LaunchType, MenuBarExtra, open } from "@raycast/api";
import { getHistorySync, History, isFailure, obsidianUrl, statusLabel, summarize, timeAgo } from "./lib";

const RECENT_NOTES = 8;
function load(): { history?: History; error?: string } {
  try {
    return { history: getHistorySync(300) };
  } catch (error) {
    return { error: error instanceof Error ? error.message : String(error) };
  }
}

export default function Command() {
  const { history, error } = load();
  const latest = history?.runs[0];
  const failing = Boolean(error) || (latest ? isFailure(latest) : false);

  const seen = new Set<string>();
  const recent = (history?.runs ?? [])
    .flatMap((run) => run.notes)
    .filter((note) => {
      if (!note.file || seen.has(note.id)) return false;
      seen.add(note.id);
      return true;
    })
    .slice(0, RECENT_NOTES);

  return (
    <MenuBarExtra
      icon={{ source: "menubar.png", tintColor: failing ? Color.Red : Color.PrimaryText }}
      tooltip={latest ? `Granola sync: ${summarize(latest)}, ${timeAgo(latest.ts)}` : "Granola sync"}
    >
      <MenuBarExtra.Section title="Last Sync">
        {error ? (
          <MenuBarExtra.Item
            icon={Icon.XMarkCircle}
            title="Could not read the sync history"
            subtitle={error.slice(0, 80)}
          />
        ) : latest ? (
          <MenuBarExtra.Item
            icon={failing ? Icon.XMarkCircle : Icon.CheckCircle}
            title={`${failing ? statusLabel(latest.status) : summarize(latest)} · ${timeAgo(latest.ts)}`}
            subtitle={failing ? latest.message.slice(0, 80) : undefined}
            onAction={() => launchCommand({ name: "history", type: LaunchType.UserInitiated })}
          />
        ) : (
          <MenuBarExtra.Item title="No runs recorded yet" />
        )}
      </MenuBarExtra.Section>
      {recent.length > 0 ? (
        <MenuBarExtra.Section title="Recent Notes">
          {recent.map((note) => (
            <MenuBarExtra.Item
              key={note.id}
              icon={Icon.Document}
              title={note.title}
              onAction={() => open(obsidianUrl(history?.vault ?? "", note.file))}
            />
          ))}
        </MenuBarExtra.Section>
      ) : null}
      <MenuBarExtra.Section>
        <MenuBarExtra.Item
          icon={Icon.ArrowClockwise}
          title="Sync Now"
          onAction={() => launchCommand({ name: "sync", type: LaunchType.UserInitiated })}
        />
        <MenuBarExtra.Item
          icon={Icon.List}
          title="Open History"
          onAction={() => launchCommand({ name: "history", type: LaunchType.UserInitiated })}
        />
      </MenuBarExtra.Section>
    </MenuBarExtra>
  );
}
