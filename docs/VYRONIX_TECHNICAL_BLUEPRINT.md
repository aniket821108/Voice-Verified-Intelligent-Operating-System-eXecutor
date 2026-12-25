# VYRONIX: Master Technical Architecture Blueprint
## Voice-Verified Intelligent Operating System eXecutor

**Document Version:** 1.0.0-DRAFT  
**Author:** Principal Software Architect & Cybersecurity Specialist  
**Target Platform:** Windows 10 / Windows 11 (x86_64)  
**Status:** Architecture Specification — Awaiting Executive Sign-Off  

---

## 1. Executive Summary

**VYRONIX** (*Voice-Verified Intelligent Operating System eXecutor*) is an enterprise-grade, privacy-first personal AI operating system controller designed natively for Windows. It provides voice-driven computer interaction, speaker biometric verification, natural language desktop automation across 15 core functional domains, an extensible Model Context Protocol (MCP) integration pipeline, and a specialized, approval-based career discovery and application workflow.

Unlike typical conversational AI wrappers or fragile coordinate-based macros, VYRONIX separates **intent understanding and workflow planning** from **deterministic tool execution**. Operating-system-level actions are mediated by a centralized Authorization Engine enforcing strict risk tiering (Levels 0–4), voice biometric validation, explicit human confirmation for irreversible operations, and audit logging.

By leveraging sanitized architectural components from the provided **JobCraft** reference repository, VYRONIX incorporates ATS-compatible job discovery, resume tailoring, and DOM-aware application autofill, while enforcing an absolute **Option B: Approval-Based Submission** policy that ensures the AI cannot autonomously submit job applications.

---

## 2. Feasibility Analysis

| Functional Domain | Feasibility | Technical Enablers & Operating System Boundaries | Challenges & Mitigations |
| :--- | :---: | :--- | :--- |
| **Wake Word & Voice Activity** | **HIGH** | `openWakeWord` running on ONNX Runtime; low-power background microphone stream. | False triggers mitigated via 2-stage verification (acoustic energy threshold + model confidence > 0.85). |
| **Speaker Biometrics** | **HIGH** | `SpeechBrain` / `ECAPA-TDNN` generating 192-dimensional speaker embeddings; cosine similarity matching. | Acoustic drift & replay attacks. Mitigated via enrollment sample averaging, dynamic noise floor subtraction, and PIN/native fallback. |
| **Local Speech-to-Text** | **HIGH** | `faster-whisper` (int8 quantized base/small models via CTranslate2). | Sub-second latency on modern multi-core CPUs; GPU optional (CUDA fallback). |
| **Desktop Automation** | **HIGH** | Windows UI Automation (`pywinauto`), Windows Win32 API (`pywin32`), and PowerShell command abstraction. | UAC privilege boundaries. VYRONIX operates as an un-elevated user process; administrative actions require native UAC prompts. |
| **Browser Automation** | **HIGH** | `Playwright` (Chromium / Firefox) + Custom Manifest v3 Browser Companion Extension. | Anti-bot detection (Cloudflare, reCAPTCHA). Mitigated via human-in-the-loop handoff; strictly zero CAPTCHA bypass. |
| **Job Discovery & Autofill** | **HIGH** | `JobSpy` multi-portal scraping + Layout-aware DOM extraction + Semantic field mapping. | Volatile job board DOM structures. Mitigated via structural semantic matching (ARIA roles, label tags, autocomplete attributes). |
| **Personal Knowledge Base (RAG)** | **HIGH** | `SentenceTransformers` (`all-MiniLM-L6-v2`) + `ChromaDB` (or `sqlite-vec`). | Hallucination prevention. Mitigated by strict zero-shot extraction, missing field flags (`UNKNOWN`), and citation attribution. |
| **Model Context Protocol (MCP)** | **HIGH** | Official Python MCP SDK (`mcp`) over stdio and Server-Sent Events (SSE). | Untrusted external tools. Mitigated by MCP Client isolation, parameter validation schemas, and explicit tool allowlisting. |

---

## 3. Existing JobCraft Repository Audit

The `reference_cleaned/` codebase was audited for architectural reuse across all candidate modules:

```
Reference Audit Summary:
Total Candidate Files Evaluated: 13 modules + Chrome Extension
Safe Cleaned Baseline: 0 Hardcoded Secrets | 0 Personal Identifiers (PII)
```

### Detailed Component Evaluation

#### 1. `searcher.py` (163 lines)
- **Functionality:** Wraps `jobspy.scrape_jobs` to query LinkedIn, Indeed, Glassdoor, ZipRecruiter, and Google Jobs with title, location, and distance filters. Normalizes results and records them to SQLite.
- **Dependencies:** `jobspy`, `pandas`, `database`.
- **Limitations:** Synchronous and blocking; lacks structured backoff or per-portal rate-limit throttling; coupled to legacy flat database calls.
- **Security Assessment:** No secrets in cleaned state. Network calls require timeout limits and proxy configuration to avoid IP blacklisting.

#### 2. `job_scout.py` (704 lines)
- **Functionality:** Curated company careers page search, referral contact discovery, LaTeX template loading, project ranking/scoring, and ATS clean URL normalization.
- **Dependencies:** `requests`, `urllib.parse`, `shutil`, `subprocess`.
- **Limitations:** Monolithic script mixing scraping, referral heuristic generation, LaTeX compilation (`pdflatex`), and resume scoring in one file.
- **Security Assessment:** Directly executes shell commands via `subprocess.run(["pdflatex", ...])`. Requires sandboxed execution and strict filename sanitization against LaTeX injection.

#### 3. `rag_engine.py` (505 lines)
- **Functionality:** Resolves form fields, matches options from an answer bank, and generates personalized candidate pitches.
- **Dependencies:** `google.generativeai`, `database`, `outreach`.
- **Limitations:** Relies on cloud Gemini APIs without local LLM fallback; naive prompt-based matching rather than true dense vector retrieval; prone to hallucination without strict ground-truth constraints.
- **Security Assessment:** Cloud API dependency. Candidate PII was purged; new architecture must isolate local RAG embeddings from external APIs.

#### 4. `form_filler.py` (321 lines) & `playwright_extractor.py` (144 lines)
- **Functionality:** `playwright_extractor.py` provides clean dataclasses (`LayoutElement`, `LayoutData`, `PlaywrightFormDOM`) for extracting interactive inputs, selects, textareas, file uploads, and radio groups. `form_filler.py` maps extracted layout schemas to candidate data.
- **Dependencies:** `playwright.async_api`, `google.generativeai`.
- **Limitations:** Lacks human approval gate; attempts full autofill without interactive validation.
- **Security Assessment:** Excellent DOM extraction logic in `playwright_extractor.py`. Must enforce Option B approval gate before submission.

#### 5. `automator.py` (331 lines)
- **Functionality:** Playwright synchronous automation script that launches Chromium, navigates to application URLs, invokes autofill, and uploads resumes.
- **Dependencies:** `playwright.sync_api`, `tailor`, `database`.
- **Limitations:** Synchronous blocking execution freezes GUI; lacks approval checkpoints; fragile selector timeouts.
- **Security Assessment:** High risk if run autonomously. Must be refactored into an asynchronous workflow with mandatory user confirmation at the review screen.

#### 6. `generator.py` (210 lines) & `resume_engine.py` (114 lines)
- **Functionality:** `generator.py` formats Word (`.docx`) resumes and plain text cover letters via `python-docx`. `resume_engine.py` tailors LaTeX templates and invokes `pdflatex`.
- **Dependencies:** `python-docx`, `pdflatex` CLI.
- **Limitations:** LaTeX engine requires local TeX Live/MiKTeX distribution (>3 GB), which may not be present on all systems.
- **Security Assessment:** `generator.py` is clean and safe. LaTeX execution requires input sanitization against command injection.

#### 7. `tailor.py` (379 lines)
- **Functionality:** Extracts job description keywords, generates match analysis summaries, and tailors candidate bullet points.
- **Dependencies:** `google.generativeai`, `generator`, `database`.
- **Limitations:** Can hallucinate skills if unconstrained.
- **Security Assessment:** Must be constrained strictly to the candidate's verified knowledge base.

#### 8. `tracker.py` (262 lines)
- **Functionality:** Connects via IMAP to scan recruiter emails for confirmations, interview requests, and rejections.
- **Dependencies:** `imaplib`, `email`, `google.generativeai`.
- **Limitations:** Legacy IMAP protocol requires storing app passwords.
- **Security Assessment:** Plaintext email credentials are high risk. Must be replaced with OAuth2 or an MCP Gmail integration.

#### 9. `database.py` (561 lines)
- **Functionality:** Raw SQLite operations for jobs, profiles, applications, and follow-ups.
- **Dependencies:** `sqlite3`.
- **Limitations:** Raw SQL without ORM, no migration support (Alembic), no connection pooling, and lack of field-level encryption for sensitive profile attributes.
- **Security Assessment:** Requires migration to SQLAlchemy ORM with encrypted local storage for sensitive credentials.

#### 10. `extension/` (Chrome Manifest v3 Extension)
- **Functionality:** Live browser companion featuring DOM scrapers (`content.js`), side panel controls (`side_panel.js`), and direct communication with localhost.
- **Dependencies:** Chrome Extension APIs (Manifest v3).
- **Limitations:** Hardcoded `http://localhost:5000` endpoints; lack of authentication between extension and local backend.
- **Security Assessment:** Vulnerable to unauthorized local web applications issuing commands. Must implement local token-based WebSocket/HTTP authentication.

---

## 4. Reuse Versus Rebuild Matrix

| Component | Classification | Existing Strengths | Technical Deficiencies | Actionable Engineering Strategy in VYRONIX |
| :--- | :---: | :--- | :--- | :--- |
| **`playwright_extractor.py`** | **A (Reuse Directly)** | Robust DOM layout dataclasses; clean ARIA role and label extraction. | Minor typing hardening required. | Import directly into `vyronix.services.job.autofill.extractor`. |
| **`generator.py`** | **A (Reuse Directly)** | High-quality DOCX table and border generation with `python-docx`. | Fixed styling templates. | Adapt as primary fallback document generator when LaTeX is unavailable. |
| **`searcher.py`** | **B (Reuse with Mod.)** | Multi-board JobSpy wrapper for LinkedIn, Indeed, Glassdoor. | Blocking calls, no rate-limiting backoff, lacks async concurrency. | Refactor into async worker `JobSearchWorker` with token-bucket rate limiter. |
| **`form_filler.py`** | **B (Reuse with Mod.)** | Comprehensive field-type matching heuristics. | Directly calls cloud LLM; no human-in-the-loop review state. | Decouple LLM, integrate with local RAG, and insert mandatory Approval Gate. |
| **`tailor.py`** | **B (Reuse with Mod.)** | Keyword match analysis and project relevance scoring. | Can fabricate claims if unconstrained. | Enforce strict RAG grounding: only re-rank verified facts; never invent skills. |
| **`tracker.py`** | **B (Reuse with Mod.)** | Regex email status classifiers (interview, rejection, offer). | Legacy plaintext IMAP authentication. | Rebuild transport using Google OAuth2 / MCP Gmail; reuse parsing regexes. |
| **`extension/`** | **B (Reuse with Mod.)** | Production-ready Manifest v3 UI, sidebar controls, DOM injection. | Hardcoded ports, no authentication token with desktop host. | Add localhost bearer token auth; integrate with VYRONIX FastAPI WebSocket. |
| **`resume_engine.py`** | **B (Reuse with Mod.)** | Clean LaTeX template interpolation. | Hard dependency on system `pdflatex` binary. | Add automated fallback to HTML-to-PDF (`WeasyPrint`) if TeX is missing. |
| **`rag_engine.py`** | **C (Rebuild Concepts)**| Field answer bank mapping concepts. | Cloud-only, prompt-based heuristic search, no vector embeddings. | Rebuild with `SentenceTransformers` + `ChromaDB` with strict `UNKNOWN` flags. |
| **`automator.py`** | **C (Rebuild Concepts)**| Working Playwright navigation flow. | Synchronous, blocks UI, attempts autonomous submission. | Rebuild as async state machine halting at final confirmation screen. |
| **`database.py`** | **C (Rebuild Concepts)**| Relational data model for jobs and applications. | Raw SQL, no migrations, plaintext profile fields. | Port schema to `SQLAlchemy 2.0` + `Alembic` with SQLCipher encryption. |
| **`job_scout.py`** | **C (Rebuild Concepts)**| Referral contact heuristics and ATS clean URL logic. | Monolithic 704-line script mixing 5 concerns. | Extract URL cleaning and referral heuristics into isolated micro-services. |
| **`app.py` / `login.py`** | **D (Do Not Reuse)** | Basic Flask server and interactive Playwright login. | Hardcoded secret keys, insecure session handling. | Discard completely; build clean FastAPI asynchronous core. |

---

## 5. Recommended Technology Stack & Evaluation

```
+------------------------------------------------------------------------------------+
|                                    VYRONIX STACK                                   |
+------------------------------------+-----------------------------------------------+
| Layer                              | Selected Technology                           |
+------------------------------------+-----------------------------------------------+
| Application Runtime                | Python 3.11+ (Asynchronous Core: asyncio)     |
| Backend REST & WebSocket Engine    | FastAPI + Pydantic v2 + Uvicorn               |
| Desktop GUI Architecture           | PySide6 (Qt for Python — Modern Frameless UI) |
| Wake Word Engine                   | openWakeWord (ONNX Runtime, Zero-Cloud)       |
| Speech Recognition (STT)           | faster-whisper (CTranslate2, int8 quantized)  |
| Speaker Biometrics (Verification)  | SpeechBrain ECAPA-TDNN (192-dim embeddings)   |
| Text-to-Speech (TTS)               | Kokoro-82M / Piper (Low-latency Neural TTS)   |
| Local LLM Orchestration            | Ollama (Llama-3.2-3B-Instruct / Mistral-7B)   |
| Embedding Model                    | BAAI/bge-small-en-v1.5 / all-MiniLM-L6-v2     |
| Vector Database                    | ChromaDB / sqlite-vec (Persistent, Local)     |
| Relational Database                | SQLite with SQLAlchemy 2.0 + Alembic          |
| Windows OS Automation              | pywinauto + pywin32 + Windows UI Automation   |
| Browser Engine                     | Playwright Async + Chrome MV3 Extension       |
| External Tool Standard             | Model Context Protocol (MCP) Official SDK     |
| Packaging & Distribution           | PyInstaller + Inno Setup (Signed Installer)   |
+------------------------------------+-----------------------------------------------+
```

### Technology Evaluation & Trade-Off Matrix

#### 1. Desktop GUI Framework: PySide6 vs. Tauri vs. Electron
- **PySide6 (Selected):** Direct, native Python thread integration without cross-language serialization bottlenecks; zero Chromium memory overhead; hardware-accelerated Qt Quick / QML rendering; native system tray, global hotkeys, and Windows notification center APIs.
- *Electron (Rejected):* Bloated runtime (>150MB baseline RAM), requires complex Node-to-Python IPC, high battery drain.
- *Tauri (Rejected):* Requires Rust backend alongside Python automation core; unnecessary multi-language maintenance overhead.

#### 2. Speech-to-Text: faster-whisper vs. Whisper vs. Vosk
- **faster-whisper (Selected):** CTranslate2 implementation delivers up to 4x speedup over OpenAI's PyTorch implementation with 50% less RAM using `int8` quantization. Real-time factor (RTF) of ~0.15 on a modern CPU.
- *Vosk (Rejected):* Lower word accuracy on technical/programming vocabulary and Indian English accents.

#### 3. Speaker Biometrics: SpeechBrain ECAPA-TDNN vs. ResNet34 vs. Picovoice Eagle
- **SpeechBrain ECAPA-TDNN (Selected):** SOTA speaker verification architecture; generates highly discriminative 192-dimensional embeddings robust to channel noise; open-source (Apache 2.0); runs efficiently on ONNX/Torch CPU.
- *Picovoice Eagle (Rejected):* Proprietary closed-source licensing; commercial paywalls and device enrollment limits.

#### 4. Local LLM Runtime: Ollama vs. vLLM vs. llama.cpp
- **Ollama (Selected):** Clean REST API, robust model library management, background daemon lifecycle, dynamic model offloading, and structured JSON tool-calling capabilities.

---

## 6. System Architecture Diagrams

### 6.1 Top-Level Context Diagram

```mermaid
graph TD
    User["Authorized User (Aniket)"]
    Mic["Microphone"]
    Speaker["Audio Output"]
    Desktop["Windows 10/11 OS"]
    Browser["Web Browsers (Playwright/Chrome)"]
    ExtServices["External Services (Gmail, GitHub, Job Portals)"]

    subgraph VYRONIX ["VYRONIX Desktop Platform"]
        AudioPipeline["Audio & Biometrics Pipeline"]
        CoreBackend["FastAPI Core & Orchestrator"]
        AuthEngine["Central Authorization Manager"]
        ToolRegistry["Deterministic Tool Registry"]
        DesktopUI["PySide6 Desktop Application"]
        LocalDB[(SQLAlchemy & ChromaDB)]
        MCPClient["MCP Client Subsystem"]
    end

    User -->|Voice Commands| Mic
    Mic --> AudioPipeline
    AudioPipeline -->|Authenticated Intent| CoreBackend
    CoreBackend <--> DesktopUI
    CoreBackend -->|Action Request| AuthEngine
    AuthEngine -->|Approved Execution| ToolRegistry
    ToolRegistry -->|Win32/UI Automation| Desktop
    ToolRegistry -->|Browser Actions| Browser
    ToolRegistry -->|RAG Query/Store| LocalDB
    MCPClient <-->|Standardized Tools| ExtServices
    ToolRegistry <--> MCPClient
    CoreBackend -->|Voice Feedback| Speaker
    Speaker -->|Audio Responses| User
```

### 6.2 Layered System Architecture

```mermaid
graph TD
    subgraph UI_Layer ["Presentation Layer (PySide6 / QML)"]
        Dashboard["Main Dashboard"]
        VoiceOrb["Voice Visualizer"]
        ApprovalModal["Approval Gate Modal"]
        JobHub["Job & Application Hub"]
        SettingsView["Security & Config"]
    end

    subgraph Audio_Layer ["Voice & Biometrics Layer"]
        VAD["Voice Activity Detector (WebRTC VAD)"]
        WakeWord["openWakeWord Engine"]
        STT["faster-whisper Engine"]
        BiometricAuth["ECAPA-TDNN Speaker Verifier"]
        TTS["Kokoro-82M / Piper TTS"]
    end

    subgraph Core_Layer ["Orchestration & Intelligence Layer"]
        ConversationMgr["Conversation State Manager"]
        IntentParser["NLU & Intent Router"]
        WorkflowPlanner["Multi-Step DAG Planner"]
        RAGEngine["Hybrid Dense/Sparse RAG Engine"]
    end

    subgraph Security_Layer ["Security & Authorization Layer"]
        PermissionMgr["Central Permission Manager (Levels 0-4)"]
        ApprovalMgr["Human-in-the-Loop Approval Manager"]
        AuditLogger["Tamper-Evident Audit Logger"]
        SecretVault["Windows Credential Locker Bridge"]
    end

    subgraph Execution_Layer ["Execution & Integration Layer"]
        ToolReg["Deterministic Tool Registry"]
        WinAuto["Windows Automation Engine (pywinauto/win32)"]
        BrowserAuto["Playwright Browser Controller"]
        JobAgent["Job Discovery & Autofill Agent"]
        MCPHub["Model Context Protocol (MCP) Client"]
    end

    subgraph Storage_Layer ["Persistence Layer"]
        SQLiteDB[(Relational DB: SQLite / SQLAlchemy)]
        VectorDB[(Vector Store: ChromaDB / sqlite-vec)]
        FileStore[(Local Document & Template Store)]
    end

    UI_Layer <--> Core_Layer
    Audio_Layer --> Core_Layer
    Core_Layer --> Security_Layer
    Security_Layer --> Execution_Layer
    Execution_Layer --> Storage_Layer
```

---

## 7. Component Architecture

VYRONIX is structured into **21 decoupled subsystems**:

1. **Audio Capture Engine:** Manages audio input ring buffers, 16kHz mono resampling, and background noise estimation.
2. **Wake Word Engine:** Efficient, continuous scanning for `"Hey Vyronix"` via `openWakeWord`.
3. **Voice Activity Detector (VAD):** Segments continuous audio streams into discrete speech utterances.
4. **Speech-to-Text Engine:** Transcribes utterances into text using quantized `faster-whisper`.
5. **Speaker Verification Engine:** Extracts 192-dim acoustic vectors and computes cosine similarity against enrolled owner embeddings.
6. **Text-to-Speech Engine:** Generates natural voice responses with sub-250ms synthesis latency via `Kokoro-82M`.
7. **Conversation Manager:** Tracks multi-turn conversational context, slot filling, and session timeout state.
8. **AI Orchestrator & Planner:** Generates structured execution Directed Acyclic Graphs (DAGs) using Pydantic schemas.
9. **Central Permission Manager:** Validates requested operations against static and runtime risk matrices (Levels 0–4).
10. **Approval Manager:** Intercepts Level 3 & 4 actions to render blocking desktop approval modals before dispatching.
11. **Deterministic Tool Registry:** Enforces type-checked schema execution; prevents hallucinated or unsanitized function calls.
12. **Windows Automation Engine:** Controls desktop applications, window states, accessibility trees, and hardware settings.
13. **File Management Engine:** Secure directory traversal, content indexing, deduplication, and safe Recycle Bin staging.
14. **System Monitor Engine:** Monitors CPU, RAM, GPU, thermals, running processes, and network throughput via `psutil` and WMI.
15. **Browser Automation Engine:** Async Playwright wrapper for page interaction, form filling, and DOM layout parsing.
16. **Job Discovery Agent:** Multi-source scraping pipeline (JobSpy, career portals, Greenhouse, Lever, Workday).
17. **Job Application Agent:** Coordinates DOM layout parsing, RAG answer generation, resume tailoring, and approval staging.
18. **RAG Knowledge Engine:** Document parsing, semantic chunking, embedding generation, and vector retrieval.
19. **MCP Client Manager:** Discovers, validates, and manages external MCP servers (Gmail, GitHub, Calendar).
20. **Audit & Telemetry Logger:** Records cryptographically hashed operational logs for forensic auditing.
21. **Database Layer:** SQLAlchemy 2.0 ORM managing SQLite relational entities and vector search embeddings.

---

## 8. Data Flow Diagrams

### End-to-End Voice Command Processing

```mermaid
flowchart TD
    A["Microphone Input (16kHz Stream)"] --> B{"VAD: Speech Detected?"}
    B -- No --> A
    B -- Yes --> C{"Wake Word Matched?"}
    C -- No --> B
    C -- Yes --> D["Audio Buffer Split"]
    
    D --> E["ECAPA-TDNN Speaker Verification"]
    D --> F["faster-whisper Speech Recognition"]
    
    E --> G{"Owner Verified? (Cosine Sim >= 0.78)"}
    G -- "No (Reject)" --> H["TTS: 'Unauthorized speaker detected.'"]
    G -- "Yes (Pass)" --> I["NLU Intent Extraction & Parameter Parsing"]
    F --> I
    
    I --> J["Workflow Planner: Construct Execution Plan"]
    J --> K{"Evaluate Risk Level"}
    
    K -- "Level 0/1/2 (Low Risk)" --> L["Execute via Deterministic Tool Registry"]
    K -- "Level 3/4 (High Risk)" --> M["Trigger Desktop Approval Modal"]
    
    M --> N{"User Decision?"}
    N -- Rejected --> O["Log Cancellation & Alert User"]
    N -- Approved --> L
    
    L --> P["Format Output & Update Audit Log"]
    P --> Q["TTS Vocal Confirmation & UI Refresh"]
```

---

## 9. Sequence Diagrams

### 9.1 Voice Command Authentication & Execution Sequence

```mermaid
sequenceDiagram
    autonumber
    actor Owner as Authorized Owner
    participant Mic as Audio Capture Engine
    participant Auth as Speaker Verifier (ECAPA-TDNN)
    participant STT as faster-whisper STT
    participant Orch as AI Orchestrator
    participant Perm as Permission Engine
    participant Tool as Tool Registry
    participant OS as Windows OS

    Owner->>Mic: "VYRONIX, organize my Downloads folder."
    Mic->>Auth: Audio chunk (Enrollment verification)
    Mic->>STT: Audio chunk (Transcription)
    par Verification & Transcription
        Auth->>Auth: Compute 192-dim embedding & Cosine Sim
        STT->>STT: Transcribe to text
    end
    Auth-->>Orch: Identity: VERIFIED (Confidence: 0.92)
    STT-->>Orch: Text: "organize my Downloads folder"
    Orch->>Perm: Check Tool Permission: file_organize(path='Downloads')
    Perm-->>Orch: Risk Tier: LEVEL 2 (Reversible - Auto-Approved)
    Orch->>Tool: Dispatch file_organize(target='Downloads')
    Tool->>OS: Scan, categorize, move files
    OS-->>Tool: 18 files moved to subfolders
    Tool-->>Orch: Execution Success Report
    Orch-->>Owner: Vocal & UI Notification: "Organized 18 files in Downloads."
```

### 9.2 Approval-Based Job Application Submission Sequence (Option B)

```mermaid
sequenceDiagram
    autonumber
    actor Owner as Candidate
    participant UI as Desktop Dashboard
    participant JobAgent as Job Application Agent
    participant RAG as Personal RAG Engine
    participant Browser as Playwright Browser Engine
    participant Portal as Job Board / ATS

    Owner->>UI: Select Job & Click "Prepare Application"
    UI->>JobAgent: PrepareApplication(job_id=402)
    JobAgent->>Browser: Navigate to Application URL
    Browser->>Portal: Fetch Application Page
    Browser->>JobAgent: Return Raw Form DOM
    JobAgent->>JobAgent: Extract Form Elements (via playwright_extractor)
    
    loop Resolve Form Fields
        JobAgent->>RAG: QueryCandidateData(field_name, field_type)
        RAG-->>JobAgent: Verified Fact (or 'UNKNOWN')
    end
    
    JobAgent->>Browser: Autofill Input Fields & Upload Tailored PDF
    Browser-->>JobAgent: Completed Form Layout Snapshot
    
    JobAgent->>UI: RENDER APPROVAL MODAL (Option B Gate)
    Note over UI,Owner: Display: Company, Role, All Answers, Uploaded Resume
    
    alt User Rejects or Edits
        Owner->>UI: Click "EDIT" or "CANCEL"
        UI->>JobAgent: Abort or Re-fill Modified Fields
    else User Explicitly Approves
        Owner->>UI: Click "APPROVE AND SUBMIT"
        UI->>JobAgent: ConfirmedAuthorization(timestamp, signature)
        JobAgent->>Browser: Trigger Final Submit Button
        Browser->>Portal: Transmit Application
        Portal-->>Browser: Application Confirmation Receipt
        JobAgent->>UI: Update Application Status to 'SUBMITTED'
    end
```

---

## 10. Security Threat Model (STRIDE Analysis)

| Threat Class (STRIDE) | Specific Attack Vector | Target Subsystem | Severity | Mitigation & Defense Architecture |
| :--- | :--- | :--- | :---: | :--- |
| **Spoofing** | Voice Replay Attack (Pre-recorded voice sample played via speaker). | Speaker Verification Engine | **HIGH** | Random challenge-response phrase during high-risk commands; high-frequency audio spectral rolloff analysis; secondary PIN confirmation for Level 3/4. |
| **Tampering** | Prompt Injection via scraped web page / untrusted job description. | Orchestrator & Planner | **CRITICAL** | Strict demarcation between system instructions and external data; external text treated as passive data; deterministic tool parameter validation. |
| **Repudiation** | User denies issuing a destructive command (e.g., file deletion). | Audit Logging | **MEDIUM** | Append-only cryptographically chained audit log (`audit.log`) recording timestamp, voice confidence score, command hash, and parameters. |
| **Information Disclosure** | Leakage of candidate credentials or personal resume data via external API. | RAG Knowledge Base / Cloud LLM | **CRITICAL** | Zero cloud transmission of base credentials; local embeddings via SentenceTransformers; all sensitive tokens stored in Windows Credential Locker. |
| **Denial of Service** | Audio buffer flooding or high-concurrency tool execution loop. | Audio Pipeline / Tool Registry | **MEDIUM** | Ring buffer capacity clamps; per-tool concurrency locks; execution timeout hard-limits (max 60 seconds per tool execution). |
| **Elevation of Privilege** | LLM attempts arbitrary PowerShell or shell script execution. | Windows Automation Engine | **CRITICAL** | Zero arbitrary shell execution; only pre-compiled, parameter-validated deterministic tools in registry; runs strictly with un-elevated user token. |

---

## 11. Voice Intelligence & Authentication Design

### 11.1 Distinct Separation of Capabilities
- **Speech Recognition (STT):** Identifies *WHAT* was spoken (`faster-whisper`, base.en / small.en int8 models).
- **Speaker Verification (Biometrics):** Identifies *WHO* spoke (`SpeechBrain ECAPA-TDNN`).

### 11.2 Biometric Enrollment & Verification Pipeline
1. **Enrollment Phase:**
   - User speaks 5 distinct calibration phrases in quiet and ambient conditions.
   - 16kHz audio passes through a bandpass filter (80Hz–7500Hz).
   - Audio is fed to `ECAPA-TDNN` to extract five 192-dimensional embeddings.
   - Vectors are normalized and averaged into an enrolled reference centroid:
     $$\mathbf{e}_{\text{ref}} = \frac{1}{N} \sum_{i=1}^N \frac{\mathbf{v}_i}{\|\mathbf{v}_i\|}$$
   - Centroid is encrypted and stored locally in `voice_profile.bin`.

2. **Verification Phase:**
   - Every detected command extracts a sample embedding $\mathbf{e}_{\text{test}}$.
   - Cosine similarity is computed against $\mathbf{e}_{\text{ref}}$:
     $$\text{Score} = \frac{\mathbf{e}_{\text{test}} \cdot \mathbf{e}_{\text{ref}}}{\|\mathbf{e}_{\text{test}}\| \|\mathbf{e}_{\text{ref}}\|}$$
   - **Decision Thresholds:**
     - $\text{Score} \ge 0.78$: **Authenticated (Owner).**
     - $0.65 \le \text{Score} < 0.78$: **Uncertain (Require fallback PIN).**
     - $\text{Score} < 0.65$: **Unauthorized (Reject & Log).**
   - **Target Metrics:** False Acceptance Rate ($\text{FAR}$) $< 1\%$, False Rejection Rate ($\text{FRR}$) $< 5\%$.

---

## 12. Personal Knowledge Base & RAG Architecture

```mermaid
graph LR
    subgraph Ingestion ["Ingestion Pipeline"]
        RawDocs["User Resumes, Transcripts, Projects (PDF/DOCX)"] --> Parser["Document Parser (pypdf / python-docx)"]
        Parser --> Chunking["Semantic Recursive Chunking (350 tokens, 50 overlap)"]
        Chunking --> Embedder["SentenceTransformers (bge-small-en-v1.5)"]
        Embedder --> VectorDB[("ChromaDB Vector Store")]
    end

    subgraph Retrieval ["Hybrid Retrieval Pipeline"]
        Query["Form Field / User Question"] --> Dense["Dense Vector Search (Cosine)"]
        Query --> Sparse["Sparse Keyword Match (BM25)"]
        Dense & Sparse --> Fusion["Reciprocal Rank Fusion (RRF)"]
        Fusion --> ReRank["Cross-Encoder Reranker"]
        ReRank --> Guardrail{"Confidence >= 0.70?"}
        Guardrail -- Yes --> Answer["Structured Answer Extraction with Citation"]
        Guardrail -- No --> Unknown["Mark UNKNOWN & Prompt Candidate"]
    end
```

### Strict Truthfulness Guarantees
- The RAG system operates under an absolute **Anti-Hallucination Policy**:
  - `CGPA`, `Employment Dates`, `Graduation Year`, `Contact Info`, and `Degree` are classified as **Immutable Hard Facts**.
  - If a job application field asks a question not explicitly documented in the knowledge base, the system returns `UNKNOWN`.
  - It is technically prohibited for the system to fabricate answers to legal declarations, visa statuses, or academic qualifications.

---

## 13. AI Job Search & Application Architecture

### 13.1 Discovery & Deduplication
- Integrates `JobSpy` to query multiple career portals concurrently.
- Normalizes job listings into a canonical format:
  $$\text{Deduplication Hash} = \text{SHA256}(\text{normalize}(\text{company}) + \text{normalize}(\text{title}) + \text{normalize}(\text{location}))$$
- Prunes expired listings by issuing lightweight HEAD requests prior to displaying them to the candidate.

### 13.2 Option B: Mandatory Approval Gate
Every application workflow halts at a blocking review state:

```
+-------------------------------------------------------------------------------+
|                       APPLICATION APPROVAL REVIEW GATE                        |
+-------------------------------------------------------------------------------+
| Company: TechCorp Inc.                 Job Title: Backend Software Engineer   |
| Portal URL: https://boards.greenhouse.io/techcorp/jobs/50291                  |
| Match Score: 88% (Missing: Kubernetes | Matched: Python, FastAPI, MongoDB)    |
+-------------------------------------------------------------------------------+
| Populated Application Fields (Review Carefully):                              |
|   [x] Full Name: Aniket Kumar                                                 |
|   [x] Email: applicant@example.invalid                                        |
|   [x] Phone: +91-XXXXXXXXXX                                                   |
|   [!] Sponsorship Required: UNKNOWN (MANUAL CONFIRMATION REQUIRED)            |
|                                                                               |
| Attached Documents:                                                           |
|   - Resume: [Tailored_Aniket_Kumar_Backend_TechCorp.pdf] (Click to Preview)   |
|   - Cover Letter: [Cover_Letter_TechCorp.pdf] (Click to Preview)              |
+-------------------------------------------------------------------------------+
|      [ CANCEL ]              [ EDIT ANSWERS ]          [ APPROVE & SUBMIT ]   |
+-------------------------------------------------------------------------------+
```

---

## 14. Model Context Protocol (MCP) Architecture

VYRONIX implements the official **Model Context Protocol (MCP)** specification, acting as an enterprise MCP Client:

```mermaid
graph TD
    subgraph VYRONIX_Core ["VYRONIX Core Engine"]
        Orchestrator["AI Orchestrator"]
        SecurityValidator["MCP Security & Schema Validator"]
        PermissionGate["Central Permission Gate"]
    end

    subgraph MCP_Client_Hub ["Unified MCP Client"]
        ClientCore["MCP Stdio/SSE Client Hub"]
    end

    subgraph Sandboxed_Servers ["Approved MCP Servers"]
        GmailServer["MCP Gmail Server (OAuth2)"]
        GitHubServer["MCP GitHub Server (PAT)"]
        CalendarServer["MCP Google Calendar Server"]
        FilesystemServer["MCP Scoped Filesystem Server"]
    end

    Orchestrator --> SecurityValidator
    SecurityValidator --> PermissionGate
    PermissionGate --> ClientCore
    ClientCore <-->|JSON-RPC 2.0| GmailServer
    ClientCore <-->|JSON-RPC 2.0| GitHubServer
    ClientCore <-->|JSON-RPC 2.0| CalendarServer
    ClientCore <-->|JSON-RPC 2.0| FilesystemServer
```

### MCP Security Safeguards:
1. **Tool Schema Validation:** Inbound tool definitions from MCP servers are validated against strict JSON schemas before being registered.
2. **Untrusted Input Treatment:** All data returned by MCP servers is treated as untrusted user input, isolated from system prompt instructions to mitigate indirect prompt injection.
3. **Explicit Server Allowlisting:** Only administrators can approve new MCP server connections via the Settings dashboard.

---

## 15. Desktop Automation Architecture (15 Core Modules)

```mermaid
graph TD
    subgraph Automation_Engine ["Deterministic Desktop Automation Engine"]
        M1["M1: File & Directory Management"]
        M2["M2: Application Lifecycle Manager"]
        M3["M3: System & Hardware Telemetry"]
        M4["M4: Power & Audio Control"]
        M5["M5: Browser Automation (Playwright)"]
        M6["M6: UI Automation (pywinauto)"]
        M7["M7: Voice Coding Assistant"]
        M8["M8: Email & Communication"]
        M9["M9: PDF & Document Processing"]
        M10["M10: Security & Privacy Monitor"]
        M11["M11: Media & Audio Playback"]
        M12["M12: Personal Task & Calendar"]
        M13["M13: Network & Diagnostics"]
        M14["M14: Multi-Step DAG Workflow Engine"]
        M15["M15: Personal Knowledge Assistant"]
    end
```

Every module exposes atomic, parameterized tools adhering to the `@deterministic_tool` contract with explicit risk levels.

---

## 16. Database Architecture & Relational Schema

```mermaid
erDiagram
    USER_PROFILE ||--o{ VOICE_PROFILE : owns
    USER_PROFILE ||--o{ PERSONAL_DOCUMENT : uploads
    PERSONAL_DOCUMENT ||--o{ KNOWLEDGE_CHUNK : contains
    USER_PROFILE ||--o{ JOB_APPLICATION : submits
    JOB_LISTING ||--o{ JOB_APPLICATION : receives
    JOB_APPLICATION ||--o{ APPLICATION_ANSWER : contains
    USER_PROFILE ||--o{ AUDIT_LOG : generates

    USER_PROFILE {
        int id PK
        string full_name
        string email
        string phone
        string github_url
        string linkedin_url
        string primary_education
        datetime created_at
    }

    VOICE_PROFILE {
        int id PK
        int user_id FK
        blob embedding_centroid
        float confidence_threshold
        datetime enrolled_at
    }

    PERSONAL_DOCUMENT {
        int id PK
        int user_id FK
        string filename
        string file_type
        string storage_path
        datetime uploaded_at
    }

    KNOWLEDGE_CHUNK {
        int id PK
        int document_id FK
        text content
        string chunk_category
        string vector_id
    }

    JOB_LISTING {
        int id PK
        string title
        string company
        string location
        string portal_name
        string source_url
        text description
        string deduplication_hash UK
        datetime discovered_at
    }

    JOB_APPLICATION {
        int id PK
        int user_id FK
        int job_id FK
        string status
        string resume_version_used
        text cover_letter_used
        datetime applied_at
        datetime interview_date
    }

    APPLICATION_ANSWER {
        int id PK
        int application_id FK
        string field_label
        text answer_value
        string source_attribution
        boolean user_verified
    }

    AUDIT_LOG {
        int id PK
        int user_id FK
        string action_name
        string risk_level
        text parameters_hash
        string execution_status
        datetime executed_at
    }
```

---

## 17. API Contracts & Communication Protocols

VYRONIX runs a local, secured FastAPI service communicating over HTTP and WebSockets (`127.0.0.1:28491`):

### Core API Endpoints

```
POST   /api/v1/voice/enroll         -> Initialize voice enrollment session
POST   /api/v1/voice/verify         -> Verify incoming audio chunk
GET    /api/v1/system/telemetry     -> Return CPU, RAM, GPU, Battery metrics
POST   /api/v1/action/execute       -> Dispatch authorized tool execution
GET    /api/v1/approvals/pending    -> Fetch list of actions awaiting approval
POST   /api/v1/approvals/resolve    -> Submit user decision (APPROVE / REJECT)
GET    /api/v1/jobs/search          -> Search and filter discovered jobs
POST   /api/v1/jobs/apply/stage     -> Initiate autofill and stage approval modal
WS     /ws/v1/audio/stream          -> Real-time voice stream & status telemetry
```

### Pydantic Action Request/Response Schemas

```python
class ActionExecutionRequest(BaseModel):
    tool_name: str = Field(..., description="Unique registered tool identifier")
    parameters: dict[str, Any] = Field(default_factory=dict)
    voice_auth_token: str = Field(..., description="Short-lived speaker auth token")
    client_nonce: str = Field(..., description="Replay protection nonce")

class ActionExecutionResponse(BaseModel):
    execution_id: str
    status: Literal["SUCCESS", "AWAITING_APPROVAL", "DENIED", "FAILED"]
    risk_level: int
    result_data: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    audit_hash: str
```

---

## 18. Tool Registry Design

```python
class RiskTier(IntEnum):
    LEVEL_0 = 0  # Informational / Public
    LEVEL_1 = 1  # Read-Only / Telemetry
    LEVEL_2 = 2  # Reversible Operations
    LEVEL_3 = 3  # Sensitive / Irreversible (Requires Explicit Approval)
    LEVEL_4 = 4  # Critical Security / Administrative

def deterministic_tool(
    name: str,
    description: str,
    risk_level: RiskTier,
    requires_voice_auth: bool = True
):
    def decorator(func: Callable):
        func.__tool_spec__ = {
            "name": name,
            "description": description,
            "risk_level": risk_level,
            "requires_voice_auth": requires_voice_auth,
            "parameters": pydantic.TypeAdapter(func).json_schema()
        }
        Registry.register(name, func)
        return func
    return decorator
```

---

## 19. Permission Matrix

| Risk Level | Category Description | Default Policy | Voice Auth Required | Native UI Approval Required | Examples |
| :---: | :--- | :---: | :---: | :---: | :--- |
| **0** | Public & Informational | Allow | No | No | Check current time, weather, documentation lookups. |
| **1** | Read-Only & Telemetry | Allow | Yes | No | List directory, check RAM/CPU usage, inspect Recycle Bin. |
| **2** | Reversible OS Actions | Allow | Yes | No | Launch application, minimize window, move/rename file. |
| **3** | Sensitive / Irreversible | **BLOCK Until Approved** | Yes | **YES (Mandatory)** | Permanent file deletion, send email, **submit job application**. |
| **4** | Security & Administrative | **BLOCK & Re-Authenticate** | Yes | **YES + Password/PIN** | Modify voice profile, wipe database, install system services. |

---

## 20. Project Directory Structure

```text
Voice-Verified-Intelligent-Operating-System-eXecutor/
├── pyproject.toml
├── README.md
├── .env.example
├── docs/
│   └── VYRONIX_TECHNICAL_BLUEPRINT.md
├── reference/
│   └── Main_JobCraft-main.zip (Untouched)
├── reference_cleaned/ (Audited reference)
├── quarantine/ (Isolated unsafe files)
└── src/
    └── vyronix/
        ├── __init__.py
        ├── main.py
        ├── config.py
        ├── core/
        │   ├── orchestrator.py
        │   ├── conversation.py
        │   ├── planner.py
        │   └── security.py
        ├── audio/
        │   ├── capture.py
        │   ├── vad.py
        │   ├── wake_word.py
        │   ├── stt.py
        │   ├── speaker_verifier.py
        │   └── tts.py
        ├── tools/
        │   ├── registry.py
        │   ├── permissions.py
        │   ├── file_management.py
        │   ├── app_control.py
        │   ├── system_monitor.py
        │   ├── hardware_control.py
        │   └── code_assistant.py
        ├── services/
        │   ├── browser/
        │   │   ├── playwright_mgr.py
        │   │   └── extension_bridge.py
        │   ├── job/
        │   │   ├── searcher.py
        │   │   ├── deduplicator.py
        │   │   ├── compatibility.py
        │   │   ├── tailor.py
        │   │   └── autofill/
        │   │       ├── extractor.py
        │   │       ├── mapper.py
        │   │       └── approval_gate.py
        │   ├── rag/
        │   │   ├── parser.py
        │   │   ├── chunker.py
        │   │   ├── embeddings.py
        │   │   └── retriever.py
        │   └── mcp/
        │       ├── client.py
        │       └── validator.py
        ├── db/
        │   ├── models.py
        │   ├── session.py
        │   └── migrations/
        └── ui/
            ├── app.py
            ├── components/
            │   ├── voice_visualizer.py
            │   ├── approval_modal.py
            │   ├── system_hud.py
            │   └── job_card.py
            └── styles/
                └── dark_theme.qss
```

---

## 21. Multi-Phase Development Roadmap

```mermaid
gantt
    title VYRONIX Implementation Roadmap
    dateFormat  YYYY-MM-DD
    section Phase 0 & 1
    Phase 0: Architecture & Tech Blueprint    :done, p0, 2026-11-19, 1d
    Phase 1: Core Foundation & Desktop UI     :active, p1, 2026-11-20, 7d
    section Phase 2 & 3
    Phase 2: Voice Biometrics & Audio Pipeline: p2, after p1, 10d
    Phase 3: Basic Desktop OS Automation      : p3, after p2, 8d
    section Phase 4 & 5
    Phase 4: AI Orchestration & Planning      : p4, after p3, 9d
    Phase 5: Browser & Companion Extension    : p5, after p4, 8d
    section Phase 6 & 7
    Phase 6: Job Discovery Engine (JobSpy)    : p6, after p5, 7d
    Phase 7: Personal RAG Knowledge Base      : p7, after p6, 8d
    section Phase 8 & 9
    Phase 8: Approval-Based Job Autofill      : p8, after p7, 10d
    Phase 9: Model Context Protocol (MCP)     : p9, after p8, 8d
    section Phase 10 & 11
    Phase 10: Advanced Workflow Automation    : p10, after p9, 9d
    Phase 11: Security Hardening & Packaging  : p11, after p10, 8d
```

### Phase Details

#### Phase 0: Repository Audit & Technical Planning (CURRENT)
- **Objectives:** Execute safe audit of reference repository, eliminate security risks, build technical blueprint.
- **Status:** **COMPLETE.**

#### Phase 1: Core Foundation & UI Base
- **Objectives:** Implement async FastAPI server, SQLite SQLAlchemy 2.0 schema, Tool Registry, and initial PySide6 dashboard.
- **Acceptance Criteria:** Desktop window boots, communicates via WebSocket with backend, and registers tool schemas cleanly.

#### Phase 2: Voice Intelligence & Speaker Verification
- **Objectives:** Integrate `openWakeWord`, `faster-whisper`, `SpeechBrain ECAPA-TDNN`, and `Kokoro TTS`.
- **Acceptance Criteria:** Wake word triggers listening state; speaker verification achieves $<1\%$ FAR; TTS provides vocal feedback.

#### Phase 3: Desktop Automation Core
- **Objectives:** Implement Modules 1–4 (File manager, app manager, system monitor, hardware control).
- **Acceptance Criteria:** "Organize Downloads" and "Check CPU" voice commands execute reliably.

#### Phase 4: AI Orchestration & Multi-Step Planning
- **Objectives:** Connect local LLM (Ollama) with deterministic tool planner and authorization pipeline.
- **Acceptance Criteria:** Multi-step requests parse into sequential execution DAGs with error recovery.

#### Phase 5: Browser Automation & Companion Extension
- **Objectives:** Async Playwright controller + Chrome Manifest v3 companion extension with token auth.
- **Acceptance Criteria:** Bi-directional communication between active Chrome tabs and VYRONIX core.

#### Phase 6: Job Discovery Engine
- **Objectives:** Reusable JobSpy integration, portal normalization, deduplication hashes.
- **Acceptance Criteria:** Successfully aggregates, deduplicates, and filters tech jobs from LinkedIn & Indeed.

#### Phase 7: Personal Knowledge Base (RAG)
- **Objectives:** Document ingestion, chunking, dense vector retrieval with strict truthfulness bounds.
- **Acceptance Criteria:** 100% accurate recall on candidate facts with zero hallucinated skills.

#### Phase 8: Approval-Based Job Application Automation
- **Objectives:** Form layout parsing, autofill, resume tailoring, and Option B Approval Gate modal.
- **Acceptance Criteria:** Application populates fully in browser, halts at final screen, and submits *only* upon explicit button click.

#### Phase 9: Model Context Protocol (MCP)
- **Objectives:** Integrate MCP Client SDK for Gmail, GitHub, and Calendar.
- **Acceptance Criteria:** User can query unread recruiter emails and calendar events via standard MCP tools.

#### Phase 10: Advanced Desktop Assistant & Multi-Step Workflows
- **Objectives:** Modules 7–15 (Coding assistant, PDF utilities, network diagnostics, full daily routine workflows).
- **Acceptance Criteria:** Complex command `"Prepare development environment"` successfully launches IDE, services, and browser.

#### Phase 11: Security Hardening, Verification & Packaging
- **Objectives:** STRIDE penetration tests, anti-replay testing, PyInstaller packaging with Inno Setup.
- **Acceptance Criteria:** Single self-contained Windows installer executing offline without administrative privilege escalations.

---

## 22. Testing Strategy & Quality Assurance

```
+-------------------------------------------------------------------------------+
|                             VYRONIX TEST HARNESS                              |
+---------------------+---------------------------------------------------------+
| Test Layer          | Scope & Verification Framework                          |
+---------------------+---------------------------------------------------------+
| Unit Tests          | Tool argument validation, parsing algorithms, schemas   |
| Biometric Audits    | FAR/FRR acoustic benchmarks across SNR conditions       |
| Security Tests      | Prompt injection attacks, directory traversal, replay   |
| RAG Grounding       | Hallucination stress tests (adversarial missing fields) |
| Automation E2E      | Playwright ATS mock server forms & OS UI automation     |
| Performance Bench   | Audio pipeline latency budgets & RAM limits             |
+---------------------+---------------------------------------------------------+
```

---

## 23. Hardware Requirements & Performance Budgets

| Component | Minimum Specification (CPU Only) | Recommended Specification (GPU Accelerated) |
| :--- | :--- | :--- |
| **Processor** | Intel Core i5 (8th Gen+) or AMD Ryzen 5 | Intel Core i7 / AMD Ryzen 7 (8+ Cores) |
| **RAM** | 16 GB DDR4 | 32 GB DDR4/DDR5 |
| **Storage** | 10 GB Free SSD Space | 25 GB NVMe SSD |
| **GPU** | Integrated Graphics (Intel UHD / Iris Xe) | NVIDIA RTX 3060+ (6GB+ VRAM, CUDA 12) |
| **Audio** | Standard USB / Built-in Microphone Array | Directional Noise-Canceling USB Microphone |

### Latency Budgets
- Wake Word Detection: **$< 100\text{ ms}$**
- Speaker Biometrics: **$< 150\text{ ms}$**
- Speech-to-Text: **$< 450\text{ ms}$**
- LLM Intent Formulation: **$< 800\text{ ms}$**
- Tool Dispatch: **$< 50\text{ ms}$**
- **Total Voice-to-Action Feedback Target:** **$< 1.55\text{ seconds}$**

---

## 24. Estimated Architectural Complexity

- **Core Engine & Security:** Medium-High (350 hours)
- **Audio & Speaker Biometrics:** High (300 hours)
- **Desktop & UI Automation:** Medium-High (280 hours)
- **Job Discovery & Application Automation:** High (320 hours)
- **RAG Knowledge Base:** Medium (200 hours)
- **MCP & Desktop UI:** Medium (220 hours)
- **Total Architectural Effort:** **~1,670 Engineering Hours**

---

## 25. Major Technical Risks & Mitigation Strategies

1. **Voice Impersonation / Anti-Spoofing:**
   - *Risk:* Synthetic audio or physical recordings bypass verification.
   - *Mitigation:* Spectral phase consistency analysis + mandatory PIN challenge for Level 3/4 tasks.
2. **Third-Party Job Portal DOM Volatility:**
   - *Risk:* Job boards alter class names, breaking autofill selectors.
   - *Mitigation:* Semantic attribute matching (ARIA, placeholder, name, type) over fragile CSS selectors.
3. **Local LLM Performance Bottlenecks:**
   - *Risk:* High latency on CPU-only machines.
   - *Mitigation:* 4-bit / int8 quantization, prompt token compression, and rule-based fast-path intent matching.
4. **Unintended OS Damage:**
   - *Risk:* AI mistranslates command and deletes unintended files.
   - *Mitigation:* Soft delete to Recycle Bin by default; mandatory user approval modal for bulk modifications.

---

## 26. Development Milestones & Phase 1 Sign-Off Gates

To guarantee system stability, implementation proceeds through strict sign-off gates:
- **Gate 0 (Current):** Technical Architecture Blueprint approved by Project Lead.
- **Gate 1:** Core Foundation, Database, and UI Base operational and verified.
- **Gate 2:** Biometric voice authentication verified with $<1\%$ FAR before OS automation hooks are attached.
- **Gate 3:** Desktop and Job Application engines tested against sandboxed environments with mandatory Approval Gate validation.

---

*End of Architecture Specification. Awaiting User Approval to Proceed to Phase 1.*
