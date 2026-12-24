import { createContext, useContext, useState, useCallback, useEffect, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import * as api from '../api/client'

interface User {
  id: number; email: string; first_name: string; last_name: string; full_name: string
  avatar_url: string | null
  delegue_status: string; delegue_role: string; role: string
  totp_enabled: boolean
  mfa_setup_required?: boolean
  is_delegue_securite_sante: boolean; is_delegue_egalite: boolean
  account_type: string
}

interface Organization {
  id: number; name: string; slug: string; company_name: string | null
  country: string; employee_count: number; mandate_end_date: string | null; required_titulaires: number
  weekly_credit_hours: number | null
  enabled_modules: string[]
  instance_profile?: string
  instance_domains?: string[]
  logo_data: string | null
  contact_email: string | null
  contact_phone: string | null
  contact_hours: string | null
}

/** True si l'instance couvre le domaine donné (rétrocompat : aucun filtre → true). */
export function hasDomain(org: Organization | null, domain: string): boolean {
  if (!org) return true
  if (!org.instance_domains || org.instance_domains.length === 0) return true
  return org.instance_domains.includes(domain)
}

/** True si le module est actif pour l'organisation (défaut : tous actifs). */
export function hasModule(org: Organization | null, module: string): boolean {
  if (!org) return true
  if (!org.enabled_modules || org.enabled_modules.length === 0) return true
  return org.enabled_modules.includes(module)
}

interface AuthState { user: User | null; organization: Organization | null; token: string | null }

interface AuthContextType extends AuthState {
  setAuth: (token: string, user: User, org: Organization) => void
  logout: () => void; fetchDashboard: () => Promise<void>
  loading: boolean; error: string | null; setError: (msg: string | null) => void
}

const AuthContext = createContext<AuthContextType | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(() => {
    const token = localStorage.getItem('token')
    return { user: null, organization: null, token }
  })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const navigate = useNavigate()

  const setAuth = useCallback((token: string, user: User, org: Organization) => {
    localStorage.setItem('token', token)
    setState({ token, user, organization: org })
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('token')
    setState({ token: null, user: null, organization: null })
    navigate('/')
  }, [navigate])

  const fetchDashboard = useCallback(async () => {
    setLoading(true)
    try {
      const dash = await api.getDashboard()
      setState({ token: localStorage.getItem('token'), user: dash.user, organization: dash.organization })
    } catch { logout() }
    finally { setLoading(false) }
  }, [logout])

  // Recharger le profil au montage quand un token existe (reload direct d'une
  // page protégée, navigation par URL) — sinon user reste null et la nav perd
  // les liens admin / les pages protégées par rôle redirigent à tort.
  useEffect(() => {
    const token = localStorage.getItem('token')
    if (token && state.user === null) {
      fetchDashboard()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <AuthContext.Provider value={{ ...state, setAuth, logout, fetchDashboard, loading, error, setError }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be inside AuthProvider')
  return ctx
}
