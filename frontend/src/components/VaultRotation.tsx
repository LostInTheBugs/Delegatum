import { useEffect, useState, type FormEvent } from 'react'
import { useVault } from '../hooks/useVault'
import { useT } from '../i18n/I18nContext'
import { WrongPasswordError } from '../lib/vault'
import { UnreadableSectionError, type MemberCode } from '../lib/vaultRotation'

/**
 * Changement de la clé du coffre (bureau). Reste monté quand le coffre se
 * verrouille : les codes affichés une seule fois ne doivent pas disparaître.
 */
export default function VaultRotation() {
  const { t } = useT()
  const { status, rotateKey } = useVault()

  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<{ recoveryKey: string; codes: MemberCode[] } | null>(null)
  const [copied, setCopied] = useState(false)

  // Ni pendant l'opération, ni avant d'avoir noté les codes.
  useEffect(() => {
    if (!busy && !result) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy, result])

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      setResult(await rotateKey(password))
      setOpen(false)
      setConfirmed(false)
    } catch (err: unknown) {
      setError(
        err instanceof WrongPasswordError ? t('vault.unlock_error')
          : err instanceof UnreadableSectionError ? t('vault.rotate_unreadable').replace('{title}', err.meetingTitle ?? '?')
            : (err as Error).message,
      )
    } finally {
      setPassword('')
      setBusy(false)
    }
  }

  async function copyAll() {
    if (!result) return
    const lines = [
      `${t('vault.recovery_key_label')} : ${result.recoveryKey}`,
      ...result.codes.map(c => `${c.full_name} : ${c.code}`),
    ]
    await navigator.clipboard.writeText(lines.join('\n'))
    setCopied(true)
  }

  const mono = { fontFamily: 'monospace', fontWeight: 700, wordBreak: 'break-all' as const, userSelect: 'all' as const }

  if (!result && status !== 'unlocked') return null

  return (
    <div style={{ marginTop: 14, borderTop: '1px solid var(--gray-200)', paddingTop: 14 }}>
      <p style={{ fontWeight: 600, marginBottom: 6 }}>🔁 {t('vault.rotate_title')}</p>

      {result ? (
        <div style={{ background: '#fff3cd', border: '1.5px dashed #b45309', borderRadius: 10, padding: 14 }}>
          <p style={{ fontWeight: 700, marginBottom: 6 }}>✅ {t('vault.rotate_done')}</p>
          <p style={{ marginBottom: 4 }}>{t('vault.rotate_new_recovery')}</p>
          <div style={{ ...mono, marginBottom: 12 }}>{result.recoveryKey}</div>
          {result.codes.length > 0 && (
            <>
              <p style={{ marginBottom: 6 }}>{t('vault.rotate_codes')}</p>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '.9rem', marginBottom: 12 }}>
                <tbody>
                  {result.codes.map(c => (
                    <tr key={c.user_id} style={{ borderTop: '1px solid var(--gray-300)' }}>
                      <td style={{ padding: '6px 8px 6px 0' }}>{c.full_name}</td>
                      <td style={{ ...mono, padding: '6px 0' }}>{c.code}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          <p style={{ fontSize: '.85rem', color: 'var(--gray-600)', marginBottom: 10 }}>{t('vault.rotate_once')}</p>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={copyAll}>
              {copied ? t('vault.rotate_copied') : t('vault.rotate_copy')}
            </button>
            <button type="button" className="btn btn-primary" style={{ width: 'auto' }}
              onClick={() => { setResult(null); setCopied(false) }}>
              {t('vault.rotate_noted')}
            </button>
          </div>
        </div>
      ) : (
        <>
          <p style={{ fontSize: '.85rem', color: 'var(--gray-600)', marginBottom: 10 }}>{t('vault.rotate_desc')}</p>
          {error && <div className="error-msg" style={{ marginBottom: 8 }}>⚠️ {error}</div>}
          {!open ? (
            <button type="button" className="btn" style={{ padding: '6px 12px', fontSize: '.85rem' }} onClick={() => setOpen(true)}>
              🔁 {t('vault.rotate_start')}
            </button>
          ) : (
            <form onSubmit={handleSubmit}>
              <ul style={{ fontSize: '.85rem', margin: '0 0 12px 18px' }}>
                <li>{t('vault.rotate_effect_members')}</li>
                <li>{t('vault.rotate_effect_invitations')}</li>
                <li>{t('vault.rotate_effect_past')}</li>
              </ul>
              <div className="form-group">
                <label htmlFor="rotate-password">{t('vault.rotate_password')}</label>
                <input id="rotate-password" type="password" autoComplete="off" value={password} required disabled={busy}
                  onChange={e => setPassword(e.target.value)} />
              </div>
              <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 12, fontSize: '.9rem' }}>
                <input type="checkbox" checked={confirmed} disabled={busy} style={{ width: 'auto', marginTop: 3 }}
                  onChange={e => setConfirmed(e.target.checked)} />
                {t('vault.rotate_confirm')}
              </label>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button type="submit" className="btn btn-primary" style={{ width: 'auto' }} disabled={busy || !password || !confirmed}>
                  {busy ? t('vault.rotate_busy') : t('vault.rotate_submit')}
                </button>
                <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} disabled={busy}
                  onClick={() => { setOpen(false); setPassword(''); setConfirmed(false); setError(null) }}>
                  {t('mfa.cancel')}
                </button>
              </div>
            </form>
          )}
        </>
      )}
    </div>
  )
}
