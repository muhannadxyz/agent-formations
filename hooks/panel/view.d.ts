import type { PanelView } from '../../types/index.js'

export type { AgentRow, AgentState, Chip, Details, Layout, PanelView, Step, Wire } from '../../types/index.js'
export function parseEvents(raw: string): unknown[]
export function buildView(live: unknown, events: unknown[]): PanelView
