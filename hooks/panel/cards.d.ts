import type { AgentRow, PanelView } from '../../types/index.js'

export type Drawing = { source: string; height: number; alt: string }
export function fit(s: string, px: number, size: number): string
export function agentLine(a: AgentRow): { word: string; tone: string; detail: string; model: string; role: string }
export function cardsSvg(view: PanelView, width: number, time: string, openIds?: readonly string[], now?: number): {
  header: Drawing
  agents: (Drawing & { id: string })[]
  checks: Drawing | null
}
export function idLines(a: AgentRow): string[]
export const BIG: number
export function listedOf(view: PanelView): AgentRow[]
export function waitingLine(view: PanelView): string
export const ROW_PX: number
export function rowsFor(height: number): number
