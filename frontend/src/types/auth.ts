export type AuthMode = 'sign-in' | 'sign-up'

export type AuthMethod = 'password' | 'sso' | 'passkey'

/** User profile and API access token for the active session. */
export interface UserSession {
  name: string
  email: string
  organization: string
  method: AuthMethod
  accessToken?: string
}
