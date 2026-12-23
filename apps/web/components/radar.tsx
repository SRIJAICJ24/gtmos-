"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { groupByDay, PERIODS } from "@/lib/radar";
import type { RadarBriefing, RadarEvent } from "@/lib/types";

function EventLine({ event }: { event: RadarEvent }) {
  return <article className="radar-event">
    <span className="radar-kind">{event.kind.replaceAll("_", " ").toLowerCase()}</span>
    <div>
      <Link href={`/accounts/${event.account_id}`}>{event.account_name}</Link>
      <p>{event.statement}</p>
      {event.passage !== event.statement && <small>{event.passage}</small>}
    </div>
    <a href={event.source_url} target="_blank" rel="noreferrer">Source ↗</a>
  </article>;
}

export function RadarView({ live, accountIds }: { live: boolean; accountIds: string[] }) {
  const [days, setDays] = useState<number>(30);
  const [loaded, setLoaded] = useState<{ days: number; briefing?: RadarBriefing; error?: string } | null>(null);
  const [notice, setNotice] = useState("");
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    let current = true;
    api.briefing(days).then(
      briefing => { if (current) setLoaded({ days, briefing }); },
      (reason: unknown) => { if (current) setLoaded({ days, error: reason instanceof Error ? reason.message : String(reason) }); },
    );
    return () => { current = false; };
  }, [days]);

  async function copy(markdown: string) {
    try {
      await navigator.clipboard.writeText(markdown);
      setNotice("Copied. Paste it into Slack, Notion or an email.");
    } catch {
      setNotice("Your browser blocked copying.");
    }
  }

  async function checkAll() {
    setChecking(true);
    const results = await Promise.allSettled(accountIds.map(id => api.researchAccount(id)));
    const queued = results.filter(item => item.status === "fulfilled").length;
    setNotice(`Checking ${queued} of ${accountIds.length} companies in the background. Reload in a minute.`);
    setChecking(false);
  }

  const briefing = loaded?.days === days ? loaded.briefing : undefined;
  const error = loaded?.days === days ? loaded.error : undefined;
  return <>
    <section className="page-intro">
      <div>
        <h2>What happened at your companies</h2>
        <p>Launches, funding, hiring and other dated events, read from what each company publishes itself.{live && " Each company is checked again every week while GoPilot is running."}</p>
      </div>
      <div className="top-actions">
        {live && <button className="secondary-button" disabled={checking || !accountIds.length} onClick={() => void checkAll()}>{checking ? "Queueing…" : "Check all now"}</button>}
        <button className="primary-button" disabled={!briefing} onClick={() => briefing && void copy(briefing.markdown)}>Copy briefing</button>
      </div>
    </section>
    <div className="radar-periods" role="group" aria-label="Period">
      {PERIODS.map(period => <button key={period.days} className={period.days === days ? "active" : ""} aria-pressed={period.days === days} onClick={() => setDays(period.days)}>{period.label}</button>)}
      <span role="status">{notice}</span>
    </div>
    {error && <section className="section-card"><h2>Could not load the radar</h2><p>{error}</p></section>}
    {!briefing && !error && <section className="section-card"><p>Reading the latest events…</p></section>}
    {briefing && <>
      <section className="section-card">
        <span className="eyebrow">Contact now</span>
        <h2>{briefing.contact_now.length ? `${briefing.contact_now.length} worth contacting` : "Nobody right now"}</h2>
        {briefing.contact_now.length === 0 && <p>No company has both a confirmed fit and an event in this period. That is a real answer, not an error.</p>}
        {briefing.contact_now.map(pick => <Link key={pick.account_id} className="radar-pick" href={`/accounts/${pick.account_id}`}>
          <span className="priority-pill">{pick.priority}</span>
          <div><strong>{pick.account_name}</strong><p>{pick.because.statement}</p></div>
          <b>Review draft →</b>
        </Link>)}
      </section>
      <section className="section-card">
        <span className="eyebrow">Timeline</span>
        <h2>{briefing.events.length} event{briefing.events.length === 1 ? "" : "s"} at {briefing.watched} watched compan{briefing.watched === 1 ? "y" : "ies"}</h2>
        {groupByDay(briefing.events).map(group => <div className="radar-day" key={group.day}>
          <h3>{group.label}</h3>
          <div>{group.events.map(event => <EventLine key={`${event.account_id}-${event.kind}-${event.statement}`} event={event} />)}</div>
        </div>)}
        {briefing.events.length === 0 && <p>No dated events in this period. Try a longer one.</p>}
        {briefing.more_events > 0 && <p>{briefing.more_events} older events are not shown.</p>}
        <p className="radar-foot">{briefing.quiet} quiet.
          {briefing.needs_identity_review.length > 0 && ` Confirm the right company: ${briefing.needs_identity_review.join(", ")}.`}
          {briefing.not_researched.length > 0 && ` Not researched yet: ${briefing.not_researched.length}.`}
        </p>
      </section>
    </>}
  </>;
}
