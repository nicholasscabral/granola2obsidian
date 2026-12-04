import { Action, ActionPanel, Color, Icon, List, open, showToast, Toast, Keyboard } from "@raycast/api";
import { useCachedPromise } from "@raycast/utils";
import { useState } from "react";
import { getHistory, hasChanges, isFailure, obsidianUrl, Run, runSync, statusLabel, summarize, timeAgo } from "./lib";

type Filter = "notable" | "all";

function runIcon(run: Run) {
  if (run.status === "auth_error") return { source: Icon.Key, tintColor: Color.Red };
  if (run.status === "error") return { source: Icon.XMarkCircle, tintColor: Color.Red };
  if (run.status === "partial") return { source: Icon.Warning, tintColor: Color.Orange };
  if (hasChanges(run)) return { source: Icon.PlusCircle, tintColor: Color.Green };
  return { source: Icon.CheckCircle, tintColor: Color.SecondaryText };
}

function dayLabel(ts: string) {
  return new Date(ts).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

function timeLabel(ts: string) {
  return new Date(ts).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

function detailMarkdown(run: Run) {
  const lines = [`## ${summarize(run)}`, ""];
  if (isFailure(run) && run.message) lines.push("```", run.message, "```", "");
  const created = run.notes.filter((note) => note.action === "created");
  const updated = run.notes.filter((note) => note.action === "updated");
  if (created.length) lines.push("### Created", ...created.map((note) => `- ${note.title}`), "");
  if (updated.length) lines.push("### Updated", ...updated.map((note) => `- ${note.title}`), "");
  return lines.join("\n");
}

export default function Command() {
  const [filter, setFilter] = useState<Filter>("notable");
  const { data, isLoading, revalidate } = useCachedPromise(getHistory, [500], { keepPreviousData: true });

  const runs = (data?.runs ?? []).filter((run) => filter === "all" || hasChanges(run) || isFailure(run));
  const days = new Map<string, Run[]>();
  for (const run of runs) {
    const day = dayLabel(run.ts);
    days.set(day, [...(days.get(day) ?? []), run]);
  }
  const latest = data?.runs[0];

  async function syncNow() {
    const toast = await showToast({ style: Toast.Style.Animated, title: "Syncing Granola with Obsidian" });
    try {
      const outcome = await runSync();
      if (outcome.busy) {
        toast.style = Toast.Style.Failure;
        toast.title = "A sync is already running";
      } else if (outcome.run && !isFailure(outcome.run)) {
        toast.style = Toast.Style.Success;
        toast.title = summarize(outcome.run);
      } else {
        toast.style = Toast.Style.Failure;
        toast.title = outcome.run ? summarize(outcome.run) : "Sync did not record a result";
        toast.message = outcome.run?.message;
      }
    } catch (error) {
      toast.style = Toast.Style.Failure;
      toast.title = "Could not run the sync";
      toast.message = error instanceof Error ? error.message : String(error);
    }
    revalidate();
  }

  return (
    <List
      isLoading={isLoading}
      isShowingDetail={runs.length > 0}
      navigationTitle={latest ? `Last sync ${timeAgo(latest.ts)}` : "Granola Sync History"}
      searchBarPlaceholder="Filter runs by note title or status"
      searchBarAccessory={
        <List.Dropdown tooltip="Runs to show" value={filter} onChange={(value) => setFilter(value as Filter)}>
          <List.Dropdown.Item title="Changes and Failures" value="notable" />
          <List.Dropdown.Item title="All Runs" value="all" />
        </List.Dropdown>
      }
    >
      <List.EmptyView
        icon={Icon.CheckCircle}
        title={data ? "No changes or failures yet" : "No runs recorded"}
        description={latest ? `Last sync ${timeAgo(latest.ts)}: ${summarize(latest)}` : undefined}
        actions={
          <ActionPanel>
            <Action title="Sync Now" icon={Icon.ArrowClockwise} onAction={syncNow} />
          </ActionPanel>
        }
      />
      {[...days.entries()].map(([day, dayRuns]) => (
        <List.Section key={day} title={day}>
          {dayRuns.map((run) => (
            <List.Item
              key={run.ts}
              icon={runIcon(run)}
              title={timeLabel(run.ts)}
              subtitle={summarize(run)}
              keywords={[statusLabel(run.status), ...run.notes.map((note) => note.title)]}
              detail={
                <List.Item.Detail
                  markdown={detailMarkdown(run)}
                  metadata={
                    <List.Item.Detail.Metadata>
                      <List.Item.Detail.Metadata.Label title="Status" text={statusLabel(run.status)} />
                      <List.Item.Detail.Metadata.Label title="When" text={new Date(run.ts).toLocaleString()} />
                      <List.Item.Detail.Metadata.Label title="Duration" text={`${run.duration_s}s`} />
                      <List.Item.Detail.Metadata.Separator />
                      <List.Item.Detail.Metadata.Label title="Meetings in Granola" text={String(run.docs)} />
                      <List.Item.Detail.Metadata.Label title="Created" text={String(run.created)} />
                      <List.Item.Detail.Metadata.Label title="Updated" text={String(run.updated)} />
                      <List.Item.Detail.Metadata.Label title="Skipped" text={String(run.skipped)} />
                      <List.Item.Detail.Metadata.Label title="Failed" text={String(run.errors)} />
                    </List.Item.Detail.Metadata>
                  }
                />
              }
              actions={
                <ActionPanel>
                  <ActionPanel.Section title="Notes">
                    {run.notes
                      .filter((note) => note.file)
                      .map((note) => (
                        <Action
                          key={note.id}
                          title={`Open ${note.title}`}
                          icon={Icon.Document}
                          onAction={() => open(obsidianUrl(data?.vault ?? "", note.file))}
                        />
                      ))}
                  </ActionPanel.Section>
                  <ActionPanel.Section>
                    <Action
                      title="Sync Now"
                      icon={Icon.ArrowClockwise}
                      shortcut={Keyboard.Shortcut.Common.Refresh}
                      onAction={syncNow}
                    />
                    {run.message ? (
                      <Action.CopyToClipboard
                        title="Copy Error"
                        content={run.message}
                        shortcut={Keyboard.Shortcut.Common.Copy}
                      />
                    ) : null}
                    {data?.log_dir ? (
                      <Action.ShowInFinder title="Show Logs in Finder" path={`${data.log_dir}/history.jsonl`} />
                    ) : null}
                  </ActionPanel.Section>
                </ActionPanel>
              }
            />
          ))}
        </List.Section>
      ))}
    </List>
  );
}
