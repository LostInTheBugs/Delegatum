import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import VaultGate from './VaultGate'
import type { ReactNode } from 'react'

export default function ProtectedRoute({ children }: { children: ReactNode }) {
  const { token, user } = useAuth()
  const location = useLocation()

  if (!token) return <Navigate to="/login" replace />
  // MFA obligatoire pour les admins et le bureau : seule la page de compte reste accessible
  if (user?.mfa_setup_required && location.pathname !== '/settings') return <Navigate to="/settings" replace />

  return <VaultGate>{children}</VaultGate>
}
