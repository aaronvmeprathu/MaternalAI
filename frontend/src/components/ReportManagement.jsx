import { useCallback, useEffect, useRef, useState } from 'react'
import * as patientsApi from '../api/patientsApi.js'
import * as reportsApi from '../api/reportsApi.js'
import './ReportManagement.css'

const PAGE_SIZE = 8
const MAX_UPLOAD_SIZE = 15 * 1024 * 1024
const ACCEPTED_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg']
const ACCEPTED_TYPES = ['application/pdf', 'image/png', 'image/jpeg']

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function formatDate(value) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

function safeDownloadFilename(value) {
  const withoutControls = String(value || '').split('').map((character) => {
    const code = character.charCodeAt(0)
    return code < 32 || code === 127 ? '_' : character
  }).join('')
  const cleaned = withoutControls.replace(/[\\/]/g, '_').replace(/[<>:"|?*]/g, '_').trim()
  return cleaned || 'medical-report'
}

function filenameFromHeaders(headers, fallback) {
  const contentDisposition = headers?.get('Content-Disposition') || headers?.get('content-disposition') || ''
  const utfMatch = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i)
  if (utfMatch) {
    try { return safeDownloadFilename(decodeURIComponent(utfMatch[1])) } catch { return safeDownloadFilename(fallback) }
  }
  const asciiMatch = contentDisposition.match(/filename="?([^";]+)"?/i)
  return safeDownloadFilename(asciiMatch?.[1] || fallback)
}

export default function ReportManagement() {
  const inputRef = useRef(null)
  const [patients, setPatients] = useState([])
  const [patientTotal, setPatientTotal] = useState(0)
  const [patientOffset, setPatientOffset] = useState(0)
  const [patientSearchInput, setPatientSearchInput] = useState('')
  const [patientSearch, setPatientSearch] = useState('')
  const [selectedPatient, setSelectedPatient] = useState(null)
  const [reports, setReports] = useState([])
  const [reportTotal, setReportTotal] = useState(0)
  const [includeArchived, setIncludeArchived] = useState(false)
  const [selectedReport, setSelectedReport] = useState(null)
  const [selectedFile, setSelectedFile] = useState(null)
  const [isLoadingPatients, setIsLoadingPatients] = useState(true)
  const [isLoadingReports, setIsLoadingReports] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const [isArchiving, setIsArchiving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadPatients = useCallback(async () => {
    setIsLoadingPatients(true)
    try {
      const response = await patientsApi.listPatients({ limit: PAGE_SIZE, offset: patientOffset, search: patientSearch })
      setPatients(response.patients)
      setPatientTotal(response.total)
    } catch (loadError) {
      setError(loadError.message || 'Unable to load patients for report management.')
    } finally {
      setIsLoadingPatients(false)
    }
  }, [patientOffset, patientSearch])

  const loadReports = useCallback(async () => {
    if (!selectedPatient) {
      setReports([])
      setReportTotal(0)
      return
    }
    setIsLoadingReports(true)
    try {
      const response = await reportsApi.listReports(selectedPatient.id, { limit: 50, includeArchived })
      setReports(response.reports)
      setReportTotal(response.total)
    } catch (loadError) {
      setReports([])
      setReportTotal(0)
      setError(loadError.message || 'Unable to load reports.')
    } finally {
      setIsLoadingReports(false)
    }
  }, [selectedPatient, includeArchived])

  // oxlint-disable-next-line react-hooks(set-state-in-effect)
  useEffect(() => { loadPatients() }, [loadPatients])
  useEffect(() => {
    const handlePatientChange = (event) => {
      loadPatients()
      const changed = event.detail
      if (changed?.patientId !== selectedPatient?.id) return
      if (changed.archived) {
        setSelectedPatient(null)
        setSelectedReport(null)
        setReports([])
        setReportTotal(0)
      } else {
        patientsApi.getPatient(changed.patientId).then(setSelectedPatient).catch((loadError) => {
          setError(loadError.message || 'Unable to refresh the selected patient.')
        })
      }
    }
    window.addEventListener('maternalai:patients-changed', handlePatientChange)
    return () => window.removeEventListener('maternalai:patients-changed', handlePatientChange)
  }, [loadPatients, selectedPatient?.id])
  // oxlint-disable-next-line react-hooks(set-state-in-effect)
  useEffect(() => { loadReports() }, [loadReports])

  const selectPatient = (patient) => {
    setSelectedPatient(patient)
    setSelectedReport(null)
    setSelectedFile(null)
    setError('')
    setNotice('')
  }

  const chooseFile = (file) => {
    if (!file) return
    const extension = `.${file.name.split('.').pop()?.toLowerCase()}`
    if (!ACCEPTED_EXTENSIONS.includes(extension) || (file.type && !ACCEPTED_TYPES.includes(file.type))) {
      setSelectedFile(null)
      setError('Unsupported file type. Choose a PDF, PNG or JPEG report.')
      return
    }
    if (file.size === 0) {
      setSelectedFile(null)
      setError('The selected report is empty.')
      return
    }
    if (file.size > MAX_UPLOAD_SIZE) {
      setSelectedFile(null)
      setError('This report is larger than the 15 MB upload limit.')
      return
    }
    setSelectedFile(file)
    setError('')
    setNotice('')
  }

  const upload = async (event) => {
    event.preventDefault()
    if (!selectedPatient) { setError('Select a patient before uploading a report.'); return }
    if (!selectedFile) { setError('Choose a PDF, PNG or JPEG report first.'); return }
    setIsUploading(true)
    setError('')
    setNotice('')
    try {
      const patientId = selectedPatient.id
      await reportsApi.uploadReport(patientId, selectedFile)
      setSelectedFile(null)
      if (inputRef.current) inputRef.current.value = ''
      setNotice('Report uploaded. OCR is not started automatically.')
      await loadReports()
      window.dispatchEvent(new CustomEvent('maternalai:reports-changed', { detail: { patientId } }))
    } catch (uploadError) {
      setError(uploadError.message || 'Unable to upload the report.')
    } finally {
      setIsUploading(false)
    }
  }

  const showDetails = async (report) => {
    setError('')
    try { setSelectedReport(await reportsApi.getReport(report.id)) }
    catch (detailError) { setError(detailError.message || 'Unable to load report details.') }
  }

  const download = async (report) => {
    setError('')
    try {
      const response = await reportsApi.downloadReport(report.id)
      const filename = filenameFromHeaders(response.headers, report.original_filename)
      const url = URL.createObjectURL(response.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      setNotice('Report download started.')
    } catch (downloadError) {
      setError(downloadError.message || 'Unable to download the report.')
    }
  }

  const archive = async (report) => {
    if (!window.confirm('Archive this report? The private file will be retained and the report will leave the active list.')) return
    setIsArchiving(true)
    setError('')
    setNotice('')
    try {
      await reportsApi.archiveReport(report.id)
      setSelectedReport(null)
      setNotice('Report archived. Its private file was retained.')
      await loadReports()
      if (selectedPatient?.id) window.dispatchEvent(new CustomEvent('maternalai:reports-changed', { detail: { patientId: selectedPatient.id } }))
    } catch (archiveError) {
      setError(archiveError.message || 'Unable to archive the report.')
    } finally {
      setIsArchiving(false)
    }
  }

  const submitPatientSearch = (event) => {
    event.preventDefault()
    setPatientOffset(0)
    setPatientSearch(patientSearchInput)
  }
  const patientPages = Math.max(1, Math.ceil(patientTotal / PAGE_SIZE))
  const patientPage = Math.floor(patientOffset / PAGE_SIZE) + 1

  return (
    <section className="panel report-management" id="report-management">
      <div className="report-management-heading">
        <div><span className="section-kicker">Module 6 · Medical reports</span><h3>Report workspace</h3><p>Select an authorized patient to upload and manage private reports.</p></div>
        <span className="secure-pill">Private storage</span>
      </div>
      {error && <div className="error-box" role="alert">{error}</div>}
      {notice && <div className="success-box" role="status">{notice}</div>}
      <div className="report-layout">
        <aside className="report-patient-picker">
          <form className="patient-search" onSubmit={submitPatientSearch}>
            <label htmlFor="report-patient-search">Find a patient</label>
            <div><input id="report-patient-search" value={patientSearchInput} onChange={(event) => setPatientSearchInput(event.target.value)} placeholder="Patient reference" maxLength={128} /><button className="quiet-button" type="submit">Search</button></div>
          </form>
          {isLoadingPatients ? <div className="report-picker-empty">Loading patients…</div> : patients.length === 0 ? <div className="report-picker-empty">No accessible patients.</div> : <div className="report-patient-list">{patients.map((patient) => <button type="button" key={patient.id} className={`report-patient-option ${selectedPatient?.id === patient.id ? 'selected' : ''}`} onClick={() => selectPatient(patient)}><strong>{patient.patient_reference}</strong><small>{patient.display_name || 'No display name'}</small></button>)}</div>}
          <div className="report-picker-pagination"><span>{patientPage}/{patientPages}</span><div><button type="button" className="quiet-button" disabled={patientOffset === 0 || isLoadingPatients} onClick={() => setPatientOffset((value) => Math.max(0, value - PAGE_SIZE))}>‹</button><button type="button" className="quiet-button" disabled={patientOffset + PAGE_SIZE >= patientTotal || isLoadingPatients} onClick={() => setPatientOffset((value) => value + PAGE_SIZE)}>›</button></div></div>
        </aside>
        <div className="report-content">
          {!selectedPatient ? <div className="report-empty"><strong>Select a patient</strong><span>Reports will appear here after you choose an authorized patient.</span></div> : <>
            <div className="selected-patient-banner"><div><span className="card-label">Selected patient</span><strong>{selectedPatient.patient_reference}</strong><small>{selectedPatient.display_name || 'No display name'}</small></div><span className="active-pill">Active</span></div>
            <form className="report-upload-form" onSubmit={upload}><div className="report-upload-head"><div><span className="section-kicker">Upload report</span><h4>PDF, PNG or JPEG</h4><small>Maximum 15 MB. File content is validated by the backend.</small></div><span className="secure-pill">No automatic OCR</span></div><label className="report-file-picker" htmlFor="report-management-file"><input ref={inputRef} id="report-management-file" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" onChange={(event) => chooseFile(event.target.files?.[0])} /><span>{selectedFile ? selectedFile.name : 'Choose a report file'}</span><small>{selectedFile ? formatBytes(selectedFile.size) : 'Synthetic or de-identified files only'}</small></label><button type="submit" className="primary-button" disabled={isUploading}>{isUploading ? 'Uploading…' : 'Upload report'}</button></form>
            <div className="report-list-head"><div><span className="section-kicker">Report history</span><h4>{reportTotal} {reportTotal === 1 ? 'report' : 'reports'}</h4></div><label className="archived-toggle"><input type="checkbox" checked={includeArchived} onChange={(event) => setIncludeArchived(event.target.checked)} /> Include archived</label></div>
            {isLoadingReports ? <div className="report-empty">Loading reports…</div> : reports.length === 0 ? <div className="report-empty"><strong>{includeArchived ? 'No reports found' : 'No active reports'}</strong><span>Upload a validated report to begin.</span></div> : <div className="report-list">{reports.map((report) => <article className={`report-row ${report.status === 'archived' ? 'archived' : ''}`} key={report.id}><button type="button" className="report-row-main" onClick={() => showDetails(report)}><strong>{report.original_filename}</strong><span>{report.media_type} · {formatBytes(report.size_bytes)} · {formatDate(report.created_at)}</span></button><span className="report-status">{report.status}</span><div className="report-row-actions"><button type="button" className="quiet-button" onClick={() => download(report)} disabled={report.status === 'archived'}>Download</button><button type="button" className="quiet-button" onClick={() => archive(report)} disabled={report.status === 'archived' || isArchiving}>Archive</button></div></article>)}</div>}
            {selectedReport && <div className="report-detail"><div><span className="card-label">Report metadata</span><strong>{selectedReport.original_filename}</strong><small>{selectedReport.media_type} · {formatBytes(selectedReport.size_bytes)} · {formatDate(selectedReport.created_at)}</small></div><span className="active-pill">{selectedReport.status}</span></div>}
          </>}
        </div>
      </div>
    </section>
  )
}
