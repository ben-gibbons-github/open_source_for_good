/** The pay an employer's jobs offer, posted or estimated (server salary/EmployerPayRange.ts). */
export interface EmployerPayRange {
  min: number
  max: number
  currency: string
  period: 'hour' | 'year'
  estimated: boolean
  jobs: number
}

/** "$18 – $25 / hr (est)" or "$55,000 – $80,000 / yr". */
export function formatPayRange(range: EmployerPayRange): string {
  const hourly = range.period === 'hour'
  let format = (amount: number) => `$${amount.toLocaleString('en-US')}`
  try {
    const formatter = new Intl.NumberFormat('en-US', {
      style: 'currency', currency: range.currency || 'USD', minimumFractionDigits: 0, maximumFractionDigits: hourly ? 2 : 0,
    })
    format = (amount: number) => formatter.format(amount)
  } catch {
    // Unknown currency code: keep the plain "$" formatter.
  }
  const span = range.min === range.max ? format(range.min) : `${format(range.min)} – ${format(range.max)}`
  return `${span} / ${hourly ? 'hr' : 'yr'}${range.estimated ? ' (est)' : ''}`
}

export function payRangeTitle(range: EmployerPayRange): string {
  const across = `Pay across ${range.jobs.toLocaleString()} of its jobs`
  return range.estimated
    ? `${across}. Some are estimated from public wage data for the job and place, where the posting gives no pay.`
    : `${across}, as posted by the employer.`
}
