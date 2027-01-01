// Agent Formations' agents panel: a live picture of the active formation run beside the chat,
// and a one-line band above the prompt. It reads only the run files under .formations/ (and the
// git index, to skip a .formations folder git tracks) and sends nothing anywhere.
import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import { buildView, parseEvents } from './view.js'
import type { AgentRow, Details, PanelView } from './view.js'
import { stageSvg } from './stage.js'
import { BIG, agentLine, cardsSvg, idLines, listedOf, rowsFor, waitingLine } from './cards.js'

const PANE = 'formations-agents'
const TITLE = 'Agents'
// Said once per run in the terminal, where the panel stays closed unless asked for.
const TERMINAL_HINT = 'Agents panel: /formations:run panel (recommended) shows the formation and what each agent is doing.'
const MAX_READ = 4 * 1024 * 1024
const RUN_ID = /^[0-9]{8}-[0-9]{6}-[a-z0-9]+(?:-[a-z0-9]+)*$/

const view = atom({ plugin: 'formations', key: 'view' } as const, null, { shape: 'view-3' })
const lastRun = atom({ plugin: 'formations', key: 'lastRun' } as const, '')
const openedFor = atom({ plugin: 'formations', key: 'openedFor' } as const, '')
const now = atom({ plugin: 'formations', key: 'now' } as const, 0)
const project = atom({ plugin: 'formations', key: 'project' } as const, '')
const openAgents = atom({ plugin: 'formations', key: 'openAgents' } as const, [] as string[])

async function readText($: any, path: string): Promise<string | null> {
  try {
    const text = await $.fs.read(path)
    return typeof text === 'string' ? text : null
  } catch {
    return null
  }
}

// The whole events file, or its last 4 MiB when it has grown past that.
async function readEvents($: any, path: string): Promise<string> {
  try {
    const { size } = await $.fs.stat(path)
    if (size <= MAX_READ) return (await readText($, path)) ?? ''
    const tail = await $.fs.read(path, { offset: size - MAX_READ, length: MAX_READ })
    return typeof tail === 'string' ? tail.slice(tail.indexOf('\n') + 1) : ''
  } catch {
    return ''
  }
}

// Whether the panel is open and drawn. A pane opened unasked in a narrow window is listed but
// waits undrawn (isPlaced false).
async function isDrawn($: any): Promise<boolean> {
  const pane = (await $.ui.panes()).find((p: { id: string }) => p.id === PANE)
  return !!pane && pane.isPlaced !== false
}

async function toggle($: any): Promise<boolean> {
  // A pane listed but undrawn counts as closed: asking opens it.
  if (await isDrawn($)) {
    await $.ui.close({ id: PANE })
    return false
  }
  await $.ui.open({ id: PANE, title: TITLE })
  await refresh($).catch(() => {})
  $.ui.invalidate('ui.render')
  return true
}

async function statOf($: any, path: string): Promise<string> {
  try {
    const st = await $.fs.stat(path)
    return `${st.size}:${st.mtimeMs ?? ''}`
  } catch {
    return 'missing'
  }
}

// The folder separator a path uses: `\\` for a Windows path with no `/`, else `/`.
function sepOf(path: string): string {
  return path.includes('\\') && !path.includes('/') ? '\\' : '/'
}

// The folder whose .formations/active names a run: the session folder or the nearest one above it,
// as the plugin's own hooks look for it.
async function findActive($: any, cwd: string): Promise<{ root: string; dir: string; active: string } | null> {
  const sep = sepOf(cwd)
  let folder = cwd.endsWith(sep) ? cwd.replace(sep === '/' ? /\/+$/ : /\\+$/, '') : cwd
  for (;;) {
    const dir = folder + sep + '.formations'
    const active = ((await readText($, `${dir}${sep}active`)) ?? '').trim()
    if (RUN_ID.test(active)) return { root: folder, dir, active }
    const cut = folder.lastIndexOf(sep)
    if (cut < 0) return null
    folder = folder.slice(0, cut)
  }
}

// Whether git tracks the project's .formations folder (the plugin's own hooks then ignore its run),
// read from the git index; kept per index so it is read again only when the index changes.
let tracked = { key: '', value: false }
async function tracksFormations($: any, root: string): Promise<boolean> {
  const sep = sepOf(root)
  const dotGit = root + sep + '.git'
  const pointer = ((await readText($, dotGit)) ?? '').trim()  // a worktree's .git file: "gitdir: <path>"
  let gitDir = dotGit
  if (pointer.startsWith('gitdir:')) {
    const to = pointer.slice(7).trim()
    gitDir = to.startsWith('/') || /^[A-Za-z]:/.test(to) ? to : root + sep + to
  }
  const index = gitDir + sepOf(gitDir) + 'index'
  const key = index + '|' + (await statOf($, index))
  if (key === tracked.key) return tracked.value
  let value = false
  try {
    const { size } = await $.fs.stat(index)
    // A tracked file's entry is `.formations/<name>`; git's untracked cache can also hold the bare folder
    // name `.formations/` followed by a NUL, which must not count as tracked.
    if (size <= MAX_READ) value = /\.formations\/[^\u0000]/.test((await readText($, index)) ?? '')
  } catch {}
  tracked = { key, value }
  return value
}

// What the run files looked like at the last rebuild; the module starts over on reload, so it rebuilds once.
let seen = ''
let seenDir = ''

// The folders a run may live in: the session's project root, its current folder, and the folder
// session.start gave. The desktop app can start the session somewhere else first, so no single
// answer is trusted for good; each is looked in, every time, and the first that names a run wins.
async function sessionDirs($: any): Promise<string[]> {
  const dirs: string[] = []
  const add = (d: unknown) => { if (typeof d === 'string' && d && !dirs.includes(d)) dirs.push(d) }
  try { add(await $.session.root()) } catch {}
  try { add(await $.session.cwd()) } catch {}
  add(await read($, project))
  return dirs
}

async function findAnyActive($: any): Promise<{ root: string; dir: string; active: string } | null | undefined> {
  const dirs = await sessionDirs($)
  if (!dirs.length) return undefined
  for (const d of dirs) {
    const found = await findActive($, d)
    if (found) {
      if ((await read($, project)) !== found.root) await update($, project, () => found.root)
      return found
    }
  }
  return null
}

// Open the panel by itself unless the session is drawn in a terminal. The desktop app reports no
// surface at all until its client attaches, so an empty list counts as the app, not the terminal.
async function inApp($: any): Promise<boolean> {
  try {
    return !(await $.session.surfaces()).includes('terminal')
  } catch {
    return false
  }
}

// First words of /formations:run that don't start a run; any other word names a formation.
const NOT_A_RUN = new Set(['', 'off', 'plan', 'mode', 'new', 'view', 'panel', 'blame', 'export', 'records',
  'statusline', 'lessons', 'approve', 'reject'])

function startsRun(first: string): boolean {
  return !NOT_A_RUN.has(first) && !first.startsWith('-')
}

// The desktop app can keep showing an open pane's old drawing after the run moves on. When what
// the panel shows changes in a way that matters (a run starts or ends, a round, an agent's state),
// closing and reopening the drawn pane makes it draw the new picture. Never in the terminal.
let painted = ''

function shapeOf(v: PanelView): string {
  return JSON.stringify([v.runId, v.isLive, v.pill, v.round?.now, (v.agents ?? []).map(a => `${a.id}:${a.state}:${a.toolId}:${a.isGuess ? 1 : 0}`)])
}

async function repaintOnChange($: any, v: PanelView): Promise<void> {
  const shape = shapeOf(v)
  if (shape === painted) return
  painted = shape
  if (!(await inApp($)) || !(await isDrawn($))) return
  await $.ui.close({ id: PANE })
  await $.ui.open({ id: PANE, title: TITLE })
}

async function refresh($: any): Promise<void> {
  const found = await findAnyActive($)
  if (found === undefined) return
  if (found && (await tracksFormations($, found.root))) {
    if ((await read($, view)) !== null) await update($, view, () => null)
    seenDir = ''
    return
  }
  let dir = found?.dir ?? seenDir
  const active = found?.active ?? ''
  let rid = active
  if (rid) await update($, lastRun, () => rid)
  else rid = await read($, lastRun)
  if (!RUN_ID.test(rid) || !dir) {
    if ((await read($, view)) !== null) await update($, view, () => null)
    return
  }
  const sep = sepOf(dir)
  const runPath = [dir, 'runs', rid, 'run.json'].join(sep)
  const eventsPath = [dir, 'runs', rid, 'events.jsonl'].join(sep)
  const sig = [dir, rid, active, await statOf($, runPath), await statOf($, eventsPath)].join('|')
  if (sig === seen) return
  // Run files that can't be read (gone, too big, broken) show no run, never the last one as still working.
  const drop = async () => {
    seen = sig
    if ((await read($, view)) !== null) await update($, view, () => null)
  }
  const runText = await readText($, runPath)
  if (runText === null) return drop()
  let live: any
  try {
    live = JSON.parse(runText)
  } catch {
    return  // caught half-written: keep the last good view until the next change
  }
  if (!live || typeof live !== 'object' || live.id !== rid) return drop()
  // A run is live only while .formations/active still names it.
  if (rid !== active && live.state === 'active') live = { ...live, state: 'stopped' }
  let next: PanelView
  try {
    next = buildView(live, parseEvents(await readEvents($, eventsPath)))
  } catch {
    return drop()
  }
  seen = sig
  seenDir = dir
  const old = await read($, view)
  if (JSON.stringify(old) !== JSON.stringify(next)) {
    await update($, view, () => next)
    $.ui.invalidate('ui.render')  // an open pane draws the new run at once, not on the next click
  }
  await repaintOnChange($, next).catch(() => {})
  // In the desktop app the panel opens by itself once per run; in the terminal progress shows in the
  // chat, and `/formations:run panel` or the band's button opens it.
  if (next.isLive && (await read($, openedFor)) !== next.runId) {
    await update($, openedFor, () => next.runId)
    if (await inApp($)) {
      // Already drawn (opened by the command that started the run): leave it be.
      if (!(await isDrawn($))) await $.ui.open({ id: PANE, title: TITLE })
    } else await $.ui.toast(TERMINAL_HINT)
  }
}

// The terminal's marks, in the person's own theme colors.
type Mark = { glyph: string; color?: string }
const MARKS: Record<'working' | 'waiting' | 'done' | 'failed' | 'stopped', Mark> = {
  working: { glyph: '●', color: 'suggestion' },
  waiting: { glyph: '○' },
  done: { glyph: '✓', color: 'success' },
  failed: { glyph: '✗', color: 'error' },
  stopped: { glyph: '■' },
}
const CHECK_MARKS: Record<'ok' | 'bad' | 'warn' | 'plain', Mark> = {
  ok: { glyph: '✓', color: 'success' },
  bad: { glyph: '✗', color: 'error' },
  warn: { glyph: '!', color: 'warning' },
  plain: { glyph: '○' },
}

function ago(ts: number, nowSeconds: number): string {
  if (!ts || !nowSeconds) return ''
  const s = Math.max(0, Math.round(nowSeconds - ts))
  return s < 60 ? 'just now' : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`
}

// What opens under an agent: its IDs, its task, its latest steps (newest first) and the files it changed.
function detailsBox(ui: any, a: AgentRow, d: Details | undefined, nowSeconds: number) {
  const { Box, Text } = ui
  const steps = d ? [...d.steps].reverse() : []
  return (
    <Box flexDirection="column" paddingLeft={2} paddingBottom={1} gap={1}>
      <Box flexDirection="column">
        <Text bold>ID</Text>
        {idLines(a).map((line, k) => <Text key={'id' + k} wrap="truncate-start">{line}</Text>)}
      </Box>
      <Box flexDirection="column">
        <Text bold>Task</Text>
        <Text>{d?.task || 'No task recorded'}</Text>
      </Box>
      <Box flexDirection="column">
        <Text bold>Recent steps</Text>
        {steps.length === 0 && <Text dimColor>No steps yet</Text>}
        {steps.map((st, k) => (
          <Text key={'step' + k} color={st.failed ? 'error' : undefined} wrap="truncate-end">
            {(st.failed ? '✗ ' : '· ') + st.text + (st.failed ? ' (failed)' : '')}
            <Text dimColor>{ago(st.ts, nowSeconds) ? '  ' + ago(st.ts, nowSeconds) : ''}</Text>
          </Text>
        ))}
      </Box>
      <Box flexDirection="column">
        <Text bold>Files changed</Text>
        {d && d.files.length ? (
          d.files.map((f, k) => <Text key={'file' + k} wrap="truncate-middle">{f}</Text>)
        ) : (
          <Text dimColor>No files changed yet</Text>
        )}
      </Box>
    </Box>
  )
}

// Times are to the minute: the pane then changes only when the run does or a minute turns, so its
// drawings hold still while the person scrolls.
const MINUTE = 60_000
function elapsed(fromSeconds: number, nowMs: number): string {
  if (!fromSeconds || !nowMs) return ''
  const m = Math.floor(Math.max(0, nowMs / 1000 - fromSeconds) / 60)
  if (m < 1) return 'under 1m'
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    if (typeof e.cwd === 'string' && e.cwd) await update($, project, () => e.cwd)
    $.clock.every(1000, async () => {
      await refresh($).catch(() => {})
      const v = await read($, view)
      if (v?.isLive) {
        const t = Math.floor((await $.clock.now()) / MINUTE) * MINUTE
        if ((await read($, now)) !== t) await update($, now, () => t)
      }
    })
    refresh($).catch(() => {})
    return started
  })

  on('agent.spawn', async ($, e, next) => {
    const result = await next(e)
    refresh($).catch(() => {})
    return result
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    refresh($).catch(() => {})
    return result
  })

  on('command.run', { command: 'formations:run' }, async ($, e, next) => {
    const args = (e.args ?? '').trim().toLowerCase()
    if (args !== 'panel') {
      const first = args.split(/\s+/)[0] ?? ''
      // The desktop app draws a pane opened from a command at any width, but one opened by the clock
      // only in a wide window. So a command that starts a run opens the panel here; the clock's open
      // in refresh() stays as the fallback for runs the model starts on its own.
      if (startsRun(first) && (await inApp($))) await $.ui.open({ id: PANE, title: TITLE }).catch(() => {})
      return next(e)
    }
    try {
      return { text: (await toggle($)) ? 'Agents panel opened.' : 'Agents panel closed.' }
    } catch {
      return { text: "The agents panel couldn't open here. Run /formations:run view for the replay page." }
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const { Box, Button, Text } = ui
    const v = await read($, view)
    if (!v) {
      const where = (await sessionDirs($))[0] ?? ''
      return (
        <Box flexDirection="column">
          <Text dimColor>No formation running</Text>
          <Text dimColor>Start one with /formations:run</Text>
          {where ? <Text dimColor wrap="truncate-start">{'Looking in ' + where}</Text> : null}
        </Box>
      )
    }
    const time = elapsed(v.startedTs, (await read($, now)) || Math.floor((await $.clock.now()) / MINUTE) * MINUTE)
    const open = new Set(await read($, openAgents))
    const toggleAgent = (id: string) => () =>
      update($, openAgents, ids => (ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id]))
    const nowSeconds = ((await read($, now)) || Math.floor((await $.clock.now()) / MINUTE) * MINUTE) / 1000
    const details = (a: AgentRow) => detailsBox(ui, a, v.details?.[a.id], nowSeconds)
    // The drawings are made about as wide as the pane and say their height, so the pane knows how far it
    // scrolls; no width is fixed, so in a narrower pane the app scales them down rather than cut them off.
    const W = Math.max(240, Math.min(560, ((e.props as any).bodyColumns || 48) * 8))
    if (e.surface === 'desktop' && 'Svg' in ui) {
      const Svg = (ui as any).Svg
      const parts = cardsSvg(v, W, time, [...open], nowSeconds)
      if ((e.props as any).placement === 'widget') {
        return <Svg key="header" source={parts.header.source} alt={parts.header.alt} height={parts.header.height} />
      }
      const stage = stageSvg(v, W)
      return (
        <Box flexDirection="column" gap={1}>
          <Box key="header" height={rowsFor(parts.header.height)}>
            <Svg source={parts.header.source} alt={parts.header.alt} height={parts.header.height} />
          </Box>
          <Box key="stage" height={rowsFor(stage.height)}>
            <Svg source={stage.source} alt={stage.alt} height={stage.height} />
          </Box>
          <Box flexDirection="column">
            {parts.agents.map(card => (
              <Box key={'row:' + card.id} height={rowsFor(card.height)}>
                <Button key={'agent:' + card.id} plain label={card.alt.split('\n')[0]} onPress={toggleAgent(card.id)}>
                  <Svg source={card.source} alt={card.alt} height={card.height} />
                </Button>
              </Box>
            ))}
            {waitingLine(v) && <Text key="waiting" dimColor>{waitingLine(v)}</Text>}
          </Box>
          {parts.checks && (
            <Box key="checks" height={rowsFor(parts.checks.height)}>
              <Svg source={parts.checks.source} alt={parts.checks.alt} height={parts.checks.height} />
            </Box>
          )}
        </Box>
      )
    }
    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold wrap="truncate-end">{[v.formation, v.pill, time].filter(Boolean).join(' · ')}</Text>
          <Text dimColor wrap="truncate-end">{v.now}</Text>
        </Box>
        <Box flexDirection="column">
          {listedOf(v).map(a => {
            const line = agentLine(a)
            const mark: Mark = (MARKS as Record<string, Mark | undefined>)[a.state] ?? MARKS.waiting
            return (
              <Box key={'row:' + a.id} flexDirection="column">
                <Button key={'agent:' + a.id} plain label={`${a.name}: ${line.word}`} onPress={toggleAgent(a.id)}>
                  <Text color={mark.color} dimColor={!mark.color}>{mark.glyph} </Text>
                  <Text bold>{[a.name, [line.role, line.model].filter(Boolean).join(' · ')].filter(Boolean).join('  ')}</Text>
                  <Text dimColor>{'  ' + (line.detail ? `${line.word} · ${line.detail}` : line.word)}</Text>
                  <Text dimColor>{open.has(a.id) ? '  ▾' : '  ▸'}</Text>
                </Button>
                {listedOf(v).length <= BIG && !open.has(a.id) && a.fullId && (
                  <Text dimColor wrap="truncate-start">{'  ID ' + a.fullId}</Text>
                )}
                {open.has(a.id) && details(a)}
              </Box>
            )
          })}
          {waitingLine(v) && <Text key="waiting" dimColor>{waitingLine(v)}</Text>}
        </Box>
        {v.chips.length > 0 && (
          <Box flexDirection="column">
            <Text dimColor bold>Checks</Text>
            {v.chips.map((c, k) => {
              const mark: Mark = (CHECK_MARKS as Record<string, Mark | undefined>)[c.tone] ?? CHECK_MARKS.plain
              return (
                <Box key={'chip' + k} flexDirection="row" gap={1}>
                  <Text color={mark.color} dimColor={!mark.color}>{mark.glyph}</Text>
                  <Text wrap="wrap" dimColor={c.tone === 'plain'}>
                    {c.text}
                    <Text dimColor>{(c.sub ? ` (${c.sub})` : '') + (c.more ? ` ${c.more}` : '')}</Text>
                  </Text>
                </Box>
              )
            })}
          </Box>
        )}
      </Box>
    )
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const v = await read($, view)
    // Only while an agent is at work: a run nobody is working on (all finished, or between steps)
    // keeps its panel but not a band that says it is working.
    const busy = !!v && v.isLive && v.agents.some(a => a.state === 'working')
    if (!busy || (e.props as any).hasSurvey) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    // One line of words ("Swarm · 19 of 48 done · ..."), cut at the edge rather than wrapped, and a
    // button that says what it opens.
    return (
      <Box gap={1}>
        <Text wrap="truncate-end">{v.band.text}</Text>
        <Button key="agents" label="Agents panel" onPress={() => toggle($)} />
      </Box>
    )
  })
}
