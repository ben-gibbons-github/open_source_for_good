import { describe, expect, it } from 'vitest'
import { isCutReedDescription, reedJobId } from './ReedAPI.js'

describe("Reed's whole descriptions", () => {
  it("reads the job's ID from its address", () => {
    expect(reedJobId('https://www.reed.co.uk/jobs/care-assistant/56123456')).toBe('56123456')
    expect(reedJobId('https://www.reed.co.uk/jobs/care-assistant/56123456?source=api')).toBe('56123456')
    expect(reedJobId('https://www.reed.co.uk/jobs/care-assistant/')).toBeNull()
  })

  it('knows the opening lines the search cut off', () => {
    expect(isCutReedDescription('We are looking for a caring Support Worker to join our team in Leeds... ')).toBe(true)
    expect(isCutReedDescription('Drive the van to the depot.')).toBe(false)
  })
})
