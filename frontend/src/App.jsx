import { useRef, useState } from 'react'
import './App.css'
import { useAuth } from './auth/useAuth.js'
import PatientManagement from './components/PatientManagement.jsx'
import ReportManagement from './components/ReportManagement.jsx'
import ClinicalWorkflow from './components/ClinicalWorkflow.jsx'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
const MAX_FILE_SIZE = 15 * 1024 * 1024
const ACCEPTED_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg']

const Icon = ({ name, size = 18 }) => {
  const paths = {
    grid: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h6" /></>,
    upload: <><path d="M12 16V4M7 9l5-5 5 5M4 20h16" /></>,
    copy: <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3" /></>,
    check: <path d="m5 12 4 4L19 6" />,
    close: <><path d="m6 6 12 12M18 6 6 18" /></>,
    arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
    spark: <path d="m12 3-1.3 4.7a2 2 0 0 1-1.4 1.4L4.6 10.5l4.7 1.4a2 2 0 0 1 1.4 1.4L12 18l1.3-4.7a2 2 0 0 1 1.4-1.4l4.7-1.4-4.7-1.4a2 2 0 0 1-1.4-1.4z" />,
    calendar: <><rect x="3" y="4" width="18" height="17" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" /></>,
    pulse: <path d="M3 12h4l2-6 4 12 2-6h6" />,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>
}

function formatSize(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function App() {
  const auth = useAuth()
  const canManagePatients = auth.roles.includes('administrator') || auth.roles.includes('clinician')
  const inputRef = useRef(null)
  const [view, setView] = useState('landing')
  const [selectedFile, setSelectedFile] = useState(null)
  const [status, setStatus] = useState('Ready for a synthetic or de-identified report')
  const [result, setResult] = useState(null)
  const [fields, setFields] = useState([])
  const [error, setError] = useState('')
  const [isProcessing, setIsProcessing] = useState(false)
  const [isExtracting, setIsExtracting] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [copied, setCopied] = useState(false)
  const [processingResult, setProcessingResult] = useState(null)
  const [isProcessingData, setIsProcessingData] = useState(false)

  const openWorkspace = () => setView(auth.isAuthenticated ? 'workspace' : 'login')
  const handleLogin = async (email, password) => {
    await auth.login(email, password)
    setView('workspace')
  }
  const handleLogout = async () => {
    await auth.logout()
    setView('landing')
  }

  const chooseFile = (file) => {
    if (!file) return
    const extension = `.${file.name.split('.').pop()?.toLowerCase()}`
    if (!ACCEPTED_EXTENSIONS.includes(extension)) {
      setError('Unsupported file type. Choose a PDF, JPG, JPEG, or PNG report.')
      return
    }
    if (file.size === 0) {
      setError('The selected file is empty.')
      return
    }
    if (file.size > MAX_FILE_SIZE) {
      setError('This report is larger than the 15 MB upload limit.')
      return
    }
    setSelectedFile(file)
    setResult(null)
    setFields([])
    setError('')
    setCopied(false)
    setProcessingResult(null)
    setStatus(`${file.name} is ready to process`)
  }

  const clearReport = () => {
    setSelectedFile(null)
    setResult(null)
    setFields([])
    setError('')
    setCopied(false)
    setProcessingResult(null)
    setStatus('Ready for a synthetic or de-identified report')
    if (inputRef.current) inputRef.current.value = ''
  }

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (!selectedFile) {
      setError('Choose a PDF, JPG, JPEG, or PNG report first.')
      return
    }
    const formData = new FormData()
    formData.append('file', selectedFile)
    setIsProcessing(true)
    setError('')
    setResult(null)
    setFields([])
    setStatus('Reading report with OCR…')
    try {
      const response = await fetch(`${API_BASE_URL}/api/ocr`, { method: 'POST', body: formData })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'OCR processing failed.')
      setResult(data)
      setProcessingResult(null)
      setStatus(`${data.filename} processed successfully`)
    } catch (fetchError) {
      const message = fetchError instanceof TypeError
        ? `Cannot connect to the OCR service at ${API_BASE_URL}. Start the backend on port 8000 and try again.`
        : (fetchError.message || 'Unable to process the report.')
      setError(message)
      setStatus('Processing needs attention')
    } finally {
      setIsProcessing(false)
    }
  }

  const extractClinicalFields = async () => {
    if (!result?.extracted_text) return
    setIsExtracting(true)
    setError('')
    try {
      const response = await fetch(`${API_BASE_URL}/api/extraction`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ extracted_text: result.extracted_text }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Clinical extraction failed.')
      setFields(data.fields)
      setProcessingResult(null)
      setStatus(`${data.field_count} clinical fields identified · review required`)
    } catch (fetchError) {
      setError(fetchError.message || 'Unable to extract clinical fields.')
    } finally {
      setIsExtracting(false)
    }
  }

  const updateField = (key, value) => {
    setFields((current) => current.map((field) => field.key === key
      ? { ...field, value, verification_status: 'edited' }
      : field))
    setProcessingResult(null)
  }

  const updateFieldUnit = (key, unit) => {
    setFields((current) => current.map((field) => field.key === key
      ? { ...field, unit, verification_status: 'edited' }
      : field))
    setProcessingResult(null)
  }

  const toggleVerified = async (key) => {
    const field = fields.find((item) => item.key === key)
    const processed = processingResult?.fields.find((item) => item.key === key)
    if (!field) return
    if (field.verification_status === 'verified') {
      setFields((current) => current.map((item) => item.key === key ? { ...item, verification_status: 'unverified' } : item))
      return
    }
    if (processed?.status === 'valid') {
      setFields((current) => current.map((item) => item.key === key ? { ...item, verification_status: 'verified' } : item))
      return
    }
    await processClinicalData(key)
  }

  const processClinicalData = async (verifyKey = null) => {
    if (!fields.length) return
    setIsProcessingData(true)
    setError('')
    try {
      const response = await fetch(`${API_BASE_URL}/api/processing`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fields }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Data processing failed.')
      setProcessingResult(data)
      if (verifyKey && data.fields.find((field) => field.key === verifyKey)?.status === 'valid') {
        setFields((current) => current.map((field) => field.key === verifyKey ? { ...field, verification_status: 'verified' } : field))
      }
      setStatus(`Data processing complete · ${data.summary.completeness_percent}% complete · review required`)
    } catch (fetchError) {
      setError(fetchError.message || 'Unable to process clinical data.')
    } finally {
      setIsProcessingData(false)
    }
  }

  const copyText = async () => {
    if (!result?.extracted_text) return
    await navigator.clipboard.writeText(result.extracted_text)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }

  if (view === 'landing') return <Landing onEnter={openWorkspace} />
  if (view === 'login' || !auth.isAuthenticated) return <LoginScreen onSubmit={handleLogin} onBack={() => setView('landing')} isLoading={auth.isLoading} />

  return (
    <div className="workspace-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark">M</div><div><strong>Maternal<span>AI</span></strong><small>Care intelligence</small></div></div>
        <p className="workspace-label">Workspace</p>
        <nav><button className="nav-item active" type="button"><Icon name="grid" />Overview</button>{canManagePatients && <button className="nav-item" type="button" onClick={() => document.getElementById('patients')?.scrollIntoView({ behavior: 'smooth' })}><Icon name="file" />Patients <span className="module-tag">Module 6</span></button>}<button className="nav-item" type="button" onClick={() => document.getElementById('report-management')?.scrollIntoView({ behavior: 'smooth' })}><Icon name="file" />Reports <span className="module-tag">Module 6</span></button></nav>
        <div className="sidebar-bottom"><div className="help-card"><div className="help-icon"><Icon name="spark" size={16} /></div><strong>Clinical review mode</strong><p>Every extracted value stays linked to its OCR source and starts unverified.</p></div><div className="profile"><div className="avatar">AI</div><div><strong>MaternalAI</strong><small>Review workspace</small></div></div></div>
      </aside>

      <main className="main-content">
        <header className="topbar"><div><p className="breadcrumb"><button type="button" onClick={() => setView('landing')}>MaternalAI</button> <span>/</span> Clinical review</p><h1>Pregnancy progress center <span>✦</span></h1><p className="welcome">A calm workspace for turning antenatal documents into reviewable clinical information.</p></div><div className="top-actions"><span className="live-dot">OCR online</span><div className="auth-user"><strong>{auth.user?.email}</strong><small>{auth.roles.join(', ')}</small></div><button type="button" className="quiet-button" onClick={handleLogout}>Log out</button><div className="top-avatar">AI</div></div></header>

        <section className="progress-hero"><div className="hero-copy"><span className="eyebrow">Module 3 · Data processing and validation</span><h2>Make every detail easier to review.</h2><p>Standardise units, validate formats and ranges, and flag incomplete or inconsistent data while preserving its original value.</p><div className="hero-actions"><button type="button" className="dark-button" onClick={() => document.getElementById('upload')?.scrollIntoView({ behavior: 'smooth' })}>Upload a report <Icon name="arrow" size={16} /></button><button type="button" className="quiet-button" onClick={() => document.getElementById('workflow')?.scrollIntoView({ behavior: 'smooth' })}>How it works</button></div></div><div className="fetus-art" aria-hidden="true"><div className="fetus-orb"><span>DATA</span><i /><i /><i /></div><div className="orbit orbit-one" /><div className="orbit orbit-two" /><small>validate<br />with care</small></div><div className="hero-note"><span>03</span><strong>Review before analysis</strong><p>Unusual values remain visible and require review.</p></div></section>

        <section className="monitor-row" aria-label="Workspace summary"><div className="mini-calendar"><div className="calendar-head"><span><Icon name="calendar" size={15} /> Review timeline</span><b>Record activity</b></div><div className="timeline-placeholder"><span>01</span><span>02</span><span>03</span></div><p>Select a patient report below to view its saved review history.</p></div><div className="monitor-card"><div><span className="card-label">Extraction progress</span><strong>{fields.length ? `${fields.filter((field) => field.verification_status === 'verified').length}/${fields.length}` : '—'}</strong><small>fields verified</small></div><div className="progress-ring"><span>{fields.length ? Math.round(fields.filter((field) => field.verification_status === 'verified').length / fields.length * 100) : 0}%</span></div></div><div className="insight-tile"><span className="tile-kicker">Current report</span><strong>{result ? 'Report received' : 'No report selected'}</strong><p>{result ? `${result.page_count} page · ${result.character_count} OCR characters` : 'Choose a synthetic or de-identified report to begin.'}</p></div></section>

        {canManagePatients ? <PatientManagement /> : <section className="panel access-restricted" id="patients"><span className="section-kicker">Module 6 · Patient management</span><h3>Patient management is restricted</h3><p>Your reviewer account can support clinical review, but it does not have patient-management access.</p></section>}

        {canManagePatients && <ReportManagement />}
        <ClinicalWorkflow roles={auth.roles} />

        <div className="section-heading" id="upload"><div><span className="section-kicker">Document center</span><h2>Upload and extract</h2></div><span className="step-label"><b>01</b> upload <i /> <b>02</b> review</span></div>
        <div className="content-grid"><section className="panel upload-panel"><div className="panel-heading"><div><h3>Bring in a report</h3><p>PDF, JPG, JPEG, or PNG · maximum 15 MB</p></div><div className="secure-pill">in memory only</div></div><form onSubmit={handleSubmit} className="upload-form"><label className={`upload-box ${selectedFile ? 'has-file' : ''} ${isDragging ? 'is-dragging' : ''}`} htmlFor="report-file" onDragOver={(event) => { event.preventDefault(); setIsDragging(true) }} onDragLeave={() => setIsDragging(false)} onDrop={(event) => { event.preventDefault(); setIsDragging(false); chooseFile(event.dataTransfer.files?.[0]) }}><input ref={inputRef} id="report-file" type="file" accept={ACCEPTED_EXTENSIONS.join(',')} onChange={(event) => chooseFile(event.target.files?.[0])} /><div className="upload-icon"><Icon name="upload" size={23} /></div><span className="upload-title">{selectedFile ? selectedFile.name : 'Drop your report here'}</span><span className="upload-subtitle">or <u>browse files</u> from your device</span><span className="upload-types">Synthetic or de-identified documents only</span></label>{selectedFile && <div className="file-meta"><span className="file-dot"><Icon name="file" size={15} /></span><span><strong>{selectedFile.name}</strong><small>{formatSize(selectedFile.size)} · ready for OCR</small></span><button type="button" className="icon-action" aria-label="Clear selected report" onClick={clearReport}><Icon name="close" size={16} /></button></div>}<button type="submit" className="primary-button" disabled={isProcessing}><Icon name="spark" size={17} />{isProcessing ? 'Reading report…' : 'Start OCR review'} <Icon name="arrow" size={17} /></button></form><div className="status-line" aria-live="polite"><span className={isProcessing ? 'pulse' : ''} />{status}</div>{error && <div className="error-box" role="alert">{error}</div>}</section><section className="panel workflow-panel" id="workflow"><div className="panel-heading"><div><span className="section-kicker">The flow</span><h3>From report to review</h3></div><Icon name="pulse" size={20} /></div><div className="workflow-list"><div><b>01</b><span><strong>Read the document</strong><small>OCR preserves the page order.</small></span></div><div><b>02</b><span><strong>Find clinical fields</strong><small>Rules recognize common labels and units.</small></span></div><div><b>03</b><span><strong>Confirm the values</strong><small>You decide what is ready to use.</small></span></div></div><div className="safety-note"><span>✦</span><p><strong>Human review stays central.</strong><br />Extraction is an assistive first pass, never a diagnosis.</p></div></section></div>

        <section className="panel result-panel" id="reports"><div className="result-head"><div><span className="section-kicker">Step 01 · OCR output</span><h3>{result ? 'Extracted report text' : 'Your report text will appear here'}</h3></div>{result && <div className="result-actions"><span className="complete-pill"><Icon name="check" size={13} /> Complete</span><button type="button" className="copy-button" onClick={copyText}><Icon name="copy" size={14} />{copied ? 'Copied' : 'Copy text'}</button></div>}</div>{result ? <><div className="result-summary"><span>{result.page_count} {result.page_count === 1 ? 'page' : 'pages'}</span><span>{result.character_count} characters</span><span>unverified text</span><button type="button" className="extract-button" onClick={extractClinicalFields} disabled={isExtracting}>{isExtracting ? 'Finding fields…' : 'Find clinical fields'} <Icon name="arrow" size={14} /></button></div><pre className="result-box">{result.extracted_text || 'No readable text detected in the uploaded report.'}</pre></> : <div className="empty-result"><div className="empty-icon"><Icon name="file" size={20} /></div><p>OCR output will remain visible here so every extracted field can be traced back to its source.</p></div>}</section>

        {fields.length > 0 && <section className="panel fields-panel"><div className="result-head"><div><span className="section-kicker">Step 02 · Clinical review</span><h3>Check the extracted fields</h3></div><div className="review-actions"><span className="review-badge">{fields.filter((field) => field.value).length} found · {fields.filter((field) => !field.value).length} missing</span><button type="button" className="extract-button" onClick={() => processClinicalData()} disabled={isProcessingData}>{isProcessingData ? 'Validating…' : 'Validate & standardise'} <Icon name="arrow" size={14} /></button></div></div><p className="review-intro">Review, correct, and verify each value against the original report. Missing values stay blank.</p><div className="field-grid">{fields.map((field) => {
          const processed = processingResult?.fields.find((item) => item.key === field.key)
          const statusNote = field.verification_status === 'verified'
            ? 'Human verified against source'
            : field.verification_status === 'edited'
              ? 'Edited - validate and verify against source'
              : field.value
                ? 'Rule match - unverified'
                : 'Missing - manual value required'
          const hba1cUnit = field.unit === '%' || field.unit === 'percent'
            ? '%'
            : field.unit === 'mmol/mol' ? 'mmol/mol' : ''
          return <article className={`field-card ${field.verification_status} ${processed?.status === 'review' ? 'review' : ''}`} key={field.key}>
            <div className="field-card-top">
              <div><span>{field.label}</span><small>{field.source_text || 'No matching source text found'}</small></div>
              <button type="button" className={`verify-button ${field.verification_status === 'verified' ? 'is-verified' : ''}`} onClick={() => toggleVerified(field.key)} disabled={isProcessingData}>
                {field.verification_status === 'verified' ? <><Icon name="check" size={13} /> Verified</> : 'Verify'}
              </button>
            </div>
            <div className="field-input-row">
              <input aria-label={field.label} value={field.value || ''} placeholder="Missing - enter manually" onChange={(event) => updateField(field.key, event.target.value)} />
              {field.key === 'hba1c'
                ? <select className="field-unit-select" aria-label="HbA1c unit" value={hba1cUnit} onChange={(event) => updateFieldUnit(field.key, event.target.value)}>
                    <option value="">Select unit</option><option value="%">%</option><option value="mmol/mol">mmol/mol</option>
                  </select>
                : <span>{processed?.unit || field.unit || '-'}</span>}
            </div>
            {processed?.issues?.length > 0
              ? <em className="validation-issue">{processed.issues.join(' ')}</em>
              : <em>{statusNote}</em>}
          </article>
        })}</div>{processingResult && <div className="processing-summary"><div><span>Completeness</span><strong>{processingResult.summary.completeness_percent}%</strong></div><p>{processingResult.summary.incomplete ? `${processingResult.summary.missing_count} missing field${processingResult.summary.missing_count === 1 ? '' : 's'} remain.` : 'No fields are missing.'}{processingResult.summary.inconsistent_values.length ? ` ${processingResult.summary.inconsistent_values.join(' ')}` : ''}</p></div>}</section>}
        <footer>MaternalAI <span>·</span> Module 3 <span>·</span> Clinical outputs require qualified professional review</footer>
      </main>
    </div>
  )
}

function LoginScreen({ onSubmit, onBack, isLoading }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  const submit = async (event) => {
    event.preventDefault()
    setError('')
    try { await onSubmit(email, password) }
    catch (submitError) { setError(submitError.message || 'Unable to sign in.') }
  }

  return (
    <div className="auth-screen">
      <section className="auth-card" aria-labelledby="login-title">
        <div className="brand"><div className="brand-mark">M</div><div><strong>Maternal<span>AI</span></strong><small>Care intelligence</small></div></div>
        <span className="eyebrow">Secure workspace access</span>
        <h1 id="login-title">Sign in to review reports.</h1>
        <p className="auth-intro">Use your MaternalAI account to enter the clinical review workspace.</p>
        <form onSubmit={submit} className="auth-form">
          <label htmlFor="login-email">Email</label>
          <input id="login-email" type="email" autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} required />
          <label htmlFor="login-password">Password</label>
          <input id="login-password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
          {error && <div className="error-box" role="alert">{error}</div>}
          <button type="submit" className="primary-button" disabled={isLoading}>{isLoading ? 'Signing in…' : 'Sign in'} <Icon name="arrow" size={16} /></button>
        </form>
        <p className="auth-note">Access is role-based. Public registration, when enabled, creates a reviewer account and does not grant patient or report access.</p>
        <button type="button" className="quiet-button auth-back" onClick={onBack}>Back to MaternalAI</button>
      </section>
    </div>
  )
}

function Landing({ onEnter }) {
  return <div className="landing-page"><nav className="landing-nav"><div className="brand landing-brand"><div className="brand-mark">M</div><div><strong>Maternal<span>AI</span></strong><small>Care intelligence</small></div></div><div className="landing-links"><a href="#story">Our approach</a><a href="#workflow">Workflow</a><a href="#safety">Safety first</a></div><button type="button" className="nav-cta" onClick={onEnter}>Open workspace <Icon name="arrow" size={15} /></button></nav><main className="landing-main"><section className="landing-hero"><div className="landing-copy"><span className="eyebrow">A calmer way to read antenatal reports</span><h1>Turn the details into a <i>clearer</i> next step.</h1><p>MaternalAI helps care teams move from document to reviewable information with thoughtful OCR and transparent clinical extraction.</p><div className="landing-actions"><button type="button" className="dark-button" onClick={onEnter}>Explore the workspace <Icon name="arrow" size={16} /></button><a href="#workflow" className="round-link">See how it works <span>↓</span></a></div><div className="trust-line"><span>✦</span> Built for professional review <span>·</span> Synthetic data ready</div></div><div className="landing-visual"><div className="visual-glow" /><div className="visual-card card-back"><span>private workspace</span><strong>Source-linked</strong><small>Human review</small><div className="sparkline" /></div><div className="visual-card card-front"><div className="visual-card-top"><span>Review first</span><b>✦</b></div><div className="baby-orb"><div className="baby-shape" /></div><strong>Report<br />review</strong><small>Support, not diagnosis</small><div className="week-dots"><i /><i /><i /><i /><i /></div></div><div className="floating-chip chip-one"><span>✓</span> traceable fields</div><div className="floating-chip chip-two"><Icon name="pulse" size={14} /> review mode</div></div></section><section className="landing-rail" id="workflow"><div><span>01</span><strong>Upload</strong><p>Bring a PDF or image into a private in-memory flow.</p></div><div><span>02</span><strong>Understand</strong><p>Find values with their source text still attached.</p></div><div><span>03</span><strong>Review</strong><p>Confirm what is ready for a clinician’s attention.</p></div><div className="rail-end"><span>✦</span> Support, not diagnosis</div></section><section className="landing-footnote" id="safety"><span>MaternalAI / 2026</span><p>Every screen is designed around a simple promise: make the next care conversation more informed.</p><button type="button" onClick={onEnter}>Start with a report <Icon name="arrow" size={15} /></button></section></main></div>
}

export default App
