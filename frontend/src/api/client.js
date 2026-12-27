const configuredBaseUrl = import.meta.env?.VITE_API_BASE_URL

export const API_BASE_URL = configuredBaseUrl || 'http://localhost:8000'

let accessToken = null
let refreshHandler = null
let refreshPromise = null

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'api_error' } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

export function setAccessToken(token) { accessToken = token || null }
export function clearAccessToken() { accessToken = null }
export function getAccessToken() { return accessToken }
export function setRefreshHandler(handler) { refreshHandler = typeof handler === 'function' ? handler : null }

function safeErrorForStatus(status) {
  if (status === 400) return 'The request could not be completed.'
  if (status === 401) return 'Authentication is required.'
  if (status === 403) return 'You do not have permission to perform this action.'
  if (status === 404) return 'The requested resource was not found.'
  if (status === 409) return 'The request conflicts with existing data.'
  if (status === 413) return 'The uploaded file is too large.'
  if (status === 415) return 'The uploaded file type is not supported.'
  if (status === 422) return 'Some submitted fields are invalid.'
  if (status === 429) return 'Too many requests. Please try again later.'
  if (status >= 500) return 'The service is temporarily unavailable.'
  return 'The request could not be completed.'
}

function isAuthenticationRequest(path) { return path.startsWith('/api/auth/') }

async function parseResponse(response, responseType) {
  if (responseType === 'blob') return response.blob()
  if (response.status === 204) return null
  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) return response.json()
  return response.text()
}

async function throwResponseError(response) {
  // Do not copy server response bodies into UI-facing errors.
  throw new ApiError(safeErrorForStatus(response.status), {
    status: response.status,
    code: response.status === 401 ? 'authentication_required' : 'api_error',
  })
}

async function refreshOnce() {
  if (!refreshHandler) throw new ApiError('Your session has expired.', { status: 401, code: 'session_expired' })
  if (!refreshPromise) {
    refreshPromise = Promise.resolve()
      .then(() => refreshHandler())
      .finally(() => { refreshPromise = null })
  }
  const refreshedToken = await refreshPromise
  if (!refreshedToken) throw new ApiError('Your session has expired.', { status: 401, code: 'session_expired' })
  return refreshedToken
}

export async function request(path, options = {}) {
  const {
    method = 'GET', body, headers = {}, authenticated = true,
    responseType = 'json', includeResponseHeaders = false, skipRefresh = false, signal, _retried = false,
  } = options
  const requestHeaders = new Headers(headers)
  let requestBody = body
  if (body !== undefined && body !== null && !(body instanceof FormData) && typeof body !== 'string' && !requestHeaders.has('Content-Type')) {
    requestHeaders.set('Content-Type', 'application/json')
    requestBody = JSON.stringify(body)
  }
  if (authenticated && accessToken) requestHeaders.set('Authorization', `Bearer ${accessToken}`)

  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { method, headers: requestHeaders, body: requestBody, signal })
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError('Unable to connect to the MaternalAI service.', { code: 'network_error' })
  }

  if (response.status === 401 && authenticated && !skipRefresh && !_retried && !isAuthenticationRequest(path)) {
    try { await refreshOnce() } catch (refreshError) {
      clearAccessToken()
      throw refreshError
    }
    return request(path, { ...options, _retried: true })
  }
  if (!response.ok) await throwResponseError(response)
  const data = await parseResponse(response, responseType)
  return includeResponseHeaders ? { data, headers: response.headers, status: response.status } : data
}

export const apiClient = { request, setAccessToken, clearAccessToken, getAccessToken, setRefreshHandler }
