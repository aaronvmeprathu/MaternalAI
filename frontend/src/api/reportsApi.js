import { request } from './client.js'

export function uploadReport(patientId, file) {
  const body = new FormData()
  body.append('file', file)
  return request(`/api/patients/${encodeURIComponent(patientId)}/reports`, { method: 'POST', body })
}

export function listReports(patientId, { limit = 50, offset = 0, includeArchived = false } = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
    include_archived: String(Boolean(includeArchived)),
  })
  return request(`/api/patients/${encodeURIComponent(patientId)}/reports?${params.toString()}`)
}

export function getReport(reportId) {
  return request(`/api/reports/${encodeURIComponent(reportId)}`)
}

export function downloadReport(reportId) {
  return request(`/api/reports/${encodeURIComponent(reportId)}/download`, {
    responseType: 'blob',
    includeResponseHeaders: true,
  })
}

export function archiveReport(reportId) {
  return request(`/api/reports/${encodeURIComponent(reportId)}`, { method: 'DELETE' })
}
