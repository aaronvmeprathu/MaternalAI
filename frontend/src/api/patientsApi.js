import { request } from './client.js'

export function createPatient({ patient_reference: patientReference, display_name: displayName } = {}) {
  const cleanedDisplayName = typeof displayName === 'string' ? displayName.trim() : displayName
  return request('/api/patients', {
    method: 'POST',
    body: { patient_reference: patientReference, ...(cleanedDisplayName ? { display_name: cleanedDisplayName } : {}) },
  })
}

export function listPatients({ limit = 50, offset = 0, search = '' } = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (search.trim()) params.set('search', search.trim())
  return request(`/api/patients?${params.toString()}`)
}

export function getPatient(patientId) {
  return request(`/api/patients/${encodeURIComponent(patientId)}`)
}

export function updatePatient(patientId, { patient_reference: patientReference, display_name: displayName } = {}) {
  const body = {}
  if (patientReference !== undefined) body.patient_reference = patientReference
  if (displayName !== undefined) body.display_name = displayName
  return request(`/api/patients/${encodeURIComponent(patientId)}`, { method: 'PATCH', body })
}

export function archivePatient(patientId) {
  return request(`/api/patients/${encodeURIComponent(patientId)}`, { method: 'DELETE' })
}
