import { useEffect, useState } from 'react'
import { listPatients } from '../api/patientsApi.js'
import { listReports } from '../api/reportsApi.js'
import * as workflow from '../api/clinicalWorkflowApi.js'
import './ClinicalWorkflow.css'

const safe = (error) => error?.status === 409 ? 'This record changed. Reloaded state may be needed before retrying.' : (error?.message || 'The request could not be completed.')

export default function ClinicalWorkflow({ roles = [] }) {
  const clinician = roles.includes('clinician')
  const [patients, setPatients] = useState([]); const [patientId, setPatientId] = useState('')
  const [reports, setReports] = useState([]); const [reportId, setReportId] = useState(''); const [records, setRecords] = useState([])
  const [recordId, setRecordId] = useState(''); const [record, setRecord] = useState(null)
  const [corrections, setCorrections] = useState([]); const [verificationHistories, setVerificationHistories] = useState({})
  const [attempts, setAttempts] = useState([]); const [prediction, setPrediction] = useState(null); const [explanation, setExplanation] = useState(null)
  const [predictions, setPredictions] = useState([])
  const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [notice, setNotice] = useState('')
  const [edit, setEdit] = useState({}); const [reason, setReason] = useState('')

  useEffect(() => {
    let active = true
    const refreshPatients = () => listPatients({ limit: 100 }).then((r) => { if (active) setPatients(r.patients) }).catch((e) => { if (active) setError(safe(e)) })
    refreshPatients()
    window.addEventListener('maternalai:patients-changed', refreshPatients)
    return () => { active = false; window.removeEventListener('maternalai:patients-changed', refreshPatients) }
  }, [])
  useEffect(() => {
    if (!patientId) return undefined
    let active = true
    const refreshReports = () => listReports(patientId).then((r) => { if (active) setReports(r.reports) }).catch((e) => { if (active) setError(safe(e)) })
    refreshReports()
    const handleReportChange = (event) => { if (!event.detail?.patientId || event.detail.patientId === patientId) refreshReports() }
    window.addEventListener('maternalai:reports-changed', handleReportChange)
    return () => { active = false; window.removeEventListener('maternalai:reports-changed', handleReportChange) }
  }, [patientId])
  useEffect(() => { if (!reportId) return; Promise.all([workflow.listOcrAttempts(reportId), workflow.listClinicalRecords(reportId)]).then(([ocr, clinical]) => { setAttempts(ocr.attempts); setRecords(clinical.records) }).catch((e) => setError(safe(e))) }, [reportId])
  const loadRecord = async (id) => { setRecordId(id); setBusy(true); try { const [r, h, c] = await Promise.all([workflow.reviewRecord(id), workflow.lifecycleHistory(id), workflow.correctionHistory(id)]); setRecord(r); setCorrections(c.corrections); setVerificationHistories({}); setNotice(h.events.length ? `Lifecycle events: ${h.events.map((x) => x.action).join(', ')}` : 'Draft record loaded'); await loadPredictions(id) } catch (e) { setError(safe(e)) } finally { setBusy(false) } }
  const loadPredictions = async (id) => { try { const h = await workflow.listPredictions(id); setPredictions(h.predictions); const latest = h.predictions[0]; if (latest) { setPrediction(latest); setExplanation(await workflow.getExplanation(latest.id)) } else { setPrediction(null); setExplanation(null) } } catch (e) { setError(safe(e)) } }
  const selectPrediction = async (item) => { setPrediction(item); try { setExplanation(await workflow.getExplanation(item.id)) } catch (e) { setError(safe(e)) } }
  const loadVerificationHistory = async (valueId) => { try { const h = await workflow.verificationHistory(recordId, valueId); setVerificationHistories((current) => ({ ...current, [valueId]: h.events })) } catch (e) { setError(safe(e)) } }
  const run = async (fn, message) => { setBusy(true); setError(''); setNotice(''); try { await fn(); if (message) setNotice(message) } catch (e) { setError(safe(e)); if (e?.status === 409 && recordId) await loadRecord(recordId) } finally { setBusy(false) } }
  const loadAttempts = async () => { const h = await workflow.listOcrAttempts(reportId); setAttempts(h.attempts) }
  const processOcr = () => run(async () => { await workflow.processReportOcr(reportId); await loadAttempts() }, 'OCR attempt saved. Select a completed attempt to create a record.')
  const makeRecord = (ocrId) => run(async () => { const r = await workflow.createClinicalRecord(reportId, ocrId); await loadRecord(r.id) }, 'Clinical record created')
  const mutate = async (action) => { const fresh = await workflow.reviewRecord(recordId); await action(fresh) }

  return <section className="panel clinical-flow" aria-labelledby="clinical-flow-title"><div className="cf-heading"><div><span className="section-kicker">Persisted clinical workflow</span><h3 id="clinical-flow-title">Review a patient report</h3></div><span className="cf-badge">PostgreSQL records</span></div>
    {!clinician && <p className="cf-note">Clinical review and prediction actions are available to the owning clinician. Your account can view authorized history where permitted.</p>}
    <div className="cf-selectors"><label>Patient<select value={patientId} onChange={(e) => { const nextPatientId = e.target.value; setPatientId(nextPatientId); if (!nextPatientId) setReports([]); setReportId(''); setRecord(null) }}><option value="">Select an accessible patient</option>{patients.map((p) => <option key={p.id} value={p.id}>{p.patient_reference}{p.display_name ? ` · ${p.display_name}` : ''}</option>)}</select></label><label>Report<select value={reportId} onChange={(e) => setReportId(e.target.value)}><option value="">Select a report</option>{reports.map((r) => <option key={r.id} value={r.id}>{r.original_filename} · {new Date(r.created_at).toLocaleDateString()}</option>)}</select></label><button disabled={!reportId || busy || !clinician} onClick={processOcr}>Run OCR</button></div>
    {reportId && <div className="cf-attempts"><div className="cf-row-title"><b>OCR attempts</b><button className="cf-link" onClick={() => run(loadAttempts)}>Refresh history</button></div>{attempts.length ? attempts.map((a) => <div className="cf-attempt" key={a.ocr_result_id}><span>Attempt {a.attempt_number} · {a.status} · {a.character_count} characters</span><button disabled={busy || a.status !== 'completed' || !clinician} onClick={() => makeRecord(a.ocr_result_id)}>Create clinical record</button></div>) : <p className="cf-note">No OCR attempts loaded. Run OCR or refresh history.</p>}{records.length > 0 && <div className="cf-record-history"><b>Saved clinical records</b>{records.map((item) => <button className="cf-link" key={item.id} onClick={() => loadRecord(item.id)}>Version {item.version} · {item.status} · {new Date(item.created_at).toLocaleString()}</button>)}</div>}</div>}
    {record && <div className="cf-record"><div className="cf-row-title"><div><b>Clinical record v{record.version}</b><span className={`cf-status ${record.status}`}>{record.status} · revision {record.revision}</span></div><button className="cf-link" disabled={busy} onClick={() => loadRecord(recordId)}>Refresh record</button></div>
      <div className="cf-values">{record.values.map((v) => <article className="cf-value" data-field-key={v.field_key} key={v.id}><header><b>{v.label}</b><span>{v.verification_status}</span></header><small>Original: {v.original_value ?? 'Missing'} {v.original_unit || ''} · source: {v.source_text || 'not found'}</small><small>Canonical: {v.canonical_numeric_value ?? v.canonical_categorical_value ?? '—'} {v.canonical_unit || ''}</small><small>Reviewed: {v.reviewed_value ?? '—'} {v.reviewed_unit || ''}</small>
        {clinician && record.status !== 'finalized' && <div className="cf-edit"><input aria-label={`${v.label} corrected value`} placeholder="Reviewed value" value={edit[v.id]?.value ?? v.reviewed_value ?? ''} onChange={(e) => setEdit({ ...edit, [v.id]: { ...edit[v.id], value: e.target.value } })}/><input aria-label={`${v.label} unit`} placeholder="Unit" value={edit[v.id]?.unit ?? v.reviewed_unit ?? v.original_unit ?? ''} onChange={(e) => setEdit({ ...edit, [v.id]: { ...edit[v.id], unit: e.target.value } })}/><input aria-label="Correction reason" placeholder="Reason required" value={reason} onChange={(e) => setReason(e.target.value)}/><button disabled={!reason.trim() || busy} onClick={() => run(async () => { const fresh = await workflow.reviewRecord(recordId); await workflow.correctValue(recordId, v.id, { reviewed_value: edit[v.id]?.value ?? v.reviewed_value ?? v.original_value, reviewed_unit: edit[v.id]?.unit ?? v.reviewed_unit ?? v.original_unit, reason, expected_revision: fresh.revision }); await loadRecord(recordId) }, 'Correction saved; verification must be repeated')}>Correct</button><button disabled={busy || v.verification_status === 'verified_original'} onClick={() => run(() => mutate(async (fresh) => { const disp = v.verification_status === 'corrected' ? 'verified_corrected' : v.verification_status === 'missing' ? 'verified_missing' : 'verified_original'; await workflow.verifyValue(recordId, v.id, fresh.revision, disp); await loadRecord(recordId) }))}>Verify</button></div>}
        <button className="cf-link" type="button" onClick={() => loadVerificationHistory(v.id)}>Verification history</button>
        {verificationHistories[v.id] && <div className="cf-history"><b>Verification history</b>{verificationHistories[v.id].length ? verificationHistories[v.id].map((event) => <p key={event.id}>{event.previous_status || 'not verified'} to {event.new_status} ? {new Date(event.created_at).toLocaleString()}</p>) : <p>No verification events recorded.</p>}</div>}
      </article>)}</div>
      <details className="cf-history cf-correction-history"><summary>Correction history ({corrections.length})</summary>{corrections.length ? corrections.map((event) => <p key={event.correction_event_id}><b>{event.field_key}</b>: {event.previous_value ?? 'Missing'} {event.previous_unit || ''} to {event.new_value ?? 'Missing'} {event.new_unit || ''} ? {event.reason} ? {new Date(event.created_at).toLocaleString()}</p>) : <p>No corrections recorded.</p>}</details>
      {clinician && record.status !== 'finalized' && <div className="cf-actions"><button disabled={busy} onClick={() => run(async () => { await mutate((f) => workflow.startReview(recordId, f.revision)); await loadRecord(recordId) })}>Start / reopen review</button><button disabled={busy} onClick={() => run(async () => { await mutate((f) => workflow.completeReview(recordId, f.revision)); await loadRecord(recordId) })}>Complete review</button><button disabled={busy} onClick={() => { if (window.confirm('Finalize this reviewed clinical record? Finalized records become read-only.')) run(async () => { await mutate((f) => workflow.finalizeRecord(recordId, f.revision)); await loadRecord(recordId) }) }}>Finalize</button></div>}
      {record.status === 'finalized' && <PredictionPanel recordId={recordId} prediction={prediction} explanation={explanation} predictions={predictions} selectPrediction={selectPrediction} busy={busy} run={run} refresh={() => loadPredictions(recordId)} clinician={clinician}/ >}
    </div>}
    {error && <p className="cf-error" role="alert">{error}</p>}{notice && <p className="cf-notice" role="status">{notice}</p>}{busy && <p className="cf-note" role="status">Working…</p>}
  </section>
}

function PredictionPanel({ recordId, prediction, explanation, predictions = [], selectPrediction, busy, run, refresh, clinician }) {
  const [eligibility, setEligibility] = useState(null)
  useEffect(() => { workflow.eligibility(recordId).then(setEligibility).catch(() => setEligibility(null)) }, [recordId])
  return <div className="cf-prediction"><div className="cf-row-title"><b>Experimental benchmark</b><button className="cf-link" onClick={refresh}>Refresh history</button></div><div className="cf-history"><b>Prediction history</b>{predictions.length ? predictions.map((item) => <button className="cf-link" type="button" aria-pressed={item.id === prediction?.id} key={item.id} onClick={() => selectPrediction(item)}>{new Date(item.created_at).toLocaleString()} ? {item.prediction}</button>) : <p>No prediction history.</p>}</div>{eligibility && <><p>{eligibility.eligible ? 'Eligible for dataset-label benchmark classification.' : `Not eligible: ${[...eligibility.missing_features, ...eligibility.invalid_features].join(', ') || eligibility.reasons.join(' ')}`}</p>{!prediction && clinician && <button disabled={!eligibility.eligible || busy} onClick={() => run(async () => { await workflow.createPrediction(recordId); await refresh() }, 'Benchmark result saved')}>Generate benchmark</button>}</>}
    {prediction && <><h4>{prediction.prediction}</h4><p>{prediction.disclaimer}</p><div className="cf-probabilities">{Object.entries(prediction.model_probabilities).map(([label, value]) => <div key={label}><span>{label}</span><progress max="1" value={value}/><b>{(value * 100).toFixed(1)}%</b></div>)}</div>{explanation && <><p>{explanation.shap_notice}</p><div className="cf-shap">{Object.entries(explanation.shap_values[prediction.prediction] || {}).map(([key, value]) => <div key={key}><span>{key}</span><i className={value >= 0 ? 'positive' : 'negative'} style={{ width: `${Math.min(100, Math.abs(value) * 200)}%` }}/><b>{value.toFixed(4)}</b></div>)}</div></>}</>}
  </div>
}
