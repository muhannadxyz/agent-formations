import type { PanelView } from './view.js'

export type Box = { id: string; x: number; y: number; w: number; h: number }
export function escapeXml(s: string): string
export function stageSvg(view: PanelView, width: number): { source: string; height: number; alt: string; boxes: Box[] }
