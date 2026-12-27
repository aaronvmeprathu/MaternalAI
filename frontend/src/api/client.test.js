import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { API_BASE_URL, ApiError, clearAccessToken, getAccessToken, request, setAccessToken, setRefreshHandler } from './client.js'
import * as authApi from './authApi.js'

const jsonResponse = (body, status = 200, headers = { 'content-type': 'application/json' }) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers(headers),
  json: async () => body,
  text: async () => JSON.stringify(body),
  blob: async () => new Blob([JSON.stringify(body)], { type: 'application/json' }),
})

test.afterEach(() => {
  clearAccessToken()
  setRefreshHandler(null)
  delete globalThis.fetch
})

test('uses the configured development API base URL fallback', () => {
  assert.equal(API_BASE_URL, 'http://localhost:8000')
})

test('adds the bearer token to authenticated requests and serializes JSON', async () => {
  setAccessToken('access-token')
  let captured
  globalThis.fetch = async (url, options) => {
    captured = { url, options }
    return jsonResponse({ ok: true })
  }

  await request('/api/auth/me', { method: 'POST', body: { check: true } })
  assert.equal(captured.url, 'http://localhost:8000/api/auth/me')
  assert.equal(captured.options.headers.get('Authorization'), 'Bearer access-token')
  assert.equal(captured.options.headers.get('Content-Type'), 'application/json')
})

test('does not set Content-Type manually for FormData', async () => {
  let captured
  globalThis.fetch = async (_url, options) => {
    captured = options
    return jsonResponse({ ok: true })
  }
  const form = new FormData()
  form.append('file', new Blob(['synthetic']), 'report.pdf')
  await request('/api/upload', { method: 'POST', body: form })
  assert.equal(captured.headers.has('Content-Type'), false)
})

test('refreshes once and replays concurrent requests with one refresh operation', async () => {
  setAccessToken('expired-token')
  let refreshCount = 0
  let requestCount = 0
  setRefreshHandler(async () => {
    refreshCount += 1
    await new Promise((resolve) => setTimeout(resolve, 5))
    setAccessToken('rotated-token')
    return 'rotated-token'
  })
  globalThis.fetch = async (_url, options) => {
    requestCount += 1
    if (options.headers.get('Authorization') === 'Bearer expired-token') return jsonResponse({}, 401)
    return jsonResponse({ ok: true })
  }

  const results = await Promise.all([request('/api/one'), request('/api/two')])
  assert.deepEqual(results, [{ ok: true }, { ok: true }])
  assert.equal(refreshCount, 1)
  assert.equal(requestCount, 4)
})

test('does not refresh authentication endpoints or retry a request more than once', async () => {
  let refreshCount = 0
  let requestCount = 0
  setRefreshHandler(async () => { refreshCount += 1; return 'new-token' })
  globalThis.fetch = async () => { requestCount += 1; return jsonResponse({}, 401) }

  await assert.rejects(() => request('/api/auth/me'), (error) => error instanceof ApiError && error.status === 401)
  assert.equal(refreshCount, 0)
  assert.equal(requestCount, 1)

  setAccessToken('expired-token')
  await assert.rejects(() => request('/api/protected'), (error) => error instanceof ApiError && error.status === 401)
  assert.equal(refreshCount, 1)
  assert.equal(requestCount, 3)
})

test('treats permission failures as authorization errors without refreshing', async () => {
  let refreshCount = 0
  setRefreshHandler(async () => { refreshCount += 1; return 'new-token' })
  globalThis.fetch = async () => jsonResponse({}, 403)
  await assert.rejects(() => request('/api/protected'), (error) => {
    assert.equal(error.status, 403)
    assert.equal(error.message, 'You do not have permission to perform this action.')
    return true
  })
  assert.equal(refreshCount, 0)
})

test('clears the access token when refresh fails', async () => {
  setAccessToken('expired-token')
  setRefreshHandler(async () => { throw new ApiError('Refresh rejected.', { status: 401 }) })
  globalThis.fetch = async () => jsonResponse({}, 401)
  await assert.rejects(() => request('/api/protected'), (error) => error.status === 401)
  assert.equal(getAccessToken(), null)
})

test('auth API sends the exact login, refresh, logout and current-user contracts', async () => {
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options, body: options.body ? JSON.parse(options.body) : undefined })
    return jsonResponse({ access_token: 'a', refresh_token: 'r', token_type: 'bearer', expires_in: 900 })
  }

  await authApi.login('clinician@example.test', 'long-password')
  await authApi.refresh('refresh-token')
  await authApi.logout('refresh-token')
  await authApi.getCurrentUser()
  assert.deepEqual(calls.map((call) => call.url), [
    'http://localhost:8000/api/auth/login',
    'http://localhost:8000/api/auth/refresh',
    'http://localhost:8000/api/auth/logout',
    'http://localhost:8000/api/auth/me',
  ])
  assert.deepEqual(calls[0].body, { email: 'clinician@example.test', password: 'long-password' })
  assert.deepEqual(calls[1].body, { refresh_token: 'refresh-token' })
})

test('auth API normalizes invalid credentials without exposing server details', async () => {
  globalThis.fetch = async () => jsonResponse({ detail: 'internal authentication detail' }, 401)
  await assert.rejects(() => authApi.login('person@example.test', 'wrong-password'), (error) => {
    assert.equal(error.message, 'Invalid email or password.')
    assert.equal(error.message.includes('internal'), false)
    return true
  })
})

test('authentication code does not use browser persistence APIs', async () => {
  const [clientSource, authSource] = await Promise.all([
    readFile(new URL('./client.js', import.meta.url), 'utf8'),
    readFile(new URL('../auth/AuthContext.jsx', import.meta.url), 'utf8'),
  ])
  assert.equal(/localStorage|sessionStorage|document\.cookie/.test(`${clientSource}${authSource}`), false)
})

test('existing OCR, extraction and processing endpoints remain in the workspace', async () => {
  const appSource = await readFile(new URL('../App.jsx', import.meta.url), 'utf8')
  assert.match(appSource, /\/api\/ocr/)
  assert.match(appSource, /\/api\/extraction/)
  assert.match(appSource, /\/api\/processing/)
})
