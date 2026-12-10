import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { useVault } from '../hooks/useVault'
import VaultUnlock from './VaultUnlock'
import type { ReactNode } from 'react'

export default function ProtectedRoute({ children }: { children: ReactNode }) {
  const { token, user } = useAuth()
  const { status } = useVault()
  const location = useLocation()

  if (!token) return <Navigate to="/login" replace />
  // MFA obligatoire pour les admins et le bureau : seule la page de compte reste accessible
  if (user?.mfa_setup_required && location.pathname !== '/settings') return <Navigate to="/settings" replace />

  // If vault is locked, show the unlock overlay on top of everything
  if (status === 'locked') {
    return (
      <>
        {children}
        <VaultUnlock />
      </>
    )
  }

  return <>{children}</>
}
