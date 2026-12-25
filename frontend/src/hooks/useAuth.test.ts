import { describe, expect, it } from 'vitest'
import { tokenSubject } from './useAuth'

const jwt = (payload: object) =>
  `h.${btoa(JSON.stringify(payload)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}.s`

describe('tokenSubject', () => {
  it('reads the account of a token, padding or not', () => {
    for (const extra of ['', 'a', 'ab', 'é?>~']) expect(tokenSubject(jwt({ sub: '12', extra: encodeURIComponent(extra) }))).toBe('12')
  })
  it('returns null for anything else', () => {
    for (const bad of [null, '', 'abc', 'a.%%.c']) expect(tokenSubject(bad)).toBeNull()
  })
})
