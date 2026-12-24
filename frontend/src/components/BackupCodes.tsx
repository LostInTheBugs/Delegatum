import { useState } from 'react'
import { useT } from '../i18n/I18nContext'
import { saveBlob } from '../lib/download'

/** Codes de secours MFA, affichés une seule fois : à copier ou télécharger. */
export default function BackupCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const { t } = useT()
  const [copied, setCopied] = useState(false)
  const [kept, setKept] = useState(false)

  async function copy() {
    await navigator.clipboard.writeText(codes.join('\n'))
    setCopied(true)
  }

  function download() {
    const text = `Delegatum — ${t('mfa.codes_title')}\n${t('mfa.codes_once')}\n\n${codes.join('\n')}\n`
    return saveBlob('delegatum-mfa.txt', new Blob([text], { type: 'text/plain;charset=utf-8' }))
  }

  return (
    <div role="region" aria-label={t('mfa.codes_title')}>
      <h3 style={{ marginBottom: 8 }}>🛟 {t('mfa.codes_title')}</h3>
      <p style={{ color: 'var(--gray-600)', fontSize: '.88rem', marginBottom: 12 }}>
        {t('mfa.codes_once')} {t('mfa.codes_use')}
      </p>
      <ul style={{
        listStyle: 'none', padding: 16, margin: '0 0 12px', background: '#f7fafc',
        border: '1px solid var(--gray-300)', borderRadius: 8, fontFamily: 'monospace', fontSize: '1.05rem',
        display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: 8, textAlign: 'center',
      }}>
        {codes.map(c => <li key={c}>{c}</li>)}
      </ul>
      <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={copy}>
          {copied ? `✅ ${t('mfa.codes_copied')}` : `📋 ${t('mfa.codes_copy')}`}
        </button>
        <button type="button" className="btn btn-secondary" style={{ width: 'auto' }} onClick={download}>
          ⬇️ {t('mfa.codes_download')}
        </button>
      </div>
      <label style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 12, fontSize: '.9rem' }}>
        <input type="checkbox" checked={kept} onChange={e => setKept(e.target.checked)} />
        {t('mfa.codes_kept')}
      </label>
      <button type="button" className="btn btn-primary" disabled={!kept} onClick={onDone}>
        {t('mfa.codes_done')}
      </button>
    </div>
  )
}
