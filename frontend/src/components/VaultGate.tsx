import type { ReactNode } from 'react'
import { useVault } from '../hooks/useVault'
import VaultUnlock from './VaultUnlock'

/**
 * Affiche le déverrouillage par-dessus la page quand le coffre est verrouillé,
 * ou tant qu'un nouveau mot de passe n'a pas été choisi après une récupération.
 * La page reste montée : une saisie en cours n'est pas perdue.
 */
export default function VaultGate({ children }: { children: ReactNode }) {
  const { status, needsNewPassword } = useVault()
  return (
    <>
      {children}
      {(status === 'locked' || needsNewPassword) && <VaultUnlock />}
    </>
  )
}
