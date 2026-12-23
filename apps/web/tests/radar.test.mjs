import assert from "node:assert/strict";
import test from "node:test";

import { groupByDay } from "../lib/radar.ts";

const event = (happened_at, statement) => ({ account_id: "a", account_name: "A", kind: "FUNDING", statement, happened_at, source_url: "https://a.com", passage: statement });

test("events are grouped by published day, newest first", () => {
  const groups = groupByDay([
    event("2026-12-22T23:30:00Z", "late"),
    event("2026-12-22T01:00:00Z", "early"),
    event("2026-12-20T10:00:00Z", "older"),
  ]);
  assert.deepEqual(groups.map(item => item.label), ["22 Dec", "20 Dec"]);
  assert.deepEqual(groups[0].events.map(item => item.statement), ["late", "early"]);
});

test("no events means no days", () => assert.deepEqual(groupByDay([]), []));
