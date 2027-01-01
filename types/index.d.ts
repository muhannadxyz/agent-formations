// What the agents panel keeps in the session's state. The panel's own modules use these types too.
export type AgentState = 'waiting' | 'working' | 'done' | 'failed' | 'stopped'
export type AgentRow = {
  id: string; name: string; role: string; character: string; letter?: string
  state: AgentState; doing: string; model: string; effort?: string
  station?: number; kind?: string; word?: string
  // its own ID, the ID the AI tool gave it ("" when none), and whether that match is still a guess
  fullId: string; toolId: string; isGuess?: true
}
export type Chip = { text: string; sub?: string; more?: string; tone: 'ok' | 'bad' | 'warn' | 'plain' }
export type Layout = 'solo' | 'pair' | 'contest' | 'hub' | 'team' | 'swarm' | 'row' | 'line'
export type Wire = { from: string; to: string; label: string; isLive: boolean; both?: boolean }
export type Step = { text: string; ts: number; failed?: true }
export type Details = { task: string; steps: Step[]; files: string[] }
export type PanelView = {
  runId: string; formation: string; layout: Layout; back: string; pill: string; isLive: boolean; startedTs: number
  now: string; agents: AgentRow[]; wires: Wire[]; chips: Chip[]
  band: { text: string; progress: number }
  folders: Record<string, string>
  queue: { done: number; total: number; next: string[] }
  lastTeamNote: string
  round: { now: number; cap: number }
  isSwarm: boolean
  details: Record<string, Details>
}

declare module 'claude-code' {
  interface PluginState {
    formations: {
      view: Shaped<PanelView | null>
      lastRun: string
      openedFor: string
      now: number
      project: string
      openAgents: string[]
    }
  }
}
