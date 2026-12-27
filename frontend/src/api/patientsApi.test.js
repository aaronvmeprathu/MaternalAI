import test from 'node:test'
import assert from 'node:assert/strict'
import { clearAccessToken, setAccessToken } from './client.js'
import * as patientsApi from './patientsApi.js'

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

test('lists patients with supported pagination and search parameters', async () => {
  setAccessToken('patient-token')
  let captured
  globalThis.fetch = async (url, options) => {
    captured = { url, options }
    return jsonResponse({ patients: [], total: 0, limit: 8, offset: 16 })
  }

  await patientsApi.listPatients({ limit: 8, offset: 16, search: ' ANC-001 ' })
  assert.equal(captured.url, 'http://localhost:8000/api/patients?limit=8&offset=16&search=ANC-001')
  assert.equal(captured.options.headers.get('Authorization'), 'Bearer patient-token')
})

test('uses the exact patient create, detail, update and archive contracts', async () => {
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, method: options.method, body: options.body ? JSON.parse(options.body) : null })
    return options.method === 'DELETE' ? { ...jsonResponse(null), status: 200 } : jsonResponse({ id: 'patient-1' })
  }

  await patientsApi.createPatient({ patient_reference: 'ANC-001', display_name: 'Synthetic Patient' })
  await patientsApi.getPatient('patient/1')
  await patientsApi.updatePatient('patient-1', { patient_reference: 'ANC-002', display_name: '' })
  await patientsApi.archivePatient('patient-1')

  assert.deepEqual(calls, [
    { url: 'http://localhost:8000/api/patients', method: 'POST', body: { patient_reference: 'ANC-001', display_name: 'Synthetic Patient' } },
    { url: 'http://localhost:8000/api/patients/patient%2F1', method: 'GET', body: null },
    { url: 'http://localhost:8000/api/patients/patient-1', method: 'PATCH', body: { patient_reference: 'ANC-002', display_name: '' } },
    { url: 'http://localhost:8000/api/patients/patient-1', method: 'DELETE', body: null },
  ])
})

test('omits an empty optional display name on create', async () => {
  let body
  globalThis.fetch = async (_url, options) => {
    body = JSON.parse(options.body)
    return jsonResponse({ id: 'patient-1' }, 201)
  }
  await patientsApi.createPatient({ patient_reference: 'ANC-003', display_name: '   ' })
  assert.deepEqual(body, { patient_reference: 'ANC-003' })
})
