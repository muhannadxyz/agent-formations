import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

const PANE = {
  plugin: 'formations',
  component: 'Pane',
  requestId: 'formations-agents',
  props: {
    title: 'Agents',
    isFocused: false,
    bodyColumns: 48,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const
const BAND = {
  plugin: 'formations',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 3, bodyColumns: 80,
    scroll: { offset: 0, bodyRows: 3 }, view: {},
  },
} as const
const CMD = { origin: { kind: 'person' }, presentation: { layout: 'main', columns: 80 } } as any

const RID = '20261213-090000-critic-pair'
const OTHER = '20261213-091500-critic-pair'

function run(id: string, state = 'active') {
  return JSON.stringify({
    id, formation: 'critic-pair', engine: 'loop', state, round: 1, round_cap: 3, started_ts: 1000,
    branch: 'formation/' + id, task: 'add median()',
    agents: [
      { id: 'builder', role: 'builder', kind: 'builder', name: 'Ash', model: 'inherit', effort: null, state: 'done' },
      { id: 'critic', role: 'critic', kind: 'critic', name: 'Bo', model: 'fable', effort: 'high', state: 'working' },
    ],
    wiring: [{ from: 'builder', to: 'critic', carries: 'change' }, { from: 'critic', to: 'builder', carries: 'proven findings' }],
  })
}
const EVENTS = [
  { i: 0, kind: 'start', agent: null, data: {} },
  { i: 1, kind: 'agent', agent: 'builder', data: { state: 'working' } },
  { i: 2, kind: 'agent', agent: 'builder', data: { state: 'done' } },
  { i: 3, kind: 'handoff', agent: 'builder', data: { verification: ['proven'] } },
  { i: 4, kind: 'agent', agent: 'critic', data: { state: 'working' } },
  { i: 5, kind: 'tool', agent: 'critic', ts: 1130, data: { tool_name: 'Bash', command: 'cd "/project" && python3 -m unittest -v', exit_code: 1 } },
].map(e => JSON.stringify(e)).join('\n') + '\n'

// The project's files, as the engine's `$.fs` would answer them; a missing one rejects.
function files(on: On, tree: Record<string, string>, reads: string[] = []) {
  on('fs.read', (_, e) => {
    reads.push(e.path)
    const text = tree[e.path]
    return text === undefined ? { deny: 'missing: ' + e.path } : { value: text }
  })
  on('fs.stat', (_, e) => {
    const text = tree[e.path]
    return text === undefined ? { deny: 'missing: ' + e.path } : ({ value: { kind: 'file', size: text.length } } as any)
  })
}

function live(id = RID): Record<string, string> {
  return {
    '/project/.formations/active': id + '\n',
    [`/project/.formations/runs/${id}/run.json`]: run(id),
    [`/project/.formations/runs/${id}/events.jsonl`]: EVENTS,
  }
}

// The panes the engine has open: `opened` lists every open, `open` what is open now.
function panes(on: On) {
  const opened: string[] = []
  const open = new Set<string>()
  on('ui.open', (_, e) => { opened.push(e.id); open.add(e.id); return { value: { isPlaced: true } } as any })
  on('ui.close', (_, e) => { open.delete(e.id); return { value: undefined } })
  on('ui.panes', () => ({ value: [...open].map(id => ({ id, title: 'Agents', isShown: true, isFocused: false, isPlaced: true })) } as any))
  return { opened, open }
}

async function start($: any, on: On, cwd = '/project') {
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: { command: 'formations:run' } }))
  await $.session.start({ cwd, surface: 'desktop', isInteractive: true })
}

test('no run: the panel is quiet and the band stays out of the way', async ($, on) => {
  const clock = mock.clock(on, { now: 2_000_000 })
  files(on, {})
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /No formation running/ }))).toBeDefined()
  expect(await ui.find({ type: 'Svg' })).toBeUndefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button' })).toBeUndefined()
  await band.unmount()
})

// The drawings the desktop pane shows, top to bottom, by their alt text.
async function drawings(ui: any): Promise<string[]> {
  return (await ui.findAll({ type: 'Svg' })).map((s: any) => String(s.props.alt))
}

test('a live critic pair draws the header, the stage, a card per agent and the checks', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const alts = await drawings(ui)
  expect(alts.length).toBe(5)
  expect(alts[0]).toMatch(/^Critic pair: Bo is /)
  expect(alts[2]).toMatch(/^Ash: Done/)
  expect(alts[3]).toMatch(/^Bo: Working/)
  // No drawing fixes its own width, so the app scales each to the pane and nothing is cut off; each
  // says its height, so the pane knows how far it scrolls.
  for (const svg of await ui.findAll({ type: 'Svg' })) {
    expect((svg as any).props.width).toBeUndefined()
    expect((svg as any).props.height).toBeGreaterThan(0)
  }
  expect(await ui.find({ type: 'Text' })).toBeUndefined()
  // Each picture sits in a box of whole rows at the app's row size, so the pane counts its true
  // height and scrolls right to the bottom.
  for (const key of ['header', 'stage', 'checks']) {
    const box = (await ui.find({ type: 'Box', key } as any)) as any
    expect(box.props.height).toBeGreaterThanOrEqual(Math.ceil(box.children?.[0]?.props?.height / 18.6 || 1))
  }
  await ui.unmount()
})

test('clicking agents opens what each is doing, several at once, and clicking again closes it', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  await start($, on)
  await clock.advance(1000)

  // Desktop: the details are drawn in the agent's own card, lined up with it, and read out in its alt.
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const cardAlt = async (name: string) =>
    (await drawings(ui)).find(alt => alt.startsWith(name + ':')) ?? ''
  expect(await cardAlt('Bo')).not.toContain('Task:')
  await ui.press({ key: 'agent:critic' })
  expect(await cardAlt('Bo')).toContain('Task: Check the change and try to break it: add median()')
  expect(await cardAlt('Bo')).toContain('Recent steps: Ran the tests (failed)')
  await ui.press({ key: 'agent:builder' })
  expect(await cardAlt('Ash')).toContain('Task: add median()')
  expect(await cardAlt('Bo')).toContain('Task:')  // still open
  expect(await ui.find({ type: 'Text' })).toBeUndefined()
  await ui.press({ key: 'agent:critic' })
  expect(await cardAlt('Bo')).not.toContain('Task:')
  expect(await cardAlt('Ash')).toContain('Task:')
  await ui.press({ key: 'agent:builder' })
  await ui.unmount()

  // Terminal: the same details as text under the agent's line.
  const term = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await term.press({ key: 'agent:critic' })
  await term.press({ key: 'agent:builder' })
  expect((await term.findAll({ type: 'Text', text: /^Task$/ })).length).toBe(2)
  expect(await term.find({ type: 'Text', text: /^Check the change and try to break it: add median\(\)/ })).toBeDefined()
  expect(await term.find({ type: 'Text', text: /Ran the tests/ })).toBeDefined()
  expect(await term.find({ type: 'Text', text: /No files changed yet/ })).toBeDefined()
  await term.press({ key: 'agent:critic' })
  expect((await term.findAll({ type: 'Text', text: /^Task$/ })).length).toBe(1)
  await term.unmount()
})

test('the pane holds still while nothing changes, so scrolling is smooth', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'agent:critic' })
  await ui.press({ key: 'agent:builder' })
  const sources = async () => (await ui.findAll({ type: 'Svg' })).map(s => (s as any).props.source as string)
  const before = await sources()
  await clock.advance(4000)  // a run in progress, with no new steps, within the same minute
  expect(await sources()).toEqual(before)
  await ui.unmount()
})

test('the small widget form shows only the summary', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, placement: 'widget' } })
  expect((await drawings(ui)).length).toBe(1)
  expect(await ui.find({ type: 'Button' })).toBeUndefined()
  await ui.unmount()
})

test('the terminal gets the same panel as text', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Svg' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /^Critic pair · Round 1 of 3/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Bo is running the tests/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Ash +builder/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Bo +critic · fable high/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: new RegExp('ID ' + RID + '/critic$') })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Checks$/ })).toBeDefined()
  const all = (await ui.findAll({ type: 'Text' })).map((t: any) => t.text).join('\n')
  expect(all).not.toMatch(/done · done/)
  await ui.unmount()
})

test('a half-written run file keeps the last good view', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  files(on, tree)
  panes(on)
  await start($, on)
  await clock.advance(1000)
  tree[`/project/.formations/runs/${RID}/run.json`] = '{"id": "' + RID + '", '
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await drawings(ui))[2]).toMatch(/^Ash: Done/)
  await ui.unmount()
})

test('in the desktop app the panel opens by itself once per run', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  files(on, tree)
  on('session.surfaces', () => ({ value: ['desktop'] }) as any)
  const { opened } = panes(on)
  await start($, on)
  await clock.advance(1000)
  await clock.advance(1000)
  await clock.advance(1000)
  expect(opened.length).toBe(1)

  Object.assign(tree, live(OTHER))
  await clock.advance(1000)
  expect(opened.length).toBe(2)
})

test('a desktop session that reports no surface yet still opens the panel', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  on('session.surfaces', () => ({ value: [] }) as any)
  const { opened } = panes(on)
  await start($, on)
  await clock.advance(1000)
  await clock.advance(1000)
  expect(opened.length).toBe(1)
})

test('in the terminal the panel never opens by itself', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  files(on, tree)
  on('session.surfaces', () => ({ value: ['terminal'] }) as any)
  const toasts: string[] = []
  on('ui.toast', (_, e: any) => { toasts.push(e.text); return { value: undefined } as any })
  const { opened } = panes(on)
  await start($, on)
  await clock.advance(1000)
  await clock.advance(1000)
  expect(opened.length).toBe(0)
  expect(toasts.length).toBe(1)
  expect(toasts[0]).toContain('/formations:run panel (recommended)')

  Object.assign(tree, live(OTHER))
  await clock.advance(1000)
  expect(opened.length).toBe(0)
  expect(toasts.length).toBe(2)
})

test('in the desktop app, a command that starts a run opens the panel at once', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, {})
  on('session.surfaces', () => ({ value: ['desktop'] }) as any)
  const { opened } = panes(on)
  on('command.run', () => ({ text: 'skill ran' }))
  await start($, on)
  await clock.advance(1000)
  for (const args of ['plan swarm', 'view', 'off', 'mode', 'lessons', 'approve x', '', 'records clear'])
    expect((await $.command.run({ ...CMD, command: 'formations:run', args }))?.text).toBe('skill ran')
  expect(opened.length).toBe(0)
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'Swarm fix the tests' }))?.text).toBe('skill ran')
  expect(opened.length).toBe(1)
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'auto tidy the docs' }))?.text).toBe('skill ran')
  expect(opened.length).toBe(2)
})

test('in the terminal, a command that starts a run leaves the panel closed', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, {})
  on('session.surfaces', () => ({ value: ['terminal'] }) as any)
  const { opened } = panes(on)
  on('command.run', () => ({ text: 'skill ran' }))
  await start($, on)
  await clock.advance(1000)
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'swarm fix the tests' }))?.text).toBe('skill ran')
  expect(opened.length).toBe(0)
})

test('in the desktop app an open panel is redrawn when the run moves on, and only then', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree: Record<string, string> = {}
  files(on, tree)
  on('session.surfaces', () => ({ value: ['desktop'] }) as any)
  const { opened, open } = panes(on)
  on('command.run', () => ({ text: 'skill ran' }))
  await start($, on)
  await clock.advance(1000)
  await $.command.run({ ...CMD, command: 'formations:run', args: 'critic-pair add median()' })
  expect(opened.length).toBe(1)

  Object.assign(tree, live())  // the run starts: the open pane is redrawn, not opened twice
  await clock.advance(1000)
  expect(opened.length).toBe(2)

  await clock.advance(1000)  // nothing changed
  await clock.advance(1000)
  expect(opened.length).toBe(2)

  const ev = `/project/.formations/runs/${RID}/events.jsonl`
  tree[ev] += JSON.stringify({ i: 6, kind: 'agent', agent: 'critic', data: { state: 'done' } }) + '\n'
  const rj = `/project/.formations/runs/${RID}/run.json`
  tree[rj] = (tree[rj] ?? '').replace('"state":"working"', '"state":"done"')  // as fm records it in run.json too
  await clock.advance(1000)  // an agent finished
  expect(opened.length).toBe(3)
  expect(open.has('formations-agents')).toBe(true)
})

test('in the terminal an open panel is never closed and reopened', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree: Record<string, string> = {}
  files(on, tree)
  on('session.surfaces', () => ({ value: ['terminal'] }) as any)
  const { opened } = panes(on)
  await start($, on)
  await clock.advance(1000)
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'panel' }))?.text).toBe('Agents panel opened.')
  const first = opened.length
  Object.assign(tree, live())
  await clock.advance(1000)
  tree[`/project/.formations/runs/${RID}/events.jsonl`] += JSON.stringify({ i: 6, kind: 'agent', agent: 'critic', data: { state: 'done' } }) + '\n'
  await clock.advance(1000)
  expect(opened.length).toBe(first)
})

test('a panel loaded after the session started still finds the run', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  on('session.surfaces', () => ({ value: ['terminal'] }) as any)
  on('session.cwd', () => ({ value: '/project' }) as any)
  panes(on)
  // no session.start: the mod was installed or reloaded mid-session
  on('command.register', () => ({ value: { command: 'formations:run' } }))
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'panel' }))?.text).toBe('Agents panel opened.')
  await clock.advance(1000)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await drawings(ui))[2]).toMatch(/^Ash: Done/)
  await ui.unmount()
})

test('the band shows while a run is live, and its button toggles the panel', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  const { open } = panes(on)
  await start($, on)
  await clock.advance(1000)

  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Text', text: /Round 1 of 3/ })).toBeDefined()
  expect((await band.find({ type: 'Button', key: 'agents' }))?.text).toBe('Agents panel')
  expect(open.has('formations-agents')).toBe(false)
  await band.press({ key: 'agents' })
  expect(open.has('formations-agents')).toBe(true)
  await band.press({ key: 'agents' })
  expect(open.has('formations-agents')).toBe(false)
  await band.unmount()
})

test('the band goes away once no agent is working, even before the run is closed', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  const id = Object.keys(tree).find(k => k.endsWith('run.json'))!
  const r = JSON.parse(tree[id]!)
  r.agents = r.agents.map((a: any) => ({ ...a, state: 'done' }))
  tree[id] = JSON.stringify(r)
  files(on, tree)
  panes(on)
  await start($, on)
  await clock.advance(1000)

  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button', key: 'agents' })).toBeUndefined()
  await band.unmount()
})

test('/formations:run panel opens and closes the panel; other args go to the skill', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, {})
  panes(on)
  on('command.run', () => ({ text: 'skill ran' }))
  await start($, on)
  await clock.advance(1000)

  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'panel' }))?.text).toBe('Agents panel opened.')
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: ' panel ' }))?.text).toBe('Agents panel closed.')
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'solo fix it' }))?.text).toBe('skill ran')
  // A run with no arguments field at all still reaches the skill: the panel never blocks the command.
  expect((await $.command.run({ ...CMD, command: 'formations:run' } as any))?.text).toBe('skill ran')
})

test('a session started in a subfolder finds the run above it', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  on('session.surfaces', () => ({ value: ['terminal'] }) as any)
  const { opened } = panes(on)
  await start($, on, '/project/packages/api')
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await drawings(ui))[2]).toMatch(/^Ash: Done/)
  expect(opened.length).toBe(0)
  await ui.unmount()
})

test('nothing is re-read while the run files stay the same', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const reads: string[] = []
  const tree = live()
  files(on, tree, reads)
  panes(on)
  await start($, on)
  await clock.advance(1000)
  const runReads = () => reads.filter(p => p.endsWith('run.json')).length
  const before = runReads()
  for (let k = 0; k < 5; k++) await clock.advance(1000)
  expect(runReads()).toBe(before)

  // The run ends and .formations/active goes away: one more read, then quiet.
  tree[`/project/.formations/runs/${RID}/run.json`] = run(RID, 'done')
  delete tree['/project/.formations/active']
  await clock.advance(1000)
  const ended = runReads()
  expect(ended).toBeGreaterThan(before)
  for (let k = 0; k < 5; k++) await clock.advance(1000)
  expect(runReads()).toBe(ended)
})

test('the panel command opens a pane that is listed but not drawn, instead of closing it', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, {})
  on('ui.open', () => ({ value: { isPlaced: true } }) as any)
  on('ui.close', () => ({ value: undefined }))
  // Opened unasked in a narrow terminal: listed, but waiting undrawn.
  on('ui.panes', () => ({ value: [{ id: 'formations-agents', title: 'Agents', isShown: false, isFocused: false, isPlaced: false }] }) as any)
  await start($, on)
  await clock.advance(1000)
  expect((await $.command.run({ ...CMD, command: 'formations:run', args: 'panel' }))?.text).toBe('Agents panel opened.')
})

test('when the run files go away mid-run, the band stops saying an agent is working', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  files(on, tree)
  panes(on)
  await start($, on)
  await clock.advance(1000)
  let band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button' })).toBeDefined()
  await band.unmount()
  for (const k of Object.keys(tree)) delete tree[k]
  await clock.advance(2000)
  band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button' })).toBeUndefined()
  await band.unmount()
})

test('a run.json with odd agents or wiring still draws, without the band claiming work it cannot show', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  const r = JSON.parse(tree[`/project/.formations/runs/${RID}/run.json`]!)
  r.agents = [null, ...r.agents, { id: 7 }]
  r.wiring = [null, { from: 'builder' }]
  tree[`/project/.formations/runs/${RID}/run.json`] = JSON.stringify(r)
  files(on, tree)
  panes(on)
  await start($, on)
  await clock.advance(1000)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await drawings(ui)).some(a => /Bo/.test(a))).toBe(true)
  await ui.unmount()
})

test('a Windows session folder walks up its own folders', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const reads: string[] = []
  files(on, {
    'C:\\project\\.formations\\active': RID + '\n',
    [`C:\\project\\.formations\\runs\\${RID}\\run.json`]: run(RID),
    [`C:\\project\\.formations\\runs\\${RID}\\events.jsonl`]: EVENTS,
  }, reads)
  panes(on)
  await start($, on, 'C:\\project\\src')
  await clock.advance(1000)
  // The folders walked up, as asked for (this test engine resolves a C:\\ path against its own folder).
  const asked = [...new Set(reads.map(p => p.slice(p.indexOf('C:'))))]
  expect(asked).toEqual(['C:\\project\\src\\.formations\\active', 'C:\\project\\.formations\\active', 'C:\\.formations\\active'])
})

test('control characters in run text never reach the terminal panel', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  const tree = live()
  const r = JSON.parse(tree[`/project/.formations/runs/${RID}/run.json`]!)
  r.task = 'add\u0007 median\u001b[31m()'
  r.agents[1].name = 'B\u0000o'
  tree[`/project/.formations/runs/${RID}/run.json`] = JSON.stringify(r)
  files(on, tree)
  panes(on)
  await start($, on)
  await clock.advance(1000)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  const texts = (await ui.findAll({ type: 'Text' })).map((t: any) => JSON.stringify(t.props.children ?? ''))
  expect(texts.some(t => /\\u00(0[0-9a-f]|1[0-9a-f])/i.test(t))).toBe(false)
  await ui.unmount()
})

test('the desktop app starting the session in another folder still finds the run', async ($, on) => {
  const clock = mock.clock(on, { now: 1_134_000 })
  files(on, live())
  panes(on)
  on('session.root', () => ({ value: '/project' }) as any)
  await start($, on, '/')
  await clock.advance(1000)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /No formation running/ })).toBeUndefined()
  expect((await drawings(ui))[0]).toMatch(/^Critic pair/)
  await ui.unmount()
})
