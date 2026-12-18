import { afterEach, describe, expect, it } from 'vitest'
import { isUnloadedEmployer, setUnloadedEmployersForTesting, unloadedEmployerKeys } from './UnloadedEmployers.js'

describe('unloaded employers', () => {
  afterEach(() => setUnloadedEmployersForTesting(null))

  it('reads the set it is given', () => {
    setUnloadedEmployersForTesting(['old co'])
    expect(isUnloadedEmployer('old co')).toBe(true)
    expect(isUnloadedEmployer('new co')).toBe(false)
    expect(unloadedEmployerKeys().size).toBe(1)
  })
})
