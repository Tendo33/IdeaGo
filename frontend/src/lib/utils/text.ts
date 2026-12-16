/** Shorten long strings (emails, ids) by eliding the middle with an ellipsis. */
export function truncateMiddle(value: string, maxLength = 40): string {
  if (value.length <= maxLength) return value
  if (maxLength <= 1) return value.slice(0, maxLength)

  const visible = maxLength - 1
  const left = Math.ceil(visible * 0.6)
  const right = Math.max(0, visible - left)
  return `${value.slice(0, left)}…${value.slice(value.length - right)}`
}
