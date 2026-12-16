/** 0–1 score from the report API as a whole percent clamped to 0–100; null when missing or not finite. */
export function toPercent(value: number | null | undefined): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return null
  }
  return Math.max(0, Math.min(100, Math.round(value * 100)))
}
