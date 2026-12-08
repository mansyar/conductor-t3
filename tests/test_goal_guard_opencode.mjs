/**
 * Tests for plugins/conductor-goal-guard.js (Conductor OpenCode goal guard).
 * Run: node --test tests/test_goal_guard_opencode.mjs
 * Mirrors tests/test_goal_guard.py so both guards keep identical semantics.
 */

import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import test from "node:test"
import { fileURLToPath } from "node:url"

import plugin, { computeFingerprint, evaluateStop } from "../plugins/conductor-goal-guard.js"

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const TRACK_ID = "20261206-demo"

function makeRoot(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "conductor-goal-guard-"))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  return root
}

function setupTrack(root, { goalActive = true, goalExtra = {}, runStatus = "complete", verifiedPhases = 1, totalPhases = 2 } = {}) {
  const tdir = path.join(root, "conductor", "tracks", TRACK_ID)
  fs.mkdirSync(tdir, { recursive: true })
  const planLines = [`# Plan: ${TRACK_ID}\n`]
  for (let idx = 1; idx <= totalPhases; idx++) {
    const status = idx <= verifiedPhases ? "verified" : "pending"
    planLines.push(
      `## Phase ${idx}: Step ${idx}\n- **Goal:** Do step ${idx}\n- **Status:** ${status}\n\n- [${status === "verified" ? "x" : " "}] **P${idx}.T1: Task ${idx}** — covers: FR-1\n`,
    )
  }
  fs.writeFileSync(path.join(tdir, "plan.md"), planLines.join("\n"))
  fs.writeFileSync(path.join(tdir, "metadata.json"), JSON.stringify({ id: TRACK_ID, status: "in_progress" }))

  if (runStatus !== null) {
    const runsDir = path.join(root, ".conductor", "runs")
    fs.mkdirSync(runsDir, { recursive: true })
    fs.writeFileSync(
      path.join(runsDir, `${TRACK_ID}.json`),
      JSON.stringify({ track: TRACK_ID, phase: 1, status: runStatus, session_id: "task-123" }),
    )
  }

  const goalPath = path.join(root, ".conductor", "goal.json")
  fs.mkdirSync(path.dirname(goalPath), { recursive: true })
  fs.writeFileSync(goalPath, JSON.stringify({ track: TRACK_ID, active: goalActive, mode: "until-awaiting-merge", ...goalExtra }))
  return goalPath
}

function readGoal(goalPath) {
  return JSON.parse(fs.readFileSync(goalPath, "utf-8"))
}

function evaluate(root, extra = {}) {
  return evaluateStop({ starts: [root], sessionID: "ses-primary", ...extra })
}

test("plugin default export has V2 id/setup and legacy server()", () => {
  assert.equal(plugin.id, "conductor.goal-guard")
  assert.equal(typeof plugin.setup, "function")
  assert.equal(typeof plugin.server, "function")
})

test("no goal file allows stop", (t) => {
  const root = makeRoot(t)
  assert.deepEqual(evaluate(root), {})
})

test("inactive goal allows stop", (t) => {
  const root = makeRoot(t)
  setupTrack(root, { goalActive: false })
  assert.deepEqual(evaluate(root), {})
})

test("async delegate or CI watch sleeps cleanly and keeps goal active", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root, { runStatus: "running" })
  for (const status of ["running", "rework", "reviewing", "watching_ci"]) {
    fs.writeFileSync(
      path.join(root, ".conductor", "runs", `${TRACK_ID}.json`),
      JSON.stringify({ track: TRACK_ID, status }),
    )
    assert.deepEqual(evaluate(root), {}, `should sleep for run status=${status}`)
    assert.equal(readGoal(goalPath).active, true)
  }
})

test("parallel per-phase run files sleep until all siblings finish", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root, { verifiedPhases: 1, totalPhases: 3 })
  const runsDir = path.join(root, ".conductor", "runs")
  fs.writeFileSync(path.join(runsDir, `${TRACK_ID}-phase-2.json`), JSON.stringify({ phase: 2, status: "complete" }))
  fs.writeFileSync(path.join(runsDir, `${TRACK_ID}-phase-3.json`), JSON.stringify({ phase: 3, status: "running" }))
  assert.deepEqual(evaluate(root), {})
  assert.equal(readGoal(goalPath).active, true)

  fs.writeFileSync(path.join(runsDir, `${TRACK_ID}-phase-3.json`), JSON.stringify({ phase: 3, status: "complete" }))
  assert.equal(evaluate(root).decision, "continue")
})

test("hard stop run status deactivates goal", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root, { runStatus: "failed" })
  assert.deepEqual(evaluate(root), {})
  const saved = readGoal(goalPath)
  assert.equal(saved.active, false)
  assert.equal(saved.stopped_reason, "run-failed")
})

test("premature stop nudges, binds session, and does not hijack other sessions", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root, { verifiedPhases: 1, totalPhases: 3 })
  const res = evaluate(root)
  assert.equal(res.decision, "continue")
  assert.match(res.reason, /20261206-demo/)
  assert.match(res.reason, /phases verified: 1\/3/)
  const saved = readGoal(goalPath)
  assert.equal(saved.session_id, "ses-primary")
  assert.equal(saved.stalled_continuations, 1)

  assert.deepEqual(evaluate(root, { sessionID: "ses-other" }), {})
})

test("subagent turn is never hijacked", (t) => {
  const root = makeRoot(t)
  setupTrack(root)
  assert.deepEqual(evaluate(root, { isSubagent: true }), {})
})

test("CONDUCTOR_STOP in assistant text deactivates goal", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root)
  const res = evaluate(root, { assistantText: "PR is open.\nCONDUCTOR_STOP reason=awaiting-merge pr=https://example/1" })
  assert.deepEqual(res, {})
  const saved = readGoal(goalPath)
  assert.equal(saved.active, false)
  assert.equal(saved.stopped_reason, "awaiting-merge")
})

test("user cancel text deactivates goal", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root)
  assert.deepEqual(evaluate(root, { lastUserText: "stop the track run" }), {})
  const saved = readGoal(goalPath)
  assert.equal(saved.active, false)
  assert.equal(saved.stopped_reason, "user-cancelled")
})

test("stall breaker deactivates after max stalled continuations", (t) => {
  const root = makeRoot(t)
  const goalPath = setupTrack(root, { goalExtra: { max_stalled_continuations: 2 } })
  assert.equal(evaluate(root).decision, "continue")
  assert.equal(evaluate(root).decision, "continue")
  assert.deepEqual(evaluate(root), {})
  const saved = readGoal(goalPath)
  assert.equal(saved.active, false)
  assert.equal(saved.stopped_reason, "stalled")
})

test("fingerprint matches hooks/goal_guard.py", (t) => {
  const root = makeRoot(t)
  setupTrack(root)
  const jsFingerprint = computeFingerprint(root, TRACK_ID)
  const pyHook = path.join(REPO_ROOT, "hooks", "goal_guard.py")
  const script = [
    "import importlib.util, sys",
    "from pathlib import Path",
    `spec = importlib.util.spec_from_file_location("gg", sys.argv[1])`,
    "mod = importlib.util.module_from_spec(spec)",
    "spec.loader.exec_module(mod)",
    "print(mod._compute_progress_fingerprint(Path(sys.argv[2]), sys.argv[3]))",
  ].join("\n")
  let pyFingerprint = null
  for (const candidate of ["python", "python3", "py"]) {
    try {
      pyFingerprint = execFileSync(candidate, ["-c", script, pyHook, root, TRACK_ID], { encoding: "utf-8" }).trim()
      break
    } catch {
      pyFingerprint = null
    }
  }
  if (!pyFingerprint) {
    t.skip("no python interpreter available for fingerprint parity check")
    return
  }
  assert.equal(jsFingerprint, pyFingerprint)
})

test("V2 setup() nudges exactly once on execution.succeeded with a fake ctx", async (t) => {
  const root = makeRoot(t)
  setupTrack(root, { runStatus: "complete", verifiedPhases: 1, totalPhases: 2 })
  const sid = "ses-primary"
  const syntheticCalls = []
  const events = [
    {
      type: "session.inbox.enqueued",
      data: { sessionID: sid, item: { type: "user", payload: { text: "implement the track" } } },
      location: { directory: root },
    },
    { type: "session.text.ended", data: { sessionID: sid, text: "Phase 1 verified, summarizing." }, location: { directory: root } },
    { type: "session.execution.succeeded", data: { sessionID: sid } },
    { type: "session.idle", properties: { sessionID: sid } },
  ]
  const ctx = {
    location: { directory: root },
    event: {
      subscribe: async function* () {
        for (const event of events) yield event
      },
    },
    session: {
      get: async () => ({ id: sid, location: { directory: root } }),
      synthetic: async (args) => {
        syntheticCalls.push(args)
        return { id: "msg-1" }
      },
    },
  }
  const cleanup = plugin.setup(ctx)
  const deadline = Date.now() + 5000
  while (syntheticCalls.length === 0 && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 25))
  }
  cleanup()
  await new Promise((resolve) => setTimeout(resolve, 50))
  assert.equal(syntheticCalls.length, 1)
  assert.equal(syntheticCalls[0].sessionID, sid)
  assert.match(syntheticCalls[0].text, /^\[conductor-goal-guard\] /)
  assert.match(syntheticCalls[0].text, /20261206-demo/)
})
