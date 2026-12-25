import { Navigate, useLocation } from 'react-router-dom'
import { useAuth, hasModule } from '../hooks/useAuth'
import VaultGate from './VaultGate'
import type { ReactNode } from 'react'

/**
 * Route protégée + garde de module : si le module est désactivé pour
 * l'organisation, redirige vers le dashboard (le backend renvoie aussi 403).
 */
export default function ModuleRoute({ module, children }: { module: string; children: ReactNode }) {
  const { token, organization, user } = useAuth()
  const location = useLocation()

  if (!token) return <Navigate to="/login" replace />
  if (user?.mfa_setup_required && location.pathname !== '/settings') return <Navigate to="/settings" replace />
  if (!hasModule(organization, module)) return <Navigate to="/dashboard" replace />

  // Réunions et PV : seul module dont le contenu est dans le coffre
  return module === 'meetings' ? <VaultGate>{children}</VaultGate> : <>{children}</>
}
