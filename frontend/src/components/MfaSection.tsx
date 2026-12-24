import { useEffect, useState, type FormEvent } from 'react'
import { useAuth } from '../hooks/useAuth'
import { useT } from '../i18n/I18nContext'
import * as api from '../api/client'
import BackupCodes from './BackupCodes'

const BUREAU_ROLES = ['president', 'vice_president', 'secretaire']

type Action = 'codes' | 'reset' | 'disable'

export default function MfaSection() {
  const { user } = useAuth()
  const { t } = useT()
  const [qrCode, setQrCode] = useState<string | null>(null)
  const [setupCode, setSetupCode] = useState('')
  const [action, setAction] = useState<Action | null>(null)
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [remaining, setRemaining] = useState<number | null>(null)
  const [newCodes, setNewCodes] = useState<string[] | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const enabled = Boolean(user?.totp_enabled)
  // Le serveur refuse la désactivation aux comptes privilégiés (MFA obligatoire).
  const privileged = user?.role === 'admin' || BUREAU_ROLES.includes(user?.delegue_role || '')

  useEffect(() => {
    if (enabled) api.getBackupCodesLeft().then(r => setRemaining(r.remaining)).catch(() => {})
  }, [enabled])

  async function run(fn: () => Promise<void>) {
    setErr(null); setLoading(true)
    try { await fn() } catch (e: any) { setErr(e.message) } finally { setLoading(false) }
  }

  const setupMfa = () => run(async () => {
    const data = await api.mfaSetup()
    setQrCode(data.qr_code_b64)
    setMsg(t('mfa.scan'))
  })

  const verifyMfa = () => run(async () => {
    const data = await api.mfaVerify(setupCode)
    setQrCode(null); setSetupCode(''); setMsg(`✅ ${t('mfa.enabled')}`)
    setNewCodes(data.backup_codes)
  })

  function choose(next: Action | null) {
    setAction(next); setPassword(''); setCode(''); setErr(null); setMsg(null)
  }

  function submitAction(e: FormEvent) {
    e.preventDefault()
    run(async () => {
      if (action === 'codes') {
        const data = await api.mfaRegenerateBackupCodes(password, code)
        choose(null)
        setNewCodes(data.backup_codes)
      } else if (action === 'reset') {
        // Les anciennes sessions sont fermées : le serveur renvoie un nouveau jeton.
        const data = await api.mfaReset(password, code)
        localStorage.setItem('token', data.access_token)
        window.location.reload()
      } else {
        await api.mfaDisable(password)
        window.location.reload()
      }
    })
  }

  if (newCodes) {
    return (
      <div>
        {msg && <div className="success-msg">{msg}</div>}
        <BackupCodes codes={newCodes} onDone={() => window.location.reload()} />
      </div>
    )
  }

  return (
    <div>
      {msg && <div className="success-msg">{msg}</div>}
      {err && <div className="error-msg">{err}</div>}

      {!enabled && !qrCode && (
        <button onClick={setupMfa} className="btn btn-secondary" disabled={loading}
          style={{ display: 'inline-block', width: 'auto', padding: '10px 24px' }}>
          {loading ? <div className="spinner" /> : `🔐 ${t('mfa.setup')}`}
        </button>
      )}

      {!enabled && qrCode && (
        <div style={{ textAlign: 'center' }}>
          <img src={`data:image/png;base64,${qrCode}`} alt="QR Code MFA" style={{ maxWidth: 200, marginBottom: 16 }} />
          <div className="form-group">
            <label htmlFor="mfa-setup-code">{t('mfa.verification_code')}</label>
            <input id="mfa-setup-code" type="text" inputMode="numeric" autoComplete="one-time-code"
              value={setupCode} onChange={e => setSetupCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              maxLength={6} style={{ fontFamily: 'monospace', fontSize: '1.3rem', textAlign: 'center', letterSpacing: '4px' }} />
          </div>
          <button onClick={verifyMfa} className="btn btn-primary" disabled={loading || setupCode.length < 6}>
            {loading ? <div className="spinner" /> : t('mfa.activate')}
          </button>
          <p className="text-center mt-16">
            <button onClick={() => { setQrCode(null); setSetupCode(''); setMsg(null); setErr(null) }}
              className="link" style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
              {t('mfa.cancel')}
            </button>
          </p>
        </div>
      )}

      {enabled && (
        <>
          {remaining !== null && (
            <p style={{ marginBottom: 12, color: remaining < 3 ? 'var(--red)' : 'var(--gray-600)' }}>
              🛟 {t('mfa.codes_left')} <strong>{remaining}</strong>
              {remaining < 3 && <> — {t('mfa.codes_low')}</>}
            </p>
          )}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={() => choose('codes')}>
              {t('mfa.codes_new')}
            </button>
            <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={() => choose('reset')}>
              {t('mfa.change_phone')}
            </button>
            {!privileged && (
              <button type="button" className="btn btn-secondary" style={{ width: 'auto', color: 'var(--red)' }}
                onClick={() => choose('disable')}>
                {t('mfa.disable')}
              </button>
            )}
          </div>

          {action && (
            <form onSubmit={submitAction} style={{ borderTop: '1px solid var(--gray-300)', marginTop: 16, paddingTop: 16 }}>
              {action !== 'disable' && (
                <p style={{ color: 'var(--gray-600)', fontSize: '.88rem', marginBottom: 12 }}>
                  {t(action === 'codes' ? 'mfa.codes_new_hint' : 'mfa.change_phone_hint')}
                </p>
              )}
              <div className="form-group">
                <label htmlFor="mfa-password">{t('login.password')}</label>
                <input id="mfa-password" type="password" autoComplete="current-password" required
                  value={password} onChange={e => setPassword(e.target.value)} />
              </div>
              {action !== 'disable' && (
                <div className="form-group">
                  <label htmlFor="mfa-code">{t('mfa.code_or_backup')}</label>
                  <input id="mfa-code" type="text" autoComplete="one-time-code" required maxLength={16}
                    value={code} onChange={e => setCode(e.target.value.toUpperCase())}
                    style={{ fontFamily: 'monospace', letterSpacing: '2px' }} />
                </div>
              )}
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="submit" className="btn btn-primary" style={{ width: 'auto' }} disabled={loading}>
                  {loading ? <div className="spinner" /> : t('mfa.confirm')}
                </button>
                <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={() => choose(null)}>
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
