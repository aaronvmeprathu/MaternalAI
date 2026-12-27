import { test, expect } from '@playwright/test'
import fs from 'node:fs/promises'
import path from 'node:path'
import { createHash } from 'node:crypto'

const api = process.env.E2E_API_BASE_URL || 'http://127.0.0.1:8787'
const evidence = process.env.E2E_EVIDENCE_DIR || path.resolve('../verification/evidence')
const prefix = process.env.E2E_PREFIX
const adminEmail = process.env.E2E_ADMIN_EMAIL
const adminPassword = process.env.E2E_ADMIN_PASSWORD

async function login(request, email, password) {
  const response = await request.post(`${api}/api/auth/login`, { data: { email, password } })
  expect(response.status(), 'valid synthetic login returns HTTP 200').toBe(200)
  return response.json()
}

async function register(request, email, password, displayName) {
  const response = await request.post(`${api}/api/auth/register`, {
    data: { email, password, display_name: displayName },
  })
  expect(response.status(), 'public registration returns HTTP 201').toBe(201)
  const user = await response.json()
  expect(user.roles, 'public registration receives only the default reviewer role').toEqual(['reviewer'])
  return user
}

async function privateFileHashes(directory) {
  const hashes = []
  async function visit(current) {
    for (const entry of await fs.readdir(current, { withFileTypes: true })) {
      const absolute = path.join(current, entry.name)
      if (entry.isDirectory()) await visit(absolute)
      else hashes.push(createHash('sha256').update(await fs.readFile(absolute)).digest('hex'))
    }
  }
  await visit(directory)
  return hashes.sort()
}

test('live browser auth, patients, reports, OCR, review, finalization, model and SHAP', async ({ page, request, browser }, testInfo) => {
  expect(prefix, 'synthetic run prefix is configured').toBeTruthy()
  expect(adminEmail, 'synthetic bootstrap administrator email is configured').toBeTruthy()
  expect(adminPassword, 'synthetic bootstrap administrator password is configured').toBeTruthy()
  await fs.mkdir(evidence, { recursive: true })

  const consoleErrors = []
  const expectedHttpErrorConsole = []
  const pageErrors = []
  const serverErrors = []
  page.on('console', (message) => {
    if (message.type() !== 'error') return
    const text = message.text().slice(0, 300)
    if (/Failed to load resource: the server responded with a status of (400|401|403|404|409|413) /i.test(text)) expectedHttpErrorConsole.push(text)
    else consoleErrors.push(text)
  })
  page.on('pageerror', (error) => pageErrors.push(error.name))
  page.on('response', (response) => { if (response.status() >= 500) serverErrors.push(`${response.status()} ${new URL(response.url()).pathname}`) })

  const adminTokens = await login(request, adminEmail, adminPassword)
  const adminHeaders = { Authorization: `Bearer ${adminTokens.access_token}` }
  const clinicianPassword = `${prefix}-Clinician-Password-478!`
  const reviewerPassword = `${prefix}-Reviewer-Password-478!`
  const clinicianAEmail = `${prefix}-clinician-a@example.test`
  const clinicianBEmail = `${prefix}-clinician-b@example.test`
  const reviewerEmail = `${prefix}-reviewer@example.test`

  const clinicianA = await register(request, clinicianAEmail, clinicianPassword, 'Synthetic Clinician A')
  const clinicianB = await register(request, clinicianBEmail, clinicianPassword, 'Synthetic Clinician B')
  await register(request, reviewerEmail, reviewerPassword, 'Synthetic Reviewer')
  for (const user of [clinicianA, clinicianB]) {
    const assigned = await request.patch(`${api}/api/admin/users/${user.id}/roles`, {
      headers: adminHeaders,
      data: { roles: ['clinician'] },
    })
    expect(assigned.status(), 'administrator role assignment succeeds').toBe(200)
    expect((await assigned.json()).roles).toEqual(['clinician'])
  }

  const clinicianBTokens = await login(request, clinicianBEmail, clinicianPassword)
  const clinicianBHeaders = { Authorization: `Bearer ${clinicianBTokens.access_token}` }
  const otherPatientRef = `${prefix}-other-owner`
  const otherPatientResponse = await request.post(`${api}/api/patients`, {
    headers: clinicianBHeaders,
    data: { patient_reference: otherPatientRef, display_name: 'Synthetic Other Owner' },
  })
  expect(otherPatientResponse.status(), 'second clinician can create an owned synthetic patient').toBe(201)
  const otherPatient = await otherPatientResponse.json()

  await page.goto('/')
  await page.screenshot({ path: path.join(evidence, '01-landing.png'), fullPage: true })
  await expect(page.getByRole('heading', { name: /Turn the details into a clearer next step/ })).toBeVisible()
  await expect(page.getByText('64.5 kg', { exact: true })).toHaveCount(0)
  await expect(page.getByText('24 weeks', { exact: true })).toHaveCount(0)
  const desktopOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(desktopOverflow, 'landing page fits the desktop viewport without horizontal overflow').toBe(false)
  await page.getByRole('button', { name: 'Open workspace' }).click()
  await page.screenshot({ path: path.join(evidence, '02-login.png'), fullPage: true })
  await page.getByLabel('Email').fill(clinicianAEmail)
  await page.getByLabel('Password').fill(`${prefix}-incorrect-password`)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('Invalid email or password')
  await page.getByLabel('Password').fill(clinicianPassword)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Pregnancy progress center' })).toBeVisible()
  await page.screenshot({ path: path.join(evidence, '03-clinician-workspace.png'), fullPage: true })
  const workspaceOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(workspaceOverflow, 'authenticated workspace fits the desktop viewport without horizontal overflow').toBe(false)
  const storageUse = await page.evaluate(() => ({ local: localStorage.length, session: sessionStorage.length }))
  expect(storageUse, 'session tokens remain in memory, not persistent browser storage').toEqual({ local: 0, session: 0 })
  await expect(page.getByRole('button', { name: 'Patients' })).toBeVisible()
  await page.getByRole('button', { name: 'Reports' }).click()
  await expect(page.locator('#report-management')).toBeInViewport()

  const patientRef = `${prefix}-patient-a`
  const patientName = 'Synthetic Antenatal Patient'
  await page.locator('#patients').getByRole('button', { name: 'New patient' }).click()
  await page.locator('#patient-reference').fill(patientRef)
  await page.locator('#patient-display-name').fill(patientName)
  await page.getByRole('button', { name: 'Create patient' }).click()
  await expect(page.getByRole('status')).toContainText('Patient created.')
  const patientRow = page.locator('#patients .patient-row').filter({ hasText: patientRef })
  await expect(patientRow).toBeVisible()
  await patientRow.click()
  await page.locator('#patient-display-name').fill(`${patientName} Updated`)
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('status')).toContainText('Patient details updated.')
  await page.locator('#patient-search').fill(patientRef)
  await page.getByRole('button', { name: 'Search', exact: true }).first().click()
  await expect(page.locator('#patients .patient-row')).toContainText(patientRef)

  const archivePatientRef = `${prefix}-archive-patient`
  await page.locator('#patients').getByRole('button', { name: 'New patient' }).click()
  await page.locator('#patient-reference').fill(archivePatientRef)
  await page.getByRole('button', { name: 'Create patient' }).click()
  await expect(page.getByRole('status')).toContainText('Patient created.')
  const archivePatientRow = page.locator('#patients .patient-row').filter({ hasText: archivePatientRef })
  await archivePatientRow.click()
  page.once('dialog', (dialog) => dialog.accept())
  await page.locator('#patients').getByRole('button', { name: 'Archive patient' }).click()
  await expect(page.getByRole('status')).toContainText('Patient archived.')

  const clinicianATokens = await login(request, clinicianAEmail, clinicianPassword)
  const clinicianAHeaders = { Authorization: `Bearer ${clinicianATokens.access_token}` }
  const patientAList = await request.get(`${api}/api/patients?search=${encodeURIComponent(patientRef)}`, { headers: clinicianAHeaders })
  expect(patientAList.status()).toBe(200)
  const patientA = (await patientAList.json()).patients.find((item) => item.patient_reference === patientRef)
  expect(patientA, 'created patient is persisted and owned by clinician A').toBeTruthy()
  const duplicatePatient = await request.post(`${api}/api/patients`, {
    headers: clinicianAHeaders,
    data: { patient_reference: patientRef, display_name: patientName },
  })
  expect(duplicatePatient.status(), 'duplicate patient reference returns conflict').toBe(409)
  const crossOwnerDetail = await request.get(`${api}/api/patients/${otherPatient.id}`, { headers: clinicianAHeaders })
  expect(crossOwnerDetail.status(), 'cross-owner patient detail is hidden from clinician A').toBe(404)
  const crossOwnerList = await request.get(`${api}/api/patients?search=${encodeURIComponent(otherPatientRef)}`, { headers: clinicianAHeaders })
  expect((await crossOwnerList.json()).patients).toEqual([])

  const reportPanel = page.locator('#report-management')
  await reportPanel.locator('.report-patient-option').filter({ hasText: patientRef }).click()
  const pdfPath = process.env.E2E_COMPLETE_PDF
  const pngPath = process.env.E2E_PNG
  const jpegPath = process.env.E2E_JPEG
  const incompletePath = process.env.E2E_INCOMPLETE_PDF
  for (const [key, value] of Object.entries({ pdfPath, pngPath, jpegPath, incompletePath })) expect(value, `${key} fixture is configured`).toBeTruthy()

  const pdfInput = reportPanel.locator('#report-management-file')
  await pdfInput.setInputFiles(pdfPath)
  await reportPanel.getByRole('button', { name: 'Upload report' }).click()
  await expect(reportPanel.getByRole('status')).toContainText('Report uploaded')
  await page.screenshot({ path: path.join(evidence, '04-report-upload.png'), fullPage: true })
  const pdfRow = reportPanel.locator('.report-row').filter({ hasText: path.basename(pdfPath) })
  await expect(pdfRow).toBeVisible()

  await pdfInput.setInputFiles(pdfPath)
  await reportPanel.getByRole('button', { name: 'Upload report' }).click()
  await expect(reportPanel.getByRole('alert')).toHaveText('The request conflicts with existing data.')
  const duplicateUpload = await request.post(`${api}/api/patients/${patientA.id}/reports`, {
    headers: clinicianAHeaders,
    multipart: { file: { name: path.basename(pdfPath), mimeType: 'application/pdf', buffer: await fs.readFile(pdfPath) } },
  })
  expect(duplicateUpload.status(), 'duplicate active report is rejected with HTTP 409').toBe(409)

  for (const filePath of [pngPath, jpegPath]) {
    await pdfInput.setInputFiles(filePath)
    await reportPanel.getByRole('button', { name: 'Upload report' }).click()
    await expect(reportPanel.getByRole('status')).toContainText('Report uploaded')
  }
  await expect(reportPanel.locator('.report-row')).toHaveCount(3)

  await pdfInput.setInputFiles({ name: 'synthetic-bad.pdf', mimeType: 'application/pdf', buffer: Buffer.from('not a PDF') })
  await reportPanel.getByRole('button', { name: 'Upload report' }).click()
  await expect(reportPanel.getByRole('alert')).toBeVisible()
  await pdfInput.setInputFiles({ name: 'synthetic-too-large.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(15 * 1024 * 1024 + 1) })
  await expect(reportPanel.getByRole('alert')).toContainText('15 MB upload limit')

  const patientReports = await request.get(`${api}/api/patients/${patientA.id}/reports`, { headers: clinicianAHeaders })
  expect(patientReports.status()).toBe(200)
  const pdfReport = (await patientReports.json()).reports.find((r) => r.original_filename === path.basename(pdfPath))
  expect(pdfReport, 'uploaded synthetic PDF is listed for its patient').toBeTruthy()
  const metaResponse = await request.get(`${api}/api/reports/${pdfReport.id}`, { headers: clinicianAHeaders })
  expect(metaResponse.status()).toBe(200)
  const metadataText = JSON.stringify(await metaResponse.json())
  expect(metadataText).not.toMatch(/storage_key|[A-Za-z]:\\|\\\\[^\\]+\\/i)
  const downloadWait = page.waitForEvent('download')
  await pdfRow.getByRole('button', { name: 'Download' }).click()
  const download = await downloadWait
  const downloadedPath = testInfo.outputPath('downloaded-synthetic-report.pdf')
  await download.saveAs(downloadedPath)
  expect(await fs.readFile(downloadedPath)).toEqual(await fs.readFile(pdfPath))
  await fs.rm(downloadedPath, { force: true })
  for (const [method, operation] of [
    ['GET', `/api/patients/${patientA.id}/reports`],
    ['GET', `/api/reports/${pdfReport.id}`],
    ['GET', `/api/reports/${pdfReport.id}/download`],
    ['DELETE', `/api/reports/${pdfReport.id}`],
  ]) expect((await request.fetch(`${api}${operation}`, { method })).status(), `unauthenticated ${method} ${operation} is rejected`).toBe(401)
  expect((await request.post(`${api}/api/patients/${patientA.id}/reports`, {
    multipart: { file: { name: 'synthetic.pdf', mimeType: 'application/pdf', buffer: await fs.readFile(pdfPath) } },
  })).status(), 'unauthenticated upload is rejected').toBe(401)
  await page.screenshot({ path: path.join(evidence, '05-report-history.png'), fullPage: true })

  const imageRow = reportPanel.locator('.report-row').filter({ hasText: path.basename(pngPath) })
  const storageRoot = process.env.MATERNALAI_REPORT_STORAGE_DIR
  const privateHashesBeforeArchive = await privateFileHashes(storageRoot)
  page.once('dialog', (dialog) => dialog.accept())
  await imageRow.getByRole('button', { name: 'Archive' }).click()
  await expect(reportPanel.getByRole('status')).toContainText('Report archived')
  await reportPanel.getByLabel('Include archived').check()
  await expect(reportPanel.locator('.report-row.archived').filter({ hasText: path.basename(pngPath) })).toBeVisible()
  const archivedId = (await (await request.get(`${api}/api/patients/${patientA.id}/reports?include_archived=true`, { headers: clinicianAHeaders })).json()).reports.find((r) => r.original_filename === path.basename(pngPath)).id
  expect((await request.get(`${api}/api/reports/${archivedId}`, { headers: clinicianAHeaders })).status()).toBe(404)
  expect((await request.get(`${api}/api/reports/${archivedId}/download`, { headers: clinicianAHeaders })).status()).toBe(404)
  const repeatArchive = await request.delete(`${api}/api/reports/${archivedId}`, { headers: clinicianAHeaders })
  expect(repeatArchive.status(), 'repeat archive remains idempotent').toBe(200)
  expect((await repeatArchive.json()).status).toBe('archived')
  expect(await privateFileHashes(storageRoot), 'archival and repeat archival leave every private file byte-for-byte unchanged').toEqual(privateHashesBeforeArchive)

  const otherReportUpload = await request.post(`${api}/api/patients/${otherPatient.id}/reports`, {
    headers: clinicianBHeaders,
    multipart: { file: { name: 'synthetic-other-owner.pdf', mimeType: 'application/pdf', buffer: await fs.readFile(pdfPath) } },
  })
  expect(otherReportUpload.status()).toBe(201)
  const otherReportId = (await otherReportUpload.json()).id
  expect((await request.get(`${api}/api/reports/${pdfReport.id}`, { headers: clinicianBHeaders })).status()).toBe(404)
  expect((await request.get(`${api}/api/reports/${pdfReport.id}/download`, { headers: clinicianBHeaders })).status()).toBe(404)
  expect((await request.delete(`${api}/api/reports/${pdfReport.id}`, { headers: clinicianBHeaders })).status()).toBe(404)
  expect((await request.get(`${api}/api/reports/${otherReportId}`, { headers: clinicianAHeaders })).status()).toBe(404)
  expect((await request.get(`${api}/api/reports/${otherReportId}/download`, { headers: clinicianAHeaders })).status()).toBe(404)
  expect((await request.delete(`${api}/api/reports/${otherReportId}`, { headers: clinicianAHeaders })).status()).toBe(404)
  expect((await request.get(`${api}/api/reports/${otherReportId}`, { headers: adminHeaders })).status()).toBe(200)
  expect((await request.get(`${api}/api/reports/${otherReportId}/download`, { headers: adminHeaders })).status()).toBe(200)
  expect((await request.get(`${api}/api/patients/${otherPatient.id}/reports`, { headers: adminHeaders })).status()).toBe(200)

  const maliciousPatientResponse = await request.post(`${api}/api/patients`, {
    headers: clinicianAHeaders,
    data: { patient_reference: `${prefix}-filename-test`, display_name: 'Synthetic Filename Test' },
  })
  expect(maliciousPatientResponse.status(), 'isolated synthetic patient is created for filename safety').toBe(201)
  const maliciousPatient = await maliciousPatientResponse.json()
  const maliciousUpload = await request.post(`${api}/api/patients/${maliciousPatient.id}/reports`, {
    headers: clinicianAHeaders,
    multipart: { file: { name: '..\\..\\synthetic\r\nX-Injected: yes.pdf', mimeType: 'application/pdf', buffer: await fs.readFile(pdfPath) } },
  })
  expect(maliciousUpload.status()).toBe(201)
  const maliciousReport = await maliciousUpload.json()
  const maliciousDownload = await request.get(`${api}/api/reports/${maliciousReport.id}/download`, { headers: clinicianAHeaders })
  expect(maliciousDownload.status()).toBe(200)
  const disposition = maliciousDownload.headers()['content-disposition'] || ''
  expect(disposition).not.toMatch(/[\r\n]/)
  expect(disposition).not.toMatch(/\.\.[\\/]/)
  const reviewerTokens = await login(request, reviewerEmail, reviewerPassword)
  const reviewerHeaders = { Authorization: `Bearer ${reviewerTokens.access_token}` }
  for (const response of [
    await request.post(`${api}/api/patients/${patientA.id}/reports`, { headers: reviewerHeaders, multipart: { file: { name: 'synthetic.pdf', mimeType: 'application/pdf', buffer: await fs.readFile(pdfPath) } } }),
    await request.get(`${api}/api/patients/${patientA.id}/reports`, { headers: reviewerHeaders }),
    await request.get(`${api}/api/reports/${otherReportId}`, { headers: reviewerHeaders }),
    await request.get(`${api}/api/reports/${otherReportId}/download`, { headers: reviewerHeaders }),
    await request.delete(`${api}/api/reports/${otherReportId}`, { headers: reviewerHeaders }),
  ]) expect(response.status(), 'reviewers are denied report operations').toBe(403)
  expect((await request.get(`${api}/api/patients/${patientA.id}/reports`)).status()).toBe(401)
  expect((await request.get(`${api}/api/reports/${otherReportId}/download`)).status()).toBe(401)

  const flow = page.locator('section[aria-labelledby="clinical-flow-title"]')
  await flow.getByLabel('Patient').selectOption(patientA.id)
  await flow.getByLabel('Report').selectOption(pdfReport.id)
  await flow.getByRole('button', { name: 'Run OCR' }).click()
  await expect(flow.getByRole('status')).toContainText('OCR attempt saved')
  await page.screenshot({ path: path.join(evidence, '06-ocr-attempt.png'), fullPage: true })
  await flow.getByRole('button', { name: 'Create clinical record' }).click()
  await expect(flow.getByText(/Clinical record v1/)).toBeVisible()
  await expect(flow).toContainText('Original: 28 years')
  await expect(flow).toContainText('Original: 5.9 %')
  await expect(flow).toContainText('11.2 g/dL')
  await expect(flow).toContainText('5.9 %')
  await page.screenshot({ path: path.join(evidence, '07-clinical-review.png'), fullPage: true })
  await flow.getByRole('button', { name: 'Start / reopen review' }).click()
  const pulse = flow.locator('.cf-value').filter({ hasText: 'Pulse' })
  await pulse.getByLabel('Pulse corrected value').fill('80')
  await pulse.getByLabel('Pulse unit').fill('bpm')
  await pulse.getByLabel('Correction reason').fill('Synthetic end-to-end correction check')
  await pulse.getByRole('button', { name: 'Correct' }).click()
  await expect(pulse).toContainText('Original: 82 beats/min')
  await expect(pulse).toContainText('Canonical: 80 beats/min')
  await flow.locator('.cf-correction-history summary').click()
  await expect(flow).toContainText('Synthetic end-to-end correction check')
  await page.screenshot({ path: path.join(evidence, '08-correction.png'), fullPage: true })
  const valueKeys = await flow.locator('.cf-value').evaluateAll((cards) => cards.map((card) => card.dataset.fieldKey))
  for (const fieldKey of valueKeys) {
    const card = flow.locator(`.cf-value[data-field-key="${fieldKey}"]`)
    const status = (await card.locator('header span').innerText()).trim()
    if (status !== 'verified_original' && status !== 'verified_corrected' && status !== 'verified_missing') {
      await card.getByRole('button', { name: 'Verify' }).click()
      await expect(card.locator('header span')).toHaveText(/verified_(original|corrected|missing)/)
    }
  }
  const pulseHistory = flow.locator('.cf-value[data-field-key="pulse"]')
  await pulseHistory.getByRole('button', { name: 'Verification history' }).click()
  await expect(pulseHistory).toContainText('verified_corrected')
  await flow.getByRole('button', { name: 'Complete review' }).click()
  await expect(flow.locator('.cf-status')).toContainText('reviewed')
  await expect(flow.getByRole('button', { name: 'Finalize' })).toBeEnabled()
  let finalizeDialogType = ''
  page.once('dialog', (dialog) => { finalizeDialogType = dialog.type(); void dialog.accept() })
  await flow.getByRole('button', { name: 'Finalize' }).click()
  expect(finalizeDialogType).toBe('confirm')
  await expect(flow).toContainText('finalized')
  await page.screenshot({ path: path.join(evidence, '09-finalized.png'), fullPage: true })
  await expect(flow.getByRole('button', { name: 'Generate benchmark' })).toBeEnabled()
  await flow.getByRole('button', { name: 'Generate benchmark' }).click()
  await expect(flow.locator('.cf-probabilities')).toBeVisible()
  await expect(flow).toContainText('Prediction history')
  await expect(flow).toContainText(/SHAP explains this benchmark model/)
  await page.screenshot({ path: path.join(evidence, '10-prediction-shap.png'), fullPage: true })

  const persistedRecords = await request.get(`${api}/api/reports/${pdfReport.id}/clinical-records`, { headers: clinicianAHeaders })
  expect(persistedRecords.status()).toBe(200)
  const recordId = (await persistedRecords.json()).records[0].id
  const predictionHistoryResponse = await request.get(`${api}/api/clinical-records/${recordId}/predictions`, { headers: clinicianAHeaders })
  expect(predictionHistoryResponse.status()).toBe(200)
  const predictionHistory = (await predictionHistoryResponse.json()).predictions
  expect(predictionHistory).toHaveLength(1)
  const prediction = predictionHistory[0]
  const probabilitySum = Object.values(prediction.model_probabilities).reduce((sum, value) => sum + value, 0)
  expect(probabilitySum).toBeCloseTo(1, 5)
  expect(prediction.input_snapshot.feature_order).toEqual([
    'age', 'temperature', 'pulse', 'systolic_blood_pressure', 'diastolic_blood_pressure', 'bmi', 'hba1c', 'fasting_blood_glucose',
  ])
  const explanationResponse = await request.get(`${api}/api/predictions/${prediction.id}/explanation`, { headers: clinicianAHeaders })
  expect(explanationResponse.status()).toBe(200)
  const explanation = await explanationResponse.json()
  expect(explanation.class_order).toEqual(['low risk', 'mid risk', 'high risk'])
  for (const label of explanation.class_order) {
    const contributionSum = explanation.base_values[label] + Object.values(explanation.shap_values[label]).reduce((sum, value) => sum + value, 0)
    expect(contributionSum).toBeCloseTo(prediction.model_probabilities[label], 5)
  }
  const duplicatePrediction = await request.post(`${api}/api/clinical-records/${recordId}/predictions`, { headers: clinicianAHeaders, data: {} })
  expect(duplicatePrediction.status(), 'duplicate prediction is rejected').toBe(409)

  await pdfInput.setInputFiles(incompletePath)
  await reportPanel.getByRole('button', { name: 'Upload report' }).click()
  await expect(reportPanel.getByRole('status')).toContainText('Report uploaded')
  const reportsAfterIncomplete = await request.get(`${api}/api/patients/${patientA.id}/reports`, { headers: clinicianAHeaders })
  const incompleteReport = (await reportsAfterIncomplete.json()).reports.find((item) => item.original_filename === path.basename(incompletePath))
  expect(incompleteReport, 'incomplete synthetic report is persisted').toBeTruthy()
  await flow.getByLabel('Report').selectOption(incompleteReport.id)
  await flow.getByRole('button', { name: 'Run OCR' }).click()
  await expect(flow.getByRole('status')).toContainText('OCR attempt saved')
  await flow.getByRole('button', { name: 'Create clinical record' }).last().click()
  await expect(flow).toContainText(/Clinical record v1/)
  await flow.getByRole('button', { name: 'Start / reopen review' }).click()
  const incompleteValueKeys = await flow.locator('.cf-value').evaluateAll((cards) => cards.map((card) => card.dataset.fieldKey))
  for (const fieldKey of incompleteValueKeys) {
    const card = flow.locator(`.cf-value[data-field-key="${fieldKey}"]`)
    const status = (await card.locator('header span').innerText()).trim()
    if (status !== 'verified_original' && status !== 'verified_corrected' && status !== 'verified_missing') {
      await card.getByRole('button', { name: 'Verify' }).click()
      await expect(card.locator('header span')).toHaveText(/verified_(original|corrected|missing)/)
    }
  }
  await flow.getByRole('button', { name: 'Complete review' }).click()
  let missingFinalizeDialogType = ''
  page.once('dialog', (dialog) => { missingFinalizeDialogType = dialog.type(); void dialog.accept() })
  await flow.getByRole('button', { name: 'Finalize' }).click()
  expect(missingFinalizeDialogType).toBe('confirm')
  await expect(flow).toContainText('finalized')
  await expect(flow).toContainText('Not eligible: bmi, hba1c')
  await expect(flow.getByRole('button', { name: 'Generate benchmark' })).toBeDisabled()
  await page.screenshot({ path: path.join(evidence, '11-missing-feature-warning.png'), fullPage: true })

  const refreshed = await request.post(`${api}/api/auth/refresh`, { data: { refresh_token: reviewerTokens.refresh_token } })
  expect(refreshed.status()).toBe(200)
  const reusedRefresh = await request.post(`${api}/api/auth/refresh`, { data: { refresh_token: reviewerTokens.refresh_token } })
  expect(reusedRefresh.status()).toBe(401)

  const adminPage = await browser.newPage()
  await adminPage.goto('/')
  await adminPage.getByRole('button', { name: 'Open workspace' }).click()
  await adminPage.getByLabel('Email').fill(adminEmail)
  await adminPage.getByLabel('Password').fill(adminPassword)
  await adminPage.getByRole('button', { name: 'Sign in' }).click()
  await adminPage.locator('#report-management .report-patient-option').filter({ hasText: otherPatientRef }).waitFor()
  await adminPage.screenshot({ path: path.join(evidence, '12-administrator-cross-owner.png'), fullPage: true })

  const reviewerPage = await browser.newPage()
  await reviewerPage.goto('/')
  await reviewerPage.getByRole('button', { name: 'Open workspace' }).click()
  await reviewerPage.getByLabel('Email').fill(reviewerEmail)
  await reviewerPage.getByLabel('Password').fill(reviewerPassword)
  await reviewerPage.getByRole('button', { name: 'Sign in' }).click()
  await expect(reviewerPage.getByText('Patient management is restricted')).toBeVisible()
  await expect(reviewerPage.locator('#report-management')).toHaveCount(0)
  await reviewerPage.screenshot({ path: path.join(evidence, '13-reviewer-restrictions.png'), fullPage: true })

  const mobilePage = await browser.newPage({ viewport: { width: 390, height: 844 } })
  await mobilePage.goto('/')
  const mobileLandingOverflow = await mobilePage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(mobileLandingOverflow, 'landing page fits a mobile viewport without horizontal overflow').toBe(false)
  await mobilePage.screenshot({ path: path.join(evidence, '14-mobile-landing.png'), fullPage: true })
  await mobilePage.close()

  await page.getByRole('button', { name: 'Log out' }).click()
  await expect(page.getByRole('button', { name: 'Open workspace' })).toBeVisible()

  expect(serverErrors, 'no server-side HTTP 5xx responses occurred').toEqual([])
  expect(pageErrors, 'no uncaught browser errors occurred').toEqual([])
  expect(consoleErrors, 'no browser console errors occurred').toEqual([])
  await fs.writeFile(path.join(evidence, 'browser-diagnostics.json'), JSON.stringify({
    test: testInfo.title,
    console_error_count: consoleErrors.length,
    expected_http_error_console_count: expectedHttpErrorConsole.length,
    page_error_types: pageErrors,
    server_error_routes: serverErrors,
  }, null, 2))
})
