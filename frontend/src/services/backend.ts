import type { UserSession } from '../types/auth'

const SESSION_KEY = 's7.pulse.session'

export function getApiToken(): string | undefined {
  try {
    const value = localStorage.getItem(SESSION_KEY) ?? sessionStorage.getItem(SESSION_KEY)
    return value ? (JSON.parse(value) as Partial<UserSession>).accessToken : undefined
  } catch {
    return undefined
  }
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getApiToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response
  try {
    response = await fetch(`/api${path}`, { ...init, headers })
  } catch {
    throw new Error('Could not reach the backend. Start the API server and try again.')
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const detail = payload?.detail
    const message = typeof detail === 'string' ? detail : `Backend request failed (${response.status}).`
    throw new Error(message)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export interface AuthResponse {
  accessToken: string
  user: Pick<UserSession, 'name' | 'email' | 'organization'>
}

export async function authenticate(
  mode: 'sign-in' | 'sign-up',
  input: { email: string; password: string; name?: string; organization?: string }
): Promise<AuthResponse> {
  return apiRequest<AuthResponse>(`/auth/${mode === 'sign-in' ? 'login' : 'signup'}`, {
    method: 'POST',
    body: JSON.stringify(input),
  })
}
