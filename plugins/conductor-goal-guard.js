/**
 * Conductor OpenCode goal guard — async-aware autonomous continuation.
 *
 * OpenCode counterpart of the Antigravity Stop hook (`hooks/goal_guard.py`).
 * Watches turn-end events (`session.execution.succeeded` on OpenCode V2,
 * `session.idle` on V1/serve) and, only while `.conductor/goal.json` is
 * active, decides whether the primary session may stop:
 *
 * - A `delegate_task` / `watch_pull_request` wait is recorded in
 *   `.conductor/runs/` (`running`, `rework`, `reviewing`, `watching_ci`), so
 *   the session sleeps cleanly with 0 turns until T3 Code wakes it.
 * - A premature stop between phases, verification, review, or PR creation
 *   gets one synthetic continuation nudge naming the current Conductor state.
 * - `CONDUCTOR_STOP` lines, merges, hard-stop run states, user cancellation,
 *   and stall (no-files-changed) boundaries deactivate `.conductor/goal.json`.
 *
 * The guard is dormant unless `.conductor/goal.json` exists and is active,
 * so it never competes with standalone OpenCode's native `/goal` judge
 * (which never writes that file). The state schema and progress fingerprint
 * intentionally match `hooks/goal_guard.py` exactly, so a track can move
 * between the Antigravity hook and this plugin mid-run.
 *
 * Install (auto-discovered direct plugin file, no config entry needed):
 * - Global: copy this file to `~/.config/opencode/plugins/`
 *   (also serves the OpenCode provider inside T3 Code, which shares the
 *   standalone global config).
 * - Per-project: copy it into `<project>/.opencode/plugins/`.
 *
 * Intentionally dependency-free (no `@opencode/plugin` import) so direct
 * file plugins load everywhere the discovery rules apply and the pure
 * decision logic unit-tests under plain Node (`tests/test_goal_guard_opencode.mjs`).
 * The default export carries both shapes: V2 `setup(ctx)` and the legacy
 * V1 `server(input)` entrypoint (best-effort; V1 lacks text-turn events, so
 * marker/cancel detection is unavailable there).
 */

import { execFileSync } from "node:child_process"
import { createHash } from "node:crypto"
import fs from "node:fs"
import path from "node:path"

// Run statuses where an external async worker (delegate_task /
// watch_pull_request) owns execution and will reactively wake this thread.
export const ASYNC_WAIT_STATUSES = new Set(["running", "rework", "reviewing", "watching_ci"])

// Run statuses representing a hard stop boundary that must not auto-continue.
export const HARD_STOP_RUN_STATUSES = new Set(["failed", "blocked"])

export const DEFAULT_MAX_STALLED = 3

const STOP_LINE_RE = /\bCONDUCTOR_STOP\b(?:\s+reason=([^\s]+))?/
const MERGED_LINE_RE = /\bCONDUCTOR_PROGRESS\b[^\n]*\bgate=merged\b/
const COMPLETION_LINE_RE = /\bCONDUCTOR_PROGRESS\b[^\n]*\bgate=completion\b/
const GOAL_TERMINAL_RE = /<!--\s*GOAL_(?:COMPLETE|CANCELLED)\s*-->/
const USER_CANCEL_RE = /^\s*(?:stop|cancel|abort|halt|pause)\b/i
const SUBAGENT_BRIEF_RE = /\.conductor[/\\]runs[/\\][^\s]+(?:phase-[^\s]*brief|review-brief)/i

const NUDGE_PREFIX = "[conductor-goal-guard]"
const TRIGGER_TYPES = new Set(["session.execution.succeeded", "session.idle"])
const DEDUPE_MS = 3000

function nowIso() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00")
}

function readJson(filePath) {
  try {
    const data = JSON.parse(fs.readFileSync(filePath, "utf-8"))
    return data && typeof data === "object" && !Array.isArray(data) ? data : null
  } catch {
    return null
  }
}

function writeJsonAtomic(filePath, data) {
  try {
    fs.mkdirSync(path.dirname(filePath), { recursive: true })
    const tmp = filePath + ".tmp"
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + "\n", "utf-8")
    fs.renameSync(tmp, filePath)
  } catch {
    // State writes are best-effort; a failed write must never break the host session.
  }
}

function isFile(filePath) {
  try {
    return fs.statSync(filePath).isFile()
  } catch {
    return false
  }
}

/**
 * Walk upward from `start` like the Python hook: the nearest directory with
 * `.conductor/goal.json` wins; a nearer `.git` boundary wins over ancestors.
 * Returns `{ root, quality }` where quality is "goal" | "git" | "start".
 */
export function findRootForStart(start) {
  let cur
  try {
    cur = path.resolve(start)
  } catch {
    return null
  }
  for (;;) {
    if (isFile(path.join(cur, ".conductor", "goal.json"))) return { root: cur, quality: "goal" }
    if (fs.existsSync(path.join(cur, ".git"))) return { root: cur, quality: "git" }
    const parent = path.dirname(cur)
    if (parent === cur) return { root: path.resolve(start), quality: "start" }
    cur = parent
  }
}

export function findWorkspaceRoot(starts) {
  const found = []
  for (const start of starts ?? []) {
    if (!start || typeof start !== "string") continue
    const hit = findRootForStart(start)
    if (hit) found.push(hit)
  }
  if (found.some((f) => f.quality === "goal")) return found.find((f) => f.quality === "goal").root
  if (found.some((f) => f.quality === "git")) return found.find((f) => f.quality === "git").root
  return found.length ? found[0].root : null
}

function deactivateGoal(goalPath, goal, reason) {
  writeJsonAtomic(goalPath, { ...goal, active: false, stopped_reason: reason, updated_at: nowIso() })
}

export function inspectAssistantText(text) {
  const info = { stopReason: null, hasMerged: false, hasCompletion: false, hasGoalTerminal: false }
  if (!text) return info
  const m = text.match(STOP_LINE_RE)
  if (m) info.stopReason = m[1] || "conductor-stop"
  info.hasMerged = MERGED_LINE_RE.test(text)
  info.hasCompletion = COMPLETION_LINE_RE.test(text)
  info.hasGoalTerminal = GOAL_TERMINAL_RE.test(text)
  return info
}

export function parsePhaseCounts(planPath) {
  let text
  try {
    text = fs.readFileSync(planPath, "utf-8")
  } catch {
    return null
  }
  const sections = text.split(/^##\s+Phase\s+/gm)
  if (sections.length <= 1) return null
  let total = 0
  let verified = 0
  for (const sec of sections.slice(1)) {
    const header = (sec.split("\n")[0] ?? "").trim()
    if (/^R\d+\b/i.test(header)) continue
    total += 1
    if (/^\s*(?:-\s*)?\*\*Status:\*\*\s*verified\b/mi.test(sec)) verified += 1
  }
  return [verified, total]
}

export function iterTrackRunFiles(root, trackId) {
  const runsDir = path.join(root, ".conductor", "runs")
  const seen = new Set()
  const files = []
  const add = (p) => {
    if (isFile(p) && !seen.has(p)) {
      seen.add(p)
      files.push(p)
    }
  }
  add(path.join(runsDir, `${trackId}.json`))
  try {
    for (const name of fs.readdirSync(runsDir).sort()) {
      if (name.startsWith(`${trackId}-`) && name.endsWith(".json")) add(path.join(runsDir, name))
    }
  } catch {}
  try {
    const subDir = path.join(runsDir, trackId)
    for (const name of fs.readdirSync(subDir).sort()) {
      if (name.endsWith(".json")) add(path.join(subDir, name))
    }
  } catch {}
  return files
}

/** Byte-compatible with `hooks/goal_guard.py::_compute_progress_fingerprint`. */
export function computeFingerprint(root, trackId) {
  const hasher = createHash("sha256")
  try {
    const head = execFileSync("git", ["rev-parse", "HEAD"], {
      cwd: root,
      timeout: 2000,
      encoding: "utf-8",
      windowsHide: true,
      stdio: ["ignore", "pipe", "ignore"],
    }).trim()
    hasher.update(head)
  } catch {}
  const candidateFiles = [
    ...iterTrackRunFiles(root, trackId),
    path.join(root, "conductor", "tracks.md"),
    path.join(root, "conductor", "tracks", trackId, "plan.md"),
    path.join(root, "conductor", "tracks", trackId, "metadata.json"),
    path.join(root, "conductor", "tracks", trackId, "review.md"),
    path.join(root, "conductor", "tracks", trackId, "pr.md"),
    path.join(root, "conductor", "archive", trackId, "metadata.json"),
  ]
  for (const filePath of candidateFiles) {
    hasher.update(path.basename(filePath))
    try {
      hasher.update(createHash("sha256").update(fs.readFileSync(filePath)).digest())
    } catch {
      hasher.update("<missing>")
    }
  }
  return hasher.digest("hex").slice(0, 16)
}

export function checkActiveAsyncWait(root, trackId) {
  let hardStop = null
  for (const runPath of iterTrackRunFiles(root, trackId)) {
    const runData = readJson(runPath)
    if (!runData) continue
    const statuses = []
    const top = String(runData.status ?? "").trim().toLowerCase()
    if (top) statuses.push(top)
    for (const key of ["workers", "phases", "active_phases"]) {
      const entries = runData[key]
      if (Array.isArray(entries)) {
        for (const entry of entries) {
          if (entry && typeof entry === "object") {
            const st = String(entry.status ?? "").trim().toLowerCase()
            if (st) statuses.push(st)
          }
        }
      }
    }
    for (const st of statuses) {
      if (ASYNC_WAIT_STATUSES.has(st)) return [st, null]
      if (HARD_STOP_RUN_STATUSES.has(st) && hardStop === null) hardStop = st
    }
  }
  return [null, hardStop]
}

/**
 * Core decision. Returns `{}` to allow the stop, or
 * `{ decision: "continue", reason }` to nudge one more turn. Mirrors
 * `evaluate_stop` in `hooks/goal_guard.py`, minus the Antigravity
 * transcript/termination payload (mapped onto the input fields).
 */
export function evaluateStop({ starts, sessionID = "", assistantText = "", lastUserText = null, isSubagent = false } = {}) {
  // Never hijack a Conductor phase/review subagent.
  if (isSubagent) return {}

  const root = findWorkspaceRoot(starts)
  if (!root) return {}

  const goalPath = path.join(root, ".conductor", "goal.json")
  const goal = readJson(goalPath)
  if (!goal || goal.active !== true) return {}

  const trackId = String(goal.track ?? "").trim()
  if (!trackId) return {}

  // Respect session scoping so other threads in the same repo are untouched.
  const goalSessionId = String(goal.session_id ?? "").trim()
  if (goalSessionId && sessionID && goalSessionId !== sessionID) return {}

  // Respect explicit user cancellation in the latest user prompt.
  if (lastUserText && USER_CANCEL_RE.test(lastUserText)) {
    deactivateGoal(goalPath, goal, "user-cancelled")
    return {}
  }

  // Transcript boundaries (CONDUCTOR_STOP, merged, goal markers) from the
  // assistant text accumulated for the turn that just ended.
  const textInfo = inspectAssistantText(assistantText)
  if (textInfo.stopReason) {
    deactivateGoal(goalPath, goal, textInfo.stopReason)
    return {}
  }
  if (textInfo.hasMerged || textInfo.hasGoalTerminal) {
    deactivateGoal(goalPath, goal, "completed")
    return {}
  }

  // Async wait guard: sleep cleanly while delegate/CI work is running.
  const [waitStatus, hardStop] = checkActiveAsyncWait(root, trackId)
  if (waitStatus) return {}
  if (hardStop) {
    deactivateGoal(goalPath, goal, `run-${hardStop}`)
    return {}
  }

  // Already archived and complete without a pending PR merge prompt.
  const archiveMeta = readJson(path.join(root, "conductor", "archive", trackId, "metadata.json"))
  if (archiveMeta && archiveMeta.status === "complete") {
    if (archiveMeta.pr_url == null && textInfo.hasCompletion) {
      deactivateGoal(goalPath, goal, "archived-no-pr")
      return {}
    }
  }

  // Stall guard: avoid infinite loops when no Conductor state changes.
  let maxStalled = goal.max_stalled_continuations
  if (!Number.isInteger(maxStalled) || maxStalled < 1) maxStalled = DEFAULT_MAX_STALLED

  const fingerprint = computeFingerprint(root, trackId)
  const prevFingerprint = goal.last_progress_fingerprint
  let stalledCount = goal.stalled_continuations
  if (!Number.isInteger(stalledCount) || stalledCount < 0) stalledCount = 0

  let nextStalled
  if (fingerprint === prevFingerprint) {
    if (stalledCount >= maxStalled) {
      deactivateGoal(goalPath, goal, "stalled")
      return {}
    }
    nextStalled = stalledCount + 1
  } else {
    nextStalled = 1
  }

  const updatedGoal = { ...goal }
  if (sessionID && !goalSessionId) updatedGoal.session_id = sessionID
  updatedGoal.last_progress_fingerprint = fingerprint
  updatedGoal.stalled_continuations = nextStalled
  updatedGoal.updated_at = nowIso()
  writeJsonAtomic(goalPath, updatedGoal)

  const statusBits = []
  if (archiveMeta && archiveMeta.status === "complete") {
    statusBits.push(
      "track is archived; finish Section 8.5 (ask the merge question via the question tool and emit CONDUCTOR_STOP reason=awaiting-merge)",
    )
  } else {
    const planCounts = parsePhaseCounts(path.join(root, "conductor", "tracks", trackId, "plan.md"))
    if (planCounts) statusBits.push(`phases verified: ${planCounts[0]}/${planCounts[1]}`)
    const meta = readJson(path.join(root, "conductor", "tracks", trackId, "metadata.json"))
    if (meta && meta.review_verdict) statusBits.push(`review verdict: ${meta.review_verdict}`)
  }
  const stateSummary = statusBits.length ? ` (${statusBits.join("; ")})` : ""
  const reason =
    `Conductor autonomous goal is active for track '${trackId}'${stateSummary}. ` +
    "No subagent or CI watch is currently marked running in `.conductor/runs/`. " +
    "Continue autonomously to the next step per `conductor-implement` without asking to proceed. " +
    "If launching a delegate or CI watch, update `.conductor/runs/<track-id>.json` first so you can sleep cleanly; " +
    "if blocked or awaiting merge, emit `CONDUCTOR_STOP reason=<reason>`."
  return { decision: "continue", reason }
}

export function extractSessionID(event) {
  return (
    event?.data?.sessionID ??
    event?.properties?.sessionID ??
    event?.durable?.aggregateID ??
    event?.sessionID ??
    event?.properties?.sessionId ??
    ""
  )
}

export function extractParentID(info) {
  if (!info || typeof info !== "object") return null
  return info.parentID ?? info.parentId ?? info.parent_id ?? info.parent?.id ?? info.parentSessionID ?? null
}

/**
 * Stateful event adapter shared by the V2 and V1 entrypoints.
 * `getSessionInfo(sessionID)` and `synthetic(sessionID, text)` are host hooks.
 */
export function createGuard({ pluginDirectory, getSessionInfo, synthetic }) {
  const lastUserBySession = new Map()
  const assistantTextBySession = new Map()
  const sessionDirBySession = new Map()
  const subagentSessions = new Set()
  const lastEvalAtBySession = new Map()

  function prune(map) {
    if (map.size <= 500) return
    for (const key of map.keys()) {
      map.delete(key)
      if (map.size <= 250) break
    }
  }

  async function handleEvent(event) {
    if (!event || typeof event.type !== "string") return
    const sessionID = extractSessionID(event)
    if (sessionID && event.location?.directory) sessionDirBySession.set(sessionID, event.location.directory)

    if (event.type === "session.inbox.enqueued" && sessionID) {
      const text = event.data?.item?.payload?.text ?? ""
      if (!String(text).includes(NUDGE_PREFIX)) {
        if (event.data?.item?.type === "user" && typeof text === "string") {
          lastUserBySession.set(sessionID, text)
          assistantTextBySession.set(sessionID, "")
        }
        if (SUBAGENT_BRIEF_RE.test(String(text))) subagentSessions.add(sessionID)
      }
      prune(lastUserBySession)
      return
    }

    if (event.type === "session.text.ended" && sessionID) {
      const text = event.data?.text
      if (typeof text === "string") {
        assistantTextBySession.set(sessionID, (assistantTextBySession.get(sessionID) ?? "") + text)
      }
      prune(assistantTextBySession)
      return
    }

    if (!TRIGGER_TYPES.has(event.type) || !sessionID) return

    const now = Date.now()
    if (now - (lastEvalAtBySession.get(sessionID) ?? 0) < DEDUPE_MS) return
    lastEvalAtBySession.set(sessionID, now)
    prune(lastEvalAtBySession)

    let isSubagent = subagentSessions.has(sessionID)
    if (!isSubagent && getSessionInfo) {
      try {
        isSubagent = Boolean(extractParentID(await getSessionInfo(sessionID)))
      } catch {
        isSubagent = false
      }
    }
    if (isSubagent) subagentSessions.add(sessionID)

    const assistantText = assistantTextBySession.get(sessionID) ?? ""
    assistantTextBySession.set(sessionID, "")
    const starts = [sessionDirBySession.get(sessionID), pluginDirectory].filter(Boolean)

    const result = evaluateStop({
      starts,
      sessionID,
      assistantText,
      lastUserText: lastUserBySession.get(sessionID) ?? null,
      isSubagent,
    })
    if (result.decision === "continue") {
      try {
        await synthetic(sessionID, `${NUDGE_PREFIX} ${result.reason}`)
      } catch {
        // The host session ending is not an error condition for the guard.
      }
    }
  }

  return { handleEvent }
}

function v2Plugin() {
  return {
    id: "conductor.goal-guard",
    setup(ctx) {
      const guard = createGuard({
        pluginDirectory: ctx.location?.directory ?? "",
        getSessionInfo: async (sessionID) => {
          const info = await ctx.session.get({ sessionID })
          return info && typeof info === "object" && info.data && info.data.id ? info.data : info
        },
        synthetic: (sessionID, text) => ctx.session.synthetic({ sessionID, text }),
      })
      const controller = new AbortController()
      void (async () => {
        try {
          for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
            await guard.handleEvent(event)
          }
        } catch {
          // Subscription aborted at unload, or the event stream ended.
        }
      })()
      return () => controller.abort()
    },
  }
}

function v1Server() {
  return async (input) => {
    const client = input?.client
    const guard = createGuard({
      pluginDirectory: input?.directory || input?.worktree || "",
      getSessionInfo: async (sessionID) => {
        const res = await client.session.get({ path: { id: sessionID } })
        return res?.data ?? res
      },
      synthetic: (sessionID, text) =>
        client.session.prompt({ path: { id: sessionID }, body: { parts: [{ type: "text", text }] } }),
    })
    return {
      event: async ({ event }) => {
        await guard.handleEvent(event)
      },
    }
  }
}

const v2 = v2Plugin()
export default {
  ...v2,
  server: v1Server(),
}
