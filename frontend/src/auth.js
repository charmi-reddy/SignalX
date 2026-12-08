const domain = import.meta.env.VITE_COGNITO_DOMAIN
const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID
const redirect = import.meta.env.VITE_COGNITO_REDIRECT_URL

function base64url(bytes) {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

async function pkceChallenge(verifier) {
  const data = new TextEncoder().encode(verifier)
  return base64url(new Uint8Array(await crypto.subtle.digest('SHA-256', data)))
}

export async function signIn() {
  const random = crypto.getRandomValues(new Uint8Array(32))
  const verifier = base64url(random)
  const challenge = await pkceChallenge(verifier)
  const state = base64url(crypto.getRandomValues(new Uint8Array(24)))

  sessionStorage.setItem('signalx_pkce', verifier)
  sessionStorage.setItem('signalx_state', state)

  const url = new URL(`https://${domain}/oauth2/authorize`)
  url.search = new URLSearchParams({
    client_id: clientId,
    response_type: 'code',
    scope: 'openid email profile',
    redirect_uri: redirect,
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256'
  }).toString()

  window.location.assign(url.toString())
}

export async function finishSignIn() {
  const params = new URLSearchParams(window.location.search)
  const code = params.get('code')
  if (!code) return

  const state = params.get('state')
  const savedState = sessionStorage.getItem('signalx_state')
  const verifier = sessionStorage.getItem('signalx_pkce')

  if (!state || state !== savedState || !verifier) {
    throw new Error('Cognito sign-in state check failed. Please sign in again.')
  }

  const response = await fetch(`https://${domain}/oauth2/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'authorization_code',
      client_id: clientId,
      code,
      redirect_uri: redirect,
      code_verifier: verifier
    })
  })

  if (!response.ok) throw new Error('Cognito token exchange failed.')
  const tokens = await response.json()

  sessionStorage.setItem('signalx_id_token', tokens.id_token)
  sessionStorage.setItem('signalx_access_token', tokens.access_token)
  sessionStorage.setItem('signalx_expires', String(Date.now() + tokens.expires_in * 1000))
  sessionStorage.removeItem('signalx_pkce')
  sessionStorage.removeItem('signalx_state')

  window.history.replaceState({}, document.title, window.location.pathname)
}

export function getCurrentUser() {
  const token = sessionStorage.getItem('signalx_id_token')
  const expires = Number(sessionStorage.getItem('signalx_expires') || 0)
  if (!token || Date.now() >= expires) return null

  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return { email: payload.email || payload.username || 'Signed-in user', sub: payload.sub }
  } catch {
    return null
  }
}

export function getIdToken() {
  return sessionStorage.getItem('signalx_id_token')
}

export function signOut() {
  sessionStorage.removeItem('signalx_id_token')
  sessionStorage.removeItem('signalx_access_token')
  sessionStorage.removeItem('signalx_expires')

  const url = new URL(`https://${domain}/logout`)
  url.search = new URLSearchParams({
    client_id: clientId,
    logout_uri: redirect
  }).toString()
  window.location.assign(url.toString())
}

export function getAccessToken() {
  const expires = Number(sessionStorage.getItem('signalx_expires') || 0)
  if (Date.now() >= expires) return null
  return sessionStorage.getItem('signalx_access_token')
}
