/**
 * vaultRotation.ts — Changement de la clé du coffre (DEK), côté navigateur.
 *
 * Le navigateur génère une nouvelle DEK, rechiffre toutes les sections et
 * prépare un nouvel accès par membre. Le serveur ne voit ni clé, ni code, ni
 * texte. Les mots de passe des autres membres sont inconnus : chacun reçoit un
 * code, qui devient son mot de passe du coffre. La nouvelle DEK n'est jamais
 * enveloppée sous l'ancienne, sinon qui détient l'ancienne obtiendrait la nouvelle.
 */
import {
  decryptSection, encryptSection, generateDEK, generateRecoveryKey,
  sectionDigest, wrapDEK, wrapDEKWithRecoveryKey,
} from './vault'
import { generateReadCode } from './shareLink'
import { groupCode } from './vaultSession'

export interface RotationMaterial {
  dek_version: number
  sections: { id: number; minute_id: number; meeting_title: string | null; content: string; nonce: string }[]
  members: { user_id: number; full_name: string }[]
  pending_invitations: number
}

interface Envelope { wrapped_dek: string; nonce: string; kdf_salt: string; kdf_params: string }

export interface RotationPayload {
  dek_version: number
  own_key: Envelope
  recovery_key: Envelope
  members: (Envelope & { user_id: number })[]
  sections: { id: number; previous_nonce: string; content: string; nonce: string; content_digest: string }[]
}

export interface MemberCode { user_id: number; full_name: string; code: string }

export interface Rotation {
  payload: RotationPayload
  dek: Uint8Array
  recoveryKey: string
  codes: MemberCode[]
}

/** Section illisible avec la clé actuelle : on s'arrête avant de rien envoyer. */
export class UnreadableSectionError extends Error {
  constructor(readonly meetingTitle: string | null) {
    super(`Section illisible : ${meetingTitle ?? '?'}`)
    this.name = 'UnreadableSectionError'
  }
}

const toB64 = (bytes: Uint8Array) => {
  let binary = ''
  bytes.forEach(b => { binary += String.fromCharCode(b) })
  return btoa(binary)
}
const fromB64 = (b64: string) => Uint8Array.from(atob(b64), c => c.charCodeAt(0))
const sameBytes = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((v, i) => v === b[i])

async function envelopeFor(dek: Uint8Array, password: string): Promise<Envelope> {
  const env = await wrapDEK(dek, password)
  return {
    wrapped_dek: toB64(env.wrapped), nonce: toB64(env.nonce),
    kdf_salt: toB64(env.kdfSalt), kdf_params: JSON.stringify(env.kdfParams),
  }
}

/** Prépare le changement de clé. `password` reste le mot de passe de l'appelant. */
export async function prepareRotation(
  currentDek: Uint8Array,
  password: string,
  material: RotationMaterial,
): Promise<Rotation> {
  const dek = generateDEK()

  const sections: RotationPayload['sections'] = []
  for (const s of material.sections) {
    let plain: Uint8Array
    try {
      plain = await decryptSection(currentDek, fromB64(s.content), fromB64(s.nonce))
    } catch {
      throw new UnreadableSectionError(s.meeting_title)
    }
    const enc = await encryptSection(dek, plain)
    // Relecture avant envoi : l'ancien chiffré sera remplacé sans copie.
    if (!sameBytes(await decryptSection(dek, enc.ciphertext, enc.nonce), plain)) {
      throw new UnreadableSectionError(s.meeting_title)
    }
    sections.push({
      id: s.id, previous_nonce: s.nonce,
      content: toB64(enc.ciphertext), nonce: toB64(enc.nonce),
      content_digest: toB64(await sectionDigest(plain, dek)),
    })
  }

  const recoveryKey = generateRecoveryKey()
  const rec = await wrapDEKWithRecoveryKey(dek, recoveryKey)

  const codes: MemberCode[] = []
  const members: RotationPayload['members'] = []
  for (const m of material.members) {
    // Le code affiché, tirets compris, sera le mot de passe du coffre du membre.
    const code = groupCode(generateReadCode(24))
    codes.push({ ...m, code })
    members.push({ user_id: m.user_id, ...await envelopeFor(dek, code) })
  }

  return {
    dek, recoveryKey, codes,
    payload: {
      dek_version: material.dek_version,
      own_key: await envelopeFor(dek, password),
      recovery_key: {
        wrapped_dek: toB64(rec.wrapped), nonce: toB64(rec.nonce),
        kdf_salt: toB64(rec.salt), kdf_params: JSON.stringify(rec.params),
      },
      members, sections,
    },
  }
}
