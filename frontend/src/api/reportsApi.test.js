import test from 'node:test'
import assert from 'node:assert/strict'
import { clearAccessToken, setAccessToken } from './client.js'
import * as reportsApi from './reportsApi.js'

const jsonResponse = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers({ 'content-type': 'application/json' }),
  json: async () => body,
  text: async () => JSON.stringify(body),
})

test.afterEach(() => {
  clearAccessToken()
  delete globalThis.fetch
})

test('uploads a report as multipart data without manually setting Content-Type', async () => {
  setAccessToken('report-token')
  let captured
  globalThis.fetch = async (url, options) => {
    captured = { url, options }
    return jsonResponse({ id: 'report-1' }, 201)
  }
  const file = new Blob(['synthetic pdf'], { type: 'application/pdf' })
  await reportsApi.uploadReport('patient/1', file)
  assert.equal(captured.url, 'http://localhost:8000/api/patients/patient%2F1/reports')
  assert.equal(captured.options.method, 'POST')
  assert.equal(captured.options.headers.get('Authorization'), 'Bearer report-token')
  assert.equal(captured.options.headers.has('Content-Type'), false)
  assert.equal(captured.options.body instanceof FormData, true)
})

test('lists reports using the supported archived query parameter', async () => {
  let capturedUrl
  globalThis.fetch = async (url) => {
    capturedUrl = url
    return jsonResponse({ reports: [], total: 0, limit: 50, offset: 0, include_archived: true })
  }
  await reportsApi.listReports('patient-1', { limit: 20, offset: 10, includeArchived: true })
  assert.equal(capturedUrl, 'http://localhost:8000/api/patients/patient-1/reports?limit=20&offset=10&include_archived=true')
})

test('retrieves metadata, downloads a blob with response headers and archives safely', async () => {
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, method: options.method })
    if (url.endsWith('/download')) {
      return {
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'application/pdf', 'content-disposition': 'attachment; filename="report.pdf"' }),
        blob: async () => new Blob(['synthetic']),
      }
    }
    return jsonResponse({ id: 'report-1', status: 'archived' })
  }
  const metadata = await reportsApi.getReport('report/1')
  const download = await reportsApi.downloadReport('report/1')
  await reportsApi.archiveReport('report/1')
  assert.deepEqual(metadata, { id: 'report-1', status: 'archived' })
  assert.equal(download.data instanceof Blob, true)
  assert.equal(download.headers.get('content-disposition').includes('report.pdf'), true)
  assert.deepEqual(calls, [
    { url: 'http://localhost:8000/api/reports/report%2F1', method: 'GET' },
    { url: 'http://localhost:8000/api/reports/report%2F1/download', method: 'GET' },
    { url: 'http://localhost:8000/api/reports/report%2F1', method: 'DELETE' },
  ])
})

test('report UI is role-gated and does not expose storage details', async () => {
  const appSource = await (await import('node:fs/promises')).readFile(new URL('../App.jsx', import.meta.url), 'utf8')
  const reportSource = await (await import('node:fs/promises')).readFile(new URL('../components/ReportManagement.jsx', import.meta.url), 'utf8')
  assert.match(appSource, /canManagePatients && <ReportManagement \/>/)
  assert.match(appSource, /Patient management is restricted/)
  assert.doesNotMatch(reportSource, /storage_key|absolute filesystem path/i)
})
