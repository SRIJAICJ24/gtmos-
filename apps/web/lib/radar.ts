import type { RadarEvent } from "./types";

export const PERIODS = [
  { days: 7, label: "This week" },
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
] as const;

export interface RadarDay { day: string; label: string; events: RadarEvent[] }

/** Events arrive newest first; keep that order within and between days. */
export function groupByDay(events: RadarEvent[]): RadarDay[] {
  const days = new Map<string, RadarDay>();
  for (const event of events) {
    // The published date, not the viewer's: "22 Dec" at the source is 22 Dec here.
    const day = event.happened_at.slice(0, 10);
    const group = days.get(day);
    if (group) group.events.push(event);
    else days.set(day, {
      day,
      label: new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }),
      events: [event],
    });
  }
  return [...days.values()];
}
