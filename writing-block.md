# MATERNALAI
## Master Software Development Plan and Codex Instructions

**Project:** MaternalAI – AI-Based Maternal Health Report Analysis System  
**Project Type:** Undergraduate Computer Science Engineering Project  
**Development Approach:** Modular Full-Stack Application  
**Primary Goal:** Build a working prototype that digitises antenatal medical reports, extracts relevant clinical information, supports maternal health risk analysis and provides explainable results through a user-friendly dashboard.

---

# 1. PROJECT OVERVIEW

MaternalAI is an AI-assisted maternal health report analysis platform designed to simplify the processing and organisation of antenatal medical reports.

During pregnancy, healthcare professionals review different medical documents, including laboratory reports, blood test results and antenatal examination records. These documents may be available as scanned PDFs, photographs or digital files.

Manually reviewing multiple documents and transferring clinical values into digital records can be time-consuming.

MaternalAI aims to address this problem through an integrated software platform.

The application will allow users to:

1. Upload antenatal medical reports.
2. Extract text from uploaded documents using OCR.
3. Identify and organise relevant maternal health parameters.
4. Validate and review extracted clinical information.
5. Apply machine-learning models to estimate maternal health risk when suitable validated data are available.
6. Explain predictions using Explainable AI.
7. View patient information and analytical results through a dashboard.
8. Generate organised reports for healthcare-professional review.

**Important:** MaternalAI is a decision-support prototype. It must not claim to diagnose medical conditions, prescribe treatment or replace qualified healthcare professionals.

# 2. PROJECT OBJECTIVES

The development must achieve the following objectives:

- Develop a web-based platform for uploading antenatal medical reports.
- Support PDF and common image formats.
- Extract text from uploaded documents using OCR.
- Identify relevant clinical parameters from extracted text.
- Convert unstructured medical information into structured data.
- Implement appropriate data validation and preprocessing.
- Investigate and develop a suitable maternal health risk-classification model.
- Integrate explainable AI to communicate the factors influencing predictions.
- Provide a dashboard for reviewing reports and patient information.
- Maintain modularity, reliability, privacy and maintainability.

# 3. TECHNOLOGY STACK

Use the following technology stack throughout the project unless a technical limitation requires a documented change.

## Frontend

- React.js
- Vite
- Tailwind CSS
- React Router
- Axios
- Recharts for dashboard visualisations
- Lucide React for icons

Responsibilities:

- User interface
- Report upload
- Patient management screens
- Extracted information display
- Clinical data verification
- Risk prediction display
- SHAP explanation visualisation
- Dashboard and report generation

## Backend

- Python
- FastAPI
- Uvicorn
- Pydantic
- SQLAlchemy

Responsibilities:

- REST API
- File validation
- OCR processing
- Clinical information extraction
- Data preprocessing
- ML model integration
- SHAP explanation generation
- Database operations

## OCR and Document Processing

- Tesseract OCR
- Pytesseract
- PyMuPDF
- Pillow
- OpenCV

## Data Processing and Machine Learning

- Pandas
- NumPy
- Scikit-learn
- SHAP
- Joblib

## Database

- PostgreSQL
- SQLAlchemy ORM

Use PostgreSQL for patient records, report metadata, extracted clinical information and prediction history.

Do not store unnecessary original medical documents permanently without a clear storage and security requirement.

# 4. OVERALL SYSTEM ARCHITECTURE

The application should follow a modular architecture.

### Main architecture flow

USER
↓
REACT FRONTEND
↓
FASTAPI BACKEND
↓
DOCUMENT PROCESSING MODULE
↓
OCR TEXT EXTRACTION
↓
CLINICAL DATA EXTRACTION
↓
DATA VALIDATION AND PREPROCESSING
↓
MACHINE LEARNING RISK PREDICTION
↓
SHAP EXPLAINABILITY
↓
DATABASE AND RESULT MANAGEMENT
↓
DASHBOARD AND REPORT GENERATION
↓
HEALTHCARE PROFESSIONAL REVIEW

### Architectural responsibilities

**Frontend layer:**

Provides the interface through which users upload reports, review extracted information, manage records and view analytical results.

**Backend API layer:**

Receives frontend requests, validates input, communicates with the processing modules and returns structured responses.

**Document processing layer:**

Handles PDF and image files and converts document content into machine-readable text.

**Clinical extraction layer:**

Identifies relevant clinical parameters and maps them into a standardised data structure.

**Machine learning layer:**

Uses validated structured clinical data to estimate maternal health risk.

**Explainability layer:**

Uses SHAP to explain the influence of input features on a model prediction.

**Database layer:**

Stores application records, report metadata, verified clinical parameters and prediction history.

**Presentation layer:**

Displays the processed information and analytical results in a clear dashboard.

# 5. DEVELOPMENT PHASES AND MODULES

Develop the application in the following order. Each module must be completed and tested independently before integration with the next module.

---

## PHASE 1 – PROJECT FOUNDATION

### Objective

Create a clean and maintainable full-stack project structure.

### Required folder structure

```text
maternalai/
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── assets/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── layouts/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── context/
│   │   ├── utils/
│   │   ├── App.jsx
│   │   └── main.jsx
│   ├── package.json
│   └── vite.config.js
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── routes/
│   │   ├── core/
│   │   ├── database/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── modules/
│   │   │   ├── ocr/
│   │   │   ├── extraction/
│   │   │   ├── preprocessing/
│   │   │   ├── prediction/
│   │   │   └── explainability/
│   │   └── main.py
│   ├── requirements.txt
│   └── .env.example
│
├── ml/
│   ├── datasets/
│   ├── notebooks/
│   ├── preprocessing/
│   ├── training/
│   ├── evaluation/
│   └── saved_models/
│
├── sample_reports/
│
├── docs/
│
├── .gitignore
└── README.md
```

### Tasks

1. Initialise the React + Vite frontend.
2. Set up the FastAPI backend.
3. Configure backend/frontend communication.
4. Configure environment variables.
5. Create a basic health-check endpoint.
6. Establish a consistent API response format.
7. Add basic error handling.
8. Document installation and startup commands.

### Completion criteria

The frontend must run successfully, the backend must start successfully, and the frontend must be able to communicate with the backend.

---

## PHASE 2 – MODULE 1: REPORT UPLOAD AND OCR

### Objective

Allow users to upload antenatal reports and extract their text.

This is the first functional module and must be completed before proceeding to clinical data extraction.

### Supported formats

- PDF
- PNG
- JPG
- JPEG

### Frontend functionality

Create a report-upload interface containing:

- Drag-and-drop upload area.
- Browse file button.
- Selected filename and file size.
- File type validation.
- Upload and extract button.
- Loading indicator.
- OCR processing status.
- Extracted text display.
- Copy extracted text button.
- Clear/reset option.
- Error messages when processing fails.

### Backend functionality

Create an endpoint:

`POST /api/ocr`

Processing flow:

1. Receive the uploaded file.
2. Validate the file extension.
3. Validate the file size.
4. Reject empty or invalid files.
5. For PDFs, open the document using PyMuPDF.
6. Render PDF pages into images.
7. For image files, process the image using Pillow.
8. Apply suitable image preprocessing when required.
9. Run Tesseract OCR.
10. Extract text page by page.
11. Combine the extracted text in page order.
12. Return the extracted text and processing information.

### Initial implementation constraints

- Maximum upload size: 15 MB.
- Maximum PDF pages: 10.
- Do not permanently store uploaded files in this initial module.
- Use synthetic or de-identified reports for testing.
- OCR output must be treated as unverified text.

### Example API response

```json
{
  "success": true,
  "filename": "sample_report.pdf",
  "page_count": 2,
  "character_count": 1250,
  "extracted_text": "Sample extracted medical report text..."
}
```

### Completion criteria

The module must successfully process supported PDF and image files and display the extracted text.

Test clear images, multi-page PDFs, blank files, invalid files, oversized files and low-quality scans.

---

## PHASE 3 – MODULE 2: CLINICAL DATA EXTRACTION

### Objective

Convert OCR-generated unstructured text into structured maternal health information.

This is a critical stage because the machine-learning module will depend on the quality of the extracted clinical data.

### Proposed clinical parameters

Start by investigating the extraction of the following fields:

**Patient and pregnancy information**

- Patient identifier
- Age
- Gestational age
- Pregnancy-related information, where available

**Clinical measurements**

- Systolic blood pressure
- Diastolic blood pressure
- Haemoglobin
- Blood glucose
- Weight
- Other relevant laboratory parameters supported by the selected dataset and clinical guidance

Do not assume that every report contains every parameter.

### Processing flow

OCR text
↓
Text cleaning
↓
Identify relevant field names
↓
Extract corresponding values
↓
Identify measurement units
↓
Normalise values where appropriate
↓
Validate extracted information
↓
Return structured JSON

### Implementation approach

Start with a rule-based extraction system using Python regular expressions and configurable field mappings.

Create separate extraction functions for different clinical parameters.

The system should support variations in terminology, such as:

- Hb / Haemoglobin
- BP / Blood Pressure
- FBS / Fasting Blood Sugar

Do not assume all values are written in the same format.

### Important requirement

Every extracted value should have a traceable source in the original OCR text.

Where possible, return:

- Extracted value
- Unit
- Source text
- Confidence or verification status

If a field cannot be extracted reliably, mark it as missing or requiring manual verification.

Never invent a missing clinical value.

### Frontend functionality

Create a clinical information review screen.

Display extracted parameters in an editable form.

Allow the user to:

- Review extracted values.
- Correct incorrect values.
- Confirm valid values.
- Identify missing fields.
- Save verified information.

### Completion criteria

Given sample OCR text, the system should identify supported clinical parameters and return structured information that users can review and verify.

---

## PHASE 4 – MODULE 3: DATA PROCESSING AND VALIDATION

### Objective

Prepare structured clinical information for machine-learning analysis.

### Tasks

1. Handle missing values.
2. Identify duplicate or inconsistent records.
3. Standardise measurement units.
4. Validate numerical formats.
5. Identify values outside configurable validation ranges.
6. Detect incomplete input records.
7. Encode categorical features where necessary.
8. Apply the same preprocessing during training and prediction.

### Important considerations

Clinical validation rules must be based on reliable medical references and reviewed by qualified professionals.

Do not automatically delete unusual values simply because they are outside an expected range.

A clinically unusual value may be important and must be flagged for review rather than silently modified.

### Completion criteria

The module should produce a clean, validated and structured data representation while preserving the original extracted values and recording any corrections.

---

## PHASE 5 – MODULE 4: MATERNAL HEALTH RISK PREDICTION

### Objective

Develop a machine-learning model that can estimate maternal health risk using structured clinical information.

This module must only be implemented after identifying an appropriate dataset.

### Dataset requirements

Investigate publicly available and ethically usable maternal health datasets.

The dataset should have:

- Relevant clinical parameters.
- Clearly defined target labels.
- Adequate sample size.
- Documented source and collection context.
- Sufficient representation of the intended population.
- Permission for the intended research use.

Do not assume that every dataset containing maternal health information is suitable for the same prediction task.

### Candidate algorithms

Investigate and compare:

1. Logistic Regression
2. Decision Tree
3. Random Forest
4. Support Vector Machine
5. K-Nearest Neighbours

Select the model based on actual experimental evaluation.

### Model development pipeline

Dataset
↓
Data inspection
↓
Exploratory data analysis
↓
Missing-value handling
↓
Feature selection
↓
Preprocessing
↓
Train/test split
↓
Model training
↓
Model comparison
↓
Evaluation
↓
Model saving
↓
Backend integration

### Evaluation metrics

Do not rely only on accuracy.

Evaluate:

- Accuracy
- Precision
- Recall
- F1-score
- Confusion matrix
- ROC-AUC where appropriate
- Class-wise performance
- Calibration where appropriate

Pay particular attention to sensitivity and false-negative behaviour because maternal health risk assessment is a safety-sensitive application.

Avoid data leakage during preprocessing, feature selection and model evaluation.

### Risk classification

The intended system may display:

- Low Risk
- Moderate Risk
- High Risk

However, these categories must match the actual target labels and clinical meaning of the selected dataset.

If the available dataset does not support these three classes, do not artificially create them.

### Backend endpoint

Proposed endpoint:

`POST /api/prediction`

Input: Verified structured clinical parameters.

Output:

- Prediction category.
- Model version.
- Relevant confidence or probability information, if properly calibrated.
- Input validation status.

Clearly communicate uncertainty and limitations.

### Completion criteria

The selected model must be trained, evaluated, documented and integrated into the backend. Its limitations must be clearly recorded.

---

## PHASE 6 – MODULE 5: EXPLAINABLE AI USING SHAP

### Objective

Explain which clinical parameters contribute to the model's prediction.

A risk category alone is insufficient for a useful decision-support interface.

### Technology

SHAP (SHapley Additive exPlanations).

### Tasks

1. Integrate SHAP with the trained model.
2. Generate feature contribution values.
3. Identify important input features.
4. Generate local explanations for individual predictions.
5. Create suitable visualisations.
6. Display explanations in the frontend.

### Example presentation

For a hypothetical model output, the explanation screen may show:

- Blood pressure: contribution to model output.
- Haemoglobin: contribution to model output.
- Blood glucose: contribution to model output.
- Other validated input features.

These are illustrative examples, not established clinical conclusions.

### Frontend visualisation

Use:

- Feature contribution bar chart.
- Positive and negative contribution indicators.
- Explanation summary.
- Model limitation notice.

Do not present SHAP feature importance as proof of medical causation.

### Completion criteria

For a valid model prediction, the system must generate and display an explanation consistent with the model output.

---

## PHASE 7 – MODULE 6: DATABASE AND PATIENT MANAGEMENT

### Objective

Implement persistent storage and organised patient information management.

### Database entities

Design suitable database tables for:

**Users**
- User ID
- Name
- Email
- Password hash
- Role
- Created date

**Patients**
- Patient ID
- Patient reference
- Name, if required
- Age
- Relevant pregnancy information
- Created date

**Reports**
- Report ID
- Patient ID
- Filename
- File type
- Upload date
- Processing status

**Clinical Records**
- Record ID
- Patient ID
- Report ID
- Clinical parameters
- Verification status
- Updated date

**Predictions**
- Prediction ID
- Patient ID
- Model version
- Prediction category
- Prediction timestamp

**Explanations**
- Explanation ID
- Prediction ID
- Feature contribution information

### Tasks

- Configure PostgreSQL.
- Create database models.
- Implement database migrations.
- Implement CRUD APIs.
- Add appropriate user access controls.
- Store prediction history.
- Maintain links between patients, reports and extracted information.

### Privacy requirements

- Never store passwords in plain text.
- Use secure authentication.
- Implement role-based access.
- Protect sensitive health information.
- Avoid exposing patient details in application logs.
- Use appropriate access and retention policies.

Do not expose the database publicly.

---

## PHASE 8 – MODULE 7: DASHBOARD AND FRONTEND INTEGRATION

### Objective

Create the complete MaternalAI user interface by connecting all implemented modules.

The dashboard should provide an organised overview of the application.

### Main application pages

**1. Login page**

Secure user authentication.

**2. Dashboard**

Display:

- Total patient records.
- Total uploaded reports.
- Reports awaiting verification.
- Completed analysis records.
- Recent activity.

Only show counts derived from actual database records.

**3. Patient management**

- View patient records.
- Add patient records where authorised.
- Search patients.
- Open patient details.
- View previous reports.

**4. Report upload**

- Upload antenatal reports.
- View OCR processing status.
- Display extracted text.

**5. Clinical data review**

- Display extracted clinical parameters.
- Allow corrections.
- Verify information.
- Identify missing values.

**6. Risk analysis**

- Display model prediction.
- Display applicable confidence or probability information.
- Show model limitations.

**7. Explainability**

- Display SHAP visualisations.
- Explain feature contributions.
- Provide understandable descriptions.

**8. Report history**

- View previously processed reports.
- View prediction history.
- Access previous explanations.

**9. Report generation**

Generate an organised summary containing:

- Patient reference.
- Report details.
- Extracted clinical parameters.
- Verification status.
- Model output, if available.
- Explanation summary.
- Disclaimer and clinician-review notice.

### UI design requirements

Build a professional healthcare dashboard.

Design direction:

- Clean and modern.
- Light theme as the initial default.
- White and soft neutral backgrounds.
- Teal, blue and subtle green accents.
- Clear typography.
- Consistent spacing.
- Responsive layout.
- Sidebar navigation.
- Professional cards and tables.
- Accessible form controls.

Avoid excessive animations and decorative elements.

The interface should prioritise readability and usability.

---

# 6. COMPLETE APPLICATION WORKFLOW

The final application should follow this workflow.

### Step 1: User authentication

The authorised user logs into MaternalAI.

### Step 2: Patient selection

The user selects an existing patient record or creates a new record if authorised.

### Step 3: Report upload

The user uploads a PDF or image containing antenatal medical information.

### Step 4: OCR processing

The backend processes the document and extracts machine-readable text.

### Step 5: Clinical information extraction

The extraction module identifies relevant parameters from the OCR output.

### Step 6: Clinical verification

The user reviews the extracted parameters, corrects errors and confirms the information.

### Step 7: Data preprocessing

The system validates and prepares the verified data for analysis.

### Step 8: Risk prediction

The trained and validated machine-learning model generates a risk estimate, if the required inputs are available.

### Step 9: Explainability

SHAP generates an explanation of the model output.

### Step 10: Dashboard presentation

The application displays the extracted information, prediction and explanation.

### Step 11: Report management

The processed information and analysis history are saved according to the application's privacy and storage policies.

### Step 12: Healthcare professional review

A qualified healthcare professional reviews the available information and makes all clinical decisions.

---

# 7. API DESIGN

Use a consistent REST API structure.

Proposed endpoints:

```text
GET    /api/health

POST   /api/ocr

POST   /api/extraction

POST   /api/validation

POST   /api/prediction

POST   /api/explanation

POST   /api/auth/login

POST   /api/auth/register

GET    /api/patients

POST   /api/patients

GET    /api/patients/{patient_id}

PUT    /api/patients/{patient_id}

DELETE /api/patients/{patient_id}

GET    /api/reports

POST   /api/reports

GET    /api/predictions/{patient_id}
```

These are proposed endpoint names. Adjust the final routes to maintain consistency with the implemented services.

Use Pydantic schemas for request and response validation.

Keep processing logic inside separate service modules instead of placing all implementation code inside `main.py`.

# 8. TESTING STRATEGY

Every module must have independent tests.

### OCR testing

- Clear PNG image.
- Clear JPG image.
- Single-page PDF.
- Multi-page PDF.
- Empty file.
- Unsupported file.
- Oversized file.
- Poor-quality scan.

### Clinical extraction testing

- Correctly formatted values.
- Different field-name variations.
- Missing parameters.
- Different units.
- Invalid numerical values.
- Multiple values for the same field.

### Machine-learning testing

- Train/test separation.
- Data leakage checks.
- Class imbalance.
- Cross-validation where suitable.
- Class-wise performance.
- Confusion matrix.
- Model reproducibility.

### Explainability testing

- SHAP output for valid predictions.
- Feature-name mapping.
- Explanation consistency.
- Handling unsupported or invalid inputs.

### Integration testing

Verify that data passes correctly between all modules.

### End-to-end testing

Test the complete workflow from report upload to final dashboard presentation.

# 9. SECURITY AND ETHICAL REQUIREMENTS

MaternalAI processes sensitive health-related information.

Therefore:

1. Use synthetic or de-identified data during development.
2. Never upload real patient reports to public services without appropriate authorisation and safeguards.
3. Validate every uploaded file.
4. Protect API endpoints.
5. Use authentication and authorisation.
6. Avoid storing unnecessary sensitive information.
7. Do not expose patient details through logs.
8. Use secure database access.
9. Keep clinical predictions clearly labelled as estimates.
10. Require healthcare-professional review.
11. Document dataset limitations and possible model bias.
12. Do not generate treatment or medication recommendations without an appropriate clinically validated framework.

# 10. CODEX DEVELOPMENT INSTRUCTIONS

Follow these rules throughout development.

**Rule 1 – Work incrementally**

Do not attempt to build the complete application in one operation. Develop one module at a time.

**Rule 2 – Inspect before modifying**

Before editing existing files, inspect the current project structure and existing implementation. Do not overwrite working code unnecessarily.

**Rule 3 – Explain implementation**

Before implementing a module, explain:

- What the module does.
- Which files will be created or modified.
- How the module works.
- Which APIs it uses.
- How it connects to other modules.

**Rule 4 – Test every module**

After implementation, run the application and execute relevant tests. Fix errors before proceeding.

**Rule 5 – Maintain modularity**

Keep OCR, clinical extraction, preprocessing, prediction and explainability as separate services.

**Rule 6 – Avoid fake functionality**

Do not create hardcoded predictions, fabricated patient counts, fake OCR output or dummy model accuracy and present them as real results.

Mock data may be used for UI development, but it must be clearly labelled as demonstration data.

**Rule 7 – Document all changes**

Maintain README.md and update documentation whenever the architecture or implementation changes.

**Rule 8 – Preserve compatibility**

Do not break previously working modules while implementing new ones.

**Rule 9 – Handle errors properly**

Provide meaningful frontend and backend error messages.

**Rule 10 – Keep the system runnable**

At every development stage, maintain clear commands to start the frontend and backend.

# 11. EXPECTED FINAL DELIVERABLE

The completed MaternalAI project should contain:

- A working React frontend.
- A working FastAPI backend.
- An OCR-based medical report upload system.
- A clinical data extraction module.
- A clinical data verification interface.
- A preprocessing pipeline.
- A documented and evaluated maternal-risk prediction model, if suitable data are available.
- SHAP-based explanations for model predictions.
- A PostgreSQL database.
- Patient and report management.
- An integrated healthcare dashboard.
- Report generation.
- API documentation.
- Module-wise testing.
- Installation and deployment documentation.

# 12. IMMEDIATE DEVELOPMENT PRIORITY

Do not start implementing every module immediately.

Begin with the following tasks:

**Task 1:** Inspect the existing MaternalAI project directory and identify what has already been implemented.

**Task 2:** Report the existing frontend, backend, dependencies and working features.

**Task 3:** Identify missing components in the project foundation.

**Task 4:** Set up or repair the React + Vite frontend and FastAPI backend.

**Task 5:** Implement and test Module 1 – Report Upload and OCR.

**Task 6:** Once Module 1 works correctly, proceed to Module 2 – Clinical Data Extraction.

Do not proceed to a later module until the current module has passed its basic tests.

---

# FINAL INSTRUCTION TO CODEX

You are acting as the lead full-stack software engineer for the MaternalAI project.

Your responsibility is to help develop a complete, modular, maintainable and functional AI-assisted maternal health report analysis application based on this development plan.

Treat this document as the primary project specification.

First inspect the existing repository. Do not assume that the project is empty or that previously implemented functionality is missing.

After inspecting the repository, provide a short implementation-status report and recommend the next concrete development task.

Then implement the project incrementally, following the phases and module dependencies described above.

Prioritise correctness, modularity, testing, data integrity and a usable frontend over rushing to implement every feature.

Never fabricate clinical data, model results or performance metrics.

Maintain a clear distinction between implemented functionality and planned functionality.

The final application should demonstrate the complete proposed MaternalAI workflow while making it clear that AI-generated outputs are for healthcare-professional decision support and not medical diagnosis.