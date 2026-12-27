import { useCallback, useEffect, useState } from 'react'
import * as patientsApi from '../api/patientsApi.js'
import './PatientManagement.css'

const PAGE_SIZE = 8

function emptyForm() {
  return { patient_reference: '', display_name: '' }
}

function notifyPatientChange(patientId, archived = false) {
  window.dispatchEvent(new CustomEvent('maternalai:patients-changed', { detail: { patientId, archived } }))
}

function formatDate(value) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
}

function PatientForm({ form, setForm, onSubmit, onCancel, isSaving, editing }) {
  return (
    <form className="patient-form" onSubmit={onSubmit}>
      <div className="patient-form-heading">
        <div>
          <span className="section-kicker">{editing ? 'Patient details' : 'New patient'}</span>
          <h4>{editing ? 'Update patient information' : 'Register a patient'}</h4>
        </div>
        <span className="secure-pill">No ownership changes</span>
      </div>
      <label htmlFor="patient-reference">Patient reference <span aria-hidden="true">*</span></label>
      <input id="patient-reference" value={form.patient_reference} onChange={(event) => setForm((current) => ({ ...current, patient_reference: event.target.value }))} maxLength={128} required />
      <label htmlFor="patient-display-name">Display name <span className="optional-label">optional</span></label>
      <input id="patient-display-name" value={form.display_name} onChange={(event) => setForm((current) => ({ ...current, display_name: event.target.value }))} maxLength={160} />
      <div className="patient-form-actions">
        {onCancel && <button type="button" className="quiet-button" onClick={onCancel}>Cancel</button>}
        <button type="submit" className="primary-button" disabled={isSaving}>{isSaving ? 'Saving…' : editing ? 'Save changes' : 'Create patient'}</button>
      </div>
    </form>
  )
}

export default function PatientManagement() {
  const [patients, setPatients] = useState([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [selectedPatient, setSelectedPatient] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [isCreating, setIsCreating] = useState(false)
  const [isLoading, setIsLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [isArchiving, setIsArchiving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadPatients = useCallback(async ({ requestOffset = offset, requestSearch = search } = {}) => {
    setIsLoading(true)
    setError('')
    try {
      const response = await patientsApi.listPatients({ limit: PAGE_SIZE, offset: requestOffset, search: requestSearch })
      setPatients(response.patients)
      setTotal(response.total)
    } catch (loadError) {
      setError(loadError.message || 'Unable to load patients.')
    } finally {
      setIsLoading(false)
    }
  }, [offset, search])

  // oxlint-disable-next-line react-hooks(set-state-in-effect)
  useEffect(() => { loadPatients() }, [loadPatients])

  const refreshAfterChange = async (message, patientId, archived = false) => {
    setSelectedPatient(null)
    setIsCreating(false)
    setForm(emptyForm())
    setNotice(message)
    await loadPatients()
    notifyPatientChange(patientId, archived)
  }

  const submitForm = async (event) => {
    event.preventDefault()
    setIsSaving(true)
    setError('')
    setNotice('')
    const payload = {
      patient_reference: form.patient_reference.trim(),
      display_name: form.display_name.trim() || undefined,
    }
    try {
      if (selectedPatient) {
        await patientsApi.updatePatient(selectedPatient.id, payload)
        await refreshAfterChange('Patient details updated.', selectedPatient.id)
      } else {
        const createdPatient = await patientsApi.createPatient(payload)
        setOffset(0)
        setSearch('')
        setSearchInput('')
        setIsCreating(false)
        setForm(emptyForm())
        setNotice('Patient created.')
        await loadPatients({ requestOffset: 0, requestSearch: '' })
        notifyPatientChange(createdPatient.id)
      }
    } catch (saveError) {
      setError(saveError.message || 'Unable to save patient.')
    } finally {
      setIsSaving(false)
    }
  }

  const openPatient = async (patient) => {
    setError('')
    setNotice('')
    try {
      const details = await patientsApi.getPatient(patient.id)
      setSelectedPatient(details)
      setIsCreating(false)
      setForm({ patient_reference: details.patient_reference, display_name: details.display_name || '' })
    } catch (detailError) {
      setError(detailError.message || 'Unable to load patient details.')
    }
  }

  const archiveSelected = async () => {
    if (!selectedPatient || !window.confirm('Archive this patient? This deactivates the record and is not permanent deletion.')) return
    setIsArchiving(true)
    setError('')
    setNotice('')
    try {
      const patientId = selectedPatient.id
      await patientsApi.archivePatient(patientId)
      await refreshAfterChange('Patient archived. The record is no longer active.', patientId, true)
    } catch (archiveError) {
      setError(archiveError.message || 'Unable to archive patient.')
    } finally {
      setIsArchiving(false)
    }
  }

  const applySearch = (event) => {
    event.preventDefault()
    setOffset(0)
    setSearch(searchInput)
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1

  return (
    <section className="panel patient-management" id="patients">
      <div className="patient-management-heading">
        <div>
          <span className="section-kicker">Module 6 · Patient management</span>
          <h3>Patient workspace</h3>
          <p>Manage the patient records you are authorized to access, then open the report workspace to add documents.</p>
        </div>
        <button type="button" className="dark-button" onClick={() => { setIsCreating(true); setSelectedPatient(null); setForm(emptyForm()); setError(''); setNotice('') }}>New patient</button>
      </div>

      <div className="patient-toolbar">
        <form className="patient-search" onSubmit={applySearch}>
          <label htmlFor="patient-search">Search by patient reference</label>
          <div><input id="patient-search" value={searchInput} onChange={(event) => setSearchInput(event.target.value)} maxLength={128} placeholder="e.g. ANC-001" /><button type="submit" className="quiet-button">Search</button></div>
        </form>
        <span className="patient-count">{total} active {total === 1 ? 'patient' : 'patients'}</span>
      </div>

      {error && <div className="error-box" role="alert">{error}</div>}
      {notice && <div className="success-box" role="status">{notice}</div>}

      {(isCreating || selectedPatient) && <PatientForm form={form} setForm={setForm} onSubmit={submitForm} onCancel={() => { setIsCreating(false); setSelectedPatient(null); setForm(emptyForm()) }} isSaving={isSaving} editing={Boolean(selectedPatient)} />}

      {selectedPatient && <div className="patient-detail-card"><div><span className="card-label">Selected patient</span><strong>{selectedPatient.patient_reference}</strong><small>{selectedPatient.display_name || 'No display name'} · Created {formatDate(selectedPatient.created_at)}</small></div><div className="patient-detail-actions"><span className="active-pill">{selectedPatient.is_active ? 'Active' : 'Archived'}</span><button type="button" className="danger-button" onClick={archiveSelected} disabled={isArchiving || !selectedPatient.is_active}>{isArchiving ? 'Archiving…' : 'Archive patient'}</button></div></div>}

      {isLoading ? <div className="patient-empty">Loading patients…</div> : patients.length === 0 ? <div className="patient-empty"><strong>{search ? 'No matching patients' : 'No patients yet'}</strong><span>{search ? 'Try another reference.' : 'Create a patient to begin the workspace.'}</span></div> : <div className="patient-list">{patients.map((patient) => <button type="button" className="patient-row" key={patient.id} onClick={() => openPatient(patient)}><span className="patient-row-reference">{patient.patient_reference}</span><span className="patient-row-name">{patient.display_name || 'No display name'}</span><span className="patient-row-date">{formatDate(patient.created_at)}</span><span className="patient-row-status">{patient.is_active ? 'Active' : 'Archived'}</span></button>)}</div>}

      <div className="patient-pagination"><span>Page {currentPage} of {totalPages}</span><div><button type="button" className="quiet-button" disabled={offset === 0 || isLoading} onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}>Previous</button><button type="button" className="quiet-button" disabled={offset + PAGE_SIZE >= total || isLoading} onClick={() => setOffset((value) => value + PAGE_SIZE)}>Next</button></div></div>
    </section>
  )
}
