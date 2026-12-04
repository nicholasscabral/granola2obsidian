import { Action, ActionPanel, Color, Icon, launchCommand, LaunchType, List, open } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import { getHistory, isFailure, obsidianUrl, runSync, statusLabel, summarize } from "./lib";

async function syncAndLoad() {
  const outcome = await runSync();
  const history = await getHistory(1);
  try {
    // Refresh the menu bar item if it is enabled.
    await launchCommand({ name: "menu-bar", type: LaunchType.Background });
  } catch {
    // Menu bar command not activated: nothing to refresh.
  }
  return { outcome, vault: history.vault };
}

export default function Command() {
  const { data, error, isLoading, revalidate } = usePromise(syncAndLoad);
  const run = data && !data.outcome.busy ? data.outcome.run : undefined;
  const failed = Boolean(error) || (run ? isFailure(run) : false);

  const actions = (
    <ActionPanel>
      <Action title="Sync Again" icon={Icon.ArrowClockwise} onAction={revalidate} />
      <Action
        title="Open History"
        icon={Icon.List}
        onAction={() => launchCommand({ name: "history", type: LaunchType.UserInitiated })}
      />
    </ActionPanel>
  );

  let empty = { icon: { source: Icon.CheckCircle, tintColor: Color.Green }, title: "", description: "" };
  if (isLoading) {
    empty = {
      icon: { source: Icon.ArrowClockwise, tintColor: Color.Blue },
      title: "Syncing Granola with Obsidian",
      description: "Checking Granola for new meetings",
    };
  } else if (error) {
    empty = {
      icon: { source: Icon.XMarkCircle, tintColor: Color.Red },
      title: "Could not run the sync",
      description: error.message,
    };
  } else if (data?.outcome.busy) {
    empty = {
      icon: { source: Icon.Clock, tintColor: Color.Orange },
      title: "A sync is already running",
      description: "Press Enter to try again in a moment",
    };
  } else if (run && isFailure(run)) {
    empty = {
      icon: { source: Icon.XMarkCircle, tintColor: Color.Red },
      title: statusLabel(run.status),
      description: run.message,
    };
  } else if (run) {
    empty = {
      icon: { source: Icon.CheckCircle, tintColor: Color.Green },
      title: "Up to date",
      description: `Nothing new. ${run.docs} meetings checked in ${run.duration_s}s.`,
    };
  }

  const notes = !isLoading && run && !failed ? run.notes : [];

  return (
    <List
      isLoading={isLoading}
      navigationTitle={isLoading ? "Syncing" : run ? summarize(run) : "Sync Granola with Obsidian"}
      searchBarPlaceholder="Filter synced notes"
      actions={actions}
    >
      <List.EmptyView icon={empty.icon} title={empty.title} description={empty.description} actions={actions} />
      {notes.length > 0 && run ? (
        <List.Section title={summarize(run)} subtitle={`${run.docs} meetings checked in ${run.duration_s}s`}>
          {notes.map((note) => (
            <List.Item
              key={note.id}
              icon={
                note.action === "created"
                  ? { source: Icon.PlusCircle, tintColor: Color.Green }
                  : { source: Icon.Pencil, tintColor: Color.Blue }
              }
              title={note.title}
              accessories={[{ text: note.action === "created" ? "Created" : "Updated" }]}
              actions={
                <ActionPanel>
                  {note.file ? (
                    <Action
                      title="Open in Obsidian"
                      icon={Icon.Document}
                      onAction={() => open(obsidianUrl(data?.vault ?? "", note.file))}
                    />
                  ) : null}
                  <Action title="Sync Again" icon={Icon.ArrowClockwise} onAction={revalidate} />
                  <Action
                    title="Open History"
                    icon={Icon.List}
                    onAction={() => launchCommand({ name: "history", type: LaunchType.UserInitiated })}
                  />
                </ActionPanel>
              }
            />
          ))}
        </List.Section>
      ) : null}
    </List>
  );
}
