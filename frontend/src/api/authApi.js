import { ApiError, request } from './client.js'

export function login(email, password) {
  return request('/api/auth/login', { method: 'POST', body: { email, password }, authenticated: false, skipRefresh: true })
    .catch((error) => {
      if (error?.status === 401) throw new ApiError('Invalid email or password.', { status: 401, code: 'invalid_credentials' })
      throw error
    })
}

export function register({ email, password, display_name: displayName } = {}) {
  return request('/api/auth/register', {
    method: 'POST', body: { email, password, ...(displayName ? { display_name: displayName } : {}) }, authenticated: false, skipRefresh: true,
  })
}

export function refresh(refreshToken) {
  return request('/api/auth/refresh', { method: 'POST', body: { refresh_token: refreshToken }, authenticated: false, skipRefresh: true })
}

export function logout(refreshToken) {
  return request('/api/auth/logout', { method: 'POST', body: { refresh_token: refreshToken }, authenticated: false, skipRefresh: true })
}

export function getCurrentUser() { return request('/api/auth/me') }
