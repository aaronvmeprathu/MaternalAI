import { useRef, useState } from 'react'
import './App.css'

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
    spark: <path d="m12 3-1.3 4.7a2 2 0 0 1-1.4 1.4L4.6 10.5l4.7 1.4a2 2 0 0 1 1.4 1.4L12 18l1.3-4.7a2 2 0 0 1 1.4-1.4l4.7-1.4-4.7-1.4a2 2 0 0 1-1.4-1.4z" />,
    arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>
}

function formatSize(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function App() {
  const inputRef = useRef(null)
  const [selectedFile, setSelectedFile] = useState(null)
  const [status, setStatus] = useState('Ready for a synthetic or de-identified report')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [isProcessing, setIsProcessing] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [copied, setCopied] = useState(false)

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
    setError('')
    setCopied(false)
    setStatus(`${file.name} is ready to process`)
  }

  const handleFileChange = (event) => chooseFile(event.target.files?.[0])

  const clearReport = () => {
    setSelectedFile(null)
    setResult(null)
    setError('')
    setCopied(false)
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
    setStatus('Reading report with OCR…')
    try {
      const response = await fetch(`${API_BASE_URL}/api/ocr`, { method: 'POST', body: formData })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'OCR processing failed.')
      setResult(data)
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

  const copyText = async () => {
    if (!result?.extracted_text) return
    await navigator.clipboard.writeText(result.extracted_text)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark">M</div><div><strong>Maternal<span>AI</span></strong><small>Care intelligence</small></div></div>
        <p className="workspace-label">Workspace</p>
        <nav><a className="nav-item active" href="#upload"><Icon name="grid" />Overview</a><a className="nav-item" href="#reports"><Icon name="file" />Reports <span className="module-tag">Module 1</span></a></nav>
        <div className="sidebar-bottom"><div className="help-card"><div className="help-icon"><Icon name="spark" size={16} /></div><strong>Module 1 in focus</strong><p>Upload and review OCR text before clinical extraction is added.</p></div><div className="profile"><div className="avatar">AI</div><div><strong>MaternalAI</strong><small>OCR workspace</small></div></div></div>
      </aside>

      <main className="main-content">
        <header className="topbar"><div><p className="breadcrumb">Overview <span>/</span> Report upload</p><h1>Pregnancy report center <span>✦</span></h1><p className="welcome">Bring antenatal documents into a clear, reviewable text format.</p></div><div className="top-avatar">AI</div></header>

        <section className="hero-strip"><div><span className="eyebrow">Module 1 · Report upload and OCR</span><h2>One calm place for the next care conversation.</h2><p>Use synthetic or de-identified reports while we turn document images into unverified text for review.</p></div><div className="hero-orbit"><span>OCR</span><i /><i /><i /></div></section>

        <section className="stats-grid" aria-label="OCR overview"><div className="stat-card"><div className="stat-icon"><Icon name="file" size={17} /></div><div><span>Accepted formats</span><strong>04</strong><small>PDF · JPG · JPEG · PNG</small></div></div><div className="stat-card"><div className="stat-icon purple"><Icon name="check" size={17} /></div><div><span>Upload limit</span><strong>15 MB</strong><small>Up to 10 PDF pages</small></div></div><div className="stat-card"><div className="stat-icon peach"><Icon name="spark" size={17} /></div><div><span>Current status</span><strong>{isProcessing ? 'Reading' : 'Ready'}</strong><small>OCR text remains unverified</small></div></div></section>

        <div className="content-grid" id="upload">
          <section className="panel upload-panel"><div className="panel-heading"><div><span className="section-kicker">Document center</span><h2>Upload a new report</h2><p>Drop a scan, photograph, or PDF here to extract its text.</p></div><div className="step-pill"><span>1</span> OCR</div></div>
            <form onSubmit={handleSubmit} className="upload-form">
              <label className={`upload-box ${selectedFile ? 'has-file' : ''} ${isDragging ? 'is-dragging' : ''}`} htmlFor="report-file" onDragOver={(event) => { event.preventDefault(); setIsDragging(true) }} onDragLeave={() => setIsDragging(false)} onDrop={(event) => { event.preventDefault(); setIsDragging(false); chooseFile(event.dataTransfer.files?.[0]) }}>
                <input ref={inputRef} id="report-file" type="file" accept={ACCEPTED_EXTENSIONS.join(',')} onChange={handleFileChange} />
                <div className="upload-icon"><Icon name="upload" size={23} /></div><span className="upload-title">{selectedFile ? selectedFile.name : 'Drop your report here'}</span><span className="upload-subtitle">or <u>browse files</u> from your device</span><span className="upload-types">PDF, JPG, JPEG, PNG <i>·</i> Max 15 MB</span>
              </label>
              {selectedFile && <div className="file-meta"><span className="file-dot"><Icon name="file" size={15} /></span><span><strong>{selectedFile.name}</strong><small>{formatSize(selectedFile.size)} · Ready to process</small></span><button type="button" className="icon-action" aria-label="Clear selected report" onClick={clearReport}><Icon name="close" size={16} /></button></div>}
              <button type="submit" className="primary-button" disabled={isProcessing}><Icon name="spark" size={17} />{isProcessing ? 'Reading report…' : 'Extract report text'} <Icon name="arrow" size={17} /></button>
            </form>
            <div className="privacy-note"><span>✦</span> Development mode · use synthetic or de-identified reports</div><div className="status-line" aria-live="polite"><span className={isProcessing ? 'pulse' : ''} />{status}</div>{error && <div className="error-box" role="alert">{error}</div>}
          </section>

          <section className="panel insight-panel"><div className="panel-heading compact"><div><span className="section-kicker">Review first</span><h2>From document to text</h2></div><Icon name="spark" size={21} /></div><div className="timeline"><div className="timeline-item"><div className="timeline-number">01</div><div><strong>Upload a report</strong><p>Choose a supported file under 15 MB.</p></div></div><div className="timeline-item"><div className="timeline-number">02</div><div><strong>OCR reads each page</strong><p>PDF pages are rendered and read in order.</p></div></div><div className="timeline-item"><div className="timeline-number">03</div><div><strong>Review the output</strong><p>OCR is unverified text and needs human review.</p></div></div></div><div className="tip"><span>✦</span><p><strong>Clinical safety note</strong><br />MaternalAI supports professional review. It does not diagnose or replace medical advice.</p></div></section>
        </div>

        <section className="panel output-panel" id="reports"><div className="recent-header"><div><span className="section-kicker">Latest result</span><h2>{result ? 'Extracted report text' : 'Your OCR result will appear here'}</h2></div>{result && <span className="report-status ready"><Icon name="check" size={13} /> Complete</span>}</div>{result ? <><div className="result-summary"><span>{result.page_count} {result.page_count === 1 ? 'page' : 'pages'}</span><span>{result.character_count} characters</span><button type="button" className="copy-button" onClick={copyText}><Icon name="copy" size={14} />{copied ? 'Copied' : 'Copy text'}</button></div><pre className="result-box">{result.extracted_text || 'No readable text detected in the uploaded report.'}</pre></> : <div className="empty-result"><div className="empty-icon"><Icon name="file" size={20} /></div><p>After processing, the extracted text and page summary will be shown in this space.</p></div>}</section>
        <footer>MaternalAI <span>·</span> Module 1 <span>·</span> OCR output is unverified and requires professional review</footer>
      </main>
    </div>
  )
}

export default App
