import { afterEach, describe, expect, it } from 'vitest'
import {
  clearSessionDEK, decryptSection, encryptSection, generateDEK, sectionDigest, setSessionDEK,
  unwrapDEK, unwrapDEKWithRecoveryKey,
} from './vault'
import { prepareRotation, UnreadableSectionError, type RotationMaterial } from './vaultRotation'
import { decryptSectionsForDisplay, prepareSectionsForSave, VaultLockedError, type ApiSection } from './minuteCrypto'

const b64 = (b: Uint8Array) => btoa(String.fromCharCode(...b))
const raw = (s: string) => Uint8Array.from(atob(s), c => c.charCodeAt(0))
const text = (s: string) => Uint8Array.from(new TextEncoder().encode(s))

async function material(dek: Uint8Array, contents: string[]): Promise<RotationMaterial> {
  const sections = await Promise.all(contents.map(async (c, i) => {
    const e = await encryptSection(dek, text(c))
    return { id: i + 1, minute_id: 1, meeting_title: 'Mars', content: b64(e.ciphertext), nonce: b64(e.nonce) }
  }))
  return { dek_version: 1, sections, members: [{ user_id: 7, full_name: 'Tom' }], pending_invitations: 0 }
}

type Env = { wrapped_dek: string; nonce: string; kdf_salt: string; kdf_params: string }
const open = (e: Env, password: string) =>
  unwrapDEK(raw(e.wrapped_dek), raw(e.nonce), password, raw(e.kdf_salt), JSON.parse(e.kdf_params))

describe('prepareRotation', () => {
  it('re-encrypts every section and gives access to everyone, with a new key', async () => {
    const old = generateDEK()
    const m = await material(old, ['Décision approuvée', ''])
    const r = await prepareRotation(old, 'secret', m)

    expect(r.dek).not.toEqual(old)
    for (const [i, expected] of ['Décision approuvée', ''].entries()) {
      const s = r.payload.sections[i]
      expect(s.previous_nonce).toBe(m.sections[i].nonce)
      expect(await decryptSection(r.dek, raw(s.content), raw(s.nonce))).toEqual(text(expected))
      expect(raw(s.content_digest)).toEqual(await sectionDigest(text(expected), r.dek))
      await expect(decryptSection(old, raw(s.content), raw(s.nonce))).rejects.toThrow()
    }
    expect(await open(r.payload.own_key, 'secret')).toEqual(r.dek)
    expect(await open(r.payload.members[0], r.codes[0].code)).toEqual(r.dek)
    await expect(open(r.payload.members[0], 'secret')).rejects.toThrow()
    const k = r.payload.recovery_key
    expect(await unwrapDEKWithRecoveryKey(raw(k.wrapped_dek), r.recoveryKey, raw(k.kdf_salt), JSON.parse(k.kdf_params), raw(k.nonce)))
      .toEqual(r.dek)
  })

  it('sends neither the key nor the codes', async () => {
    const r = await prepareRotation(generateDEK(), 'secret', { dek_version: 1, sections: [], members: [{ user_id: 7, full_name: 'Tom' }], pending_invitations: 0 })
    const sent = JSON.stringify(r.payload)
    for (const secret of [b64(r.dek), r.codes[0].code, r.recoveryKey, 'secret']) expect(sent).not.toContain(secret)
  })

  it('stops when a section cannot be read', async () => {
    await expect(prepareRotation(generateDEK(), 'secret', await material(generateDEK(), ['x'])))
      .rejects.toThrow(UnreadableSectionError)
  })
})

describe('minute open while the key changes', () => {
  afterEach(() => clearSessionDEK())

  async function section(dek: Uint8Array): Promise<ApiSection> {
    const e = await encryptSection(dek, text('Texte'))
    return { id: 1, position: 0, title: 'S', visibility: 'interne', content: b64(e.ciphertext), nonce: b64(e.nonce), content_digest: b64(await sectionDigest(text('Texte'), dek)) }
  }

  it('re-encrypts an unchanged section with the new key', async () => {
    const old = generateDEK(), fresh = generateDEK()
    const s = await section(old)
    setSessionDEK(old.slice(), 1)
    const shown = await decryptSectionsForDisplay([s], 1)
    expect((await prepareSectionsForSave(shown))[0].content).toBe(s.content)

    setSessionDEK(fresh.slice(), 2)
    const [saved] = await prepareSectionsForSave(shown)
    expect(await decryptSection(fresh, raw(saved.content), raw(saved.nonce!))).toEqual(text('Texte'))
  })

  it('never saves a section that was not read', async () => {
    const s = await section(generateDEK())
    const shown = await decryptSectionsForDisplay([s], 1) // coffre verrouillé
    setSessionDEK(generateDEK(), 2)
    await expect(prepareSectionsForSave(shown)).rejects.toThrow(VaultLockedError)
  })
})
