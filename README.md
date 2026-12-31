# Jobify — AI-Powered Job Portal (Django + Arbeitnow API + Local SLM RAG Chatbot)

Jobify is a Django job notification and application portal enhanced with:
1. **Arbeitnow Public Job Board API integration** for browsing, filtering, importing, and syncing external job listings.
2. **Jobify AI Assistant**, a **100% local Small Language Model (SLM) chatbot** powered by **Retrieval-Augmented Generation (RAG)** with **role-based access control (Admin vs Job Seeker)**.

No paid OpenAI/cloud API keys are required.

---

## Core Concepts Explained

### What is an SLM (Small Language Model)?
A **Small Language Model (SLM)** is a compact language model (typically 1B–7B parameters, such as `llama3.2:3b`) designed to run efficiently on a standard laptop CPU or consumer GPU. Unlike massive cloud LLMs, an SLM keeps data completely private on your own machine, has zero API cost, and responds quickly for focused domain assistants like Jobify.

### What is RAG (Retrieval-Augmented Generation)?
**Retrieval-Augmented Generation (RAG)** prevents the AI from guessing or hallucinating. Instead of asking the model to memorize your database:
1. Relevant records are **retrieved** from your actual Jobify database (via ChromaDB vector search + Django ORM verification).
2. Those records are injected into the prompt as authoritative context.
3. The SLM **generates** a clear, grounded answer based on that retrieved context.
4. If the requested Jobify information is missing, the assistant responds:  
   `"I couldn't find this information in the available Jobify records."`

### Why Ollama?
**Ollama** makes downloading, running, and serving local SLMs straightforward via a local HTTP API (`http://127.0.0.1:11434`). Jobify talks to Ollama's `/api/chat` and `/api/tags` endpoints directly using Python's built-in `urllib.request`.

### Why Sentence Transformers?
**Sentence Transformers** (`sentence-transformers/all-MiniLM-L6-v2`) converts job descriptions and user questions into compact 384-dimensional numerical vectors (**embeddings**) that capture semantic meaning. Searching by vector similarity finds relevant jobs even when exact keywords differ (e.g., *"backend python role"* matching *"Django developer"*).

### Why ChromaDB?
**ChromaDB** is a lightweight, persistent, embedded vector database that runs locally inside your project folder (`jobify/chroma_db/`)—no separate server required. It stores text chunks, embeddings, and job metadata (`job_id`, `job_title`, `company_name`, `job_location`, `job_status`, `source_type`) with cosine similarity search.

*(LangChain is intentionally omitted because our modular Python RAG pipeline is simpler, lighter, faster to debug, and easier to test directly with Django.)*

---

## RAG Architecture & Data Flow

```text
JobNotification (SQLite via Django ORM)
        │
        ▼  (post_save / post_delete signals OR `manage.py sync_vector_db`)
[1. documents.py]  Extract actual model fields into structured text + metadata
        │
        ▼
[2. chunking.py]   Split long job descriptions into overlapping chunks
        │
        ▼
[3. embeddings.py] Sentence Transformers (`all-MiniLM-L6-v2`) → vectors
        │
        ▼
[4. vector_store.py] Persist chunks + vectors + metadata in ChromaDB (`chroma_db/`)

───────────────────────────────────────────────────────────────────────────────

User Question (Floating Widget → POST /api/chatbot/message/ with CSRF token)
        │
        ▼
[access_control.py] Verify server-side session (`jobify_customer_id`), derive role
                    ('admin' or 'jobseeker'), block sensitive / unauthorized queries
        │
        ▼
[5. retriever.py]   Search ChromaDB → hydrate live rows from Django ORM → attach
                    ONLY allowed role/user context (personal OR admin analytics)
        │
        ▼
[prompts.py]        Build strict read-only system prompt + context + chat history
        │
        ▼
[6. ollama_client.py] Local Ollama SLM (`llama3.2:3b`) → grounded answer
```

### How Jobify Identifies Admin vs Job Seeker Roles
- During `POST /signin`, Jobify validates credentials against `delivery.models.Customer` and saves `jobify_customer_id`, `jobify_username`, and `jobify_role` in Django's server-side session (`request.session`).
- During `GET /signout`, `request.session.flush()` clears the session.
- **Every chatbot endpoint ignores any `role` or `username` sent from the browser.** It reads the authenticated user strictly from the server-side session (plus Django superuser/staff sessions for `/admin/`), verifies `Customer` exists in the DB, and derives role (`'admin'` when `username.lower() == 'admin'`, otherwise `'jobseeker'`).
- **Application records note:** In the existing Jobify views, `apply_job()` and `application_history()` currently record applications in `SavedJob`, while `AppliedJob` also exists as a model. `access_control.py` reads both models safely (strictly filtered to the authenticated customer for job seekers, and deduplicated aggregates for admins).
- Passwords, secret keys, API keys, and other users' personal data are **never** sent to the LLM.

---

## Project Modules Added for the AI Chatbot

| File | Responsibility |
| --- | --- |
| `delivery/ai/config.py` | Centralized AI, Ollama, embedding, chunking, and ChromaDB settings |
| `delivery/ai/documents.py` | Phase 1: Converts `JobNotification` fields into structured text and metadata |
| `delivery/ai/chunking.py` | Phase 2: Splits long descriptions into overlapping chunks while preserving `job_id` metadata |
| `delivery/ai/embeddings.py` | Phase 3: Lazy-loads Sentence Transformers and encodes text/queries |
| `delivery/ai/vector_store.py` | Phase 4: Persistent ChromaDB client, upsert, delete, full sync, similarity search, health stats |
| `delivery/ai/access_control.py` | Server-side session RBAC, sensitive/admin-intent guards, scoped Django ORM retrieval |
| `delivery/ai/retriever.py` | Phase 5: Combines ChromaDB search + live Django ORM hydration + fallback keyword search |
| `delivery/ai/prompts.py` | Strict read-only, grounded system instructions and message assembly |
| `delivery/ai/ollama_client.py` | Phase 6: Local Ollama REST client (`/api/tags`, `/api/chat`) with typed error handling |
| `delivery/ai/service.py` | High-level chatbot orchestrator, input validation, error mapping, suggestions |
| `delivery/signals.py` | Auto-syncs ChromaDB on `JobNotification` `post_save` and `post_delete` |
| `delivery/management/commands/sync_vector_db.py` | CLI command to initialize, rebuild, or inspect ChromaDB |
| `delivery/templates/delivery/includes/chatbot_widget.html` | Reusable floating chatbot widget partial |
| `delivery/static/chatbot.css` | Responsive widget styles matching Jobify's green/cream theme |
| `delivery/static/chatbot.js` | Vanilla JS chat client with CSRF, session history, suggestions, and error handling |
| `delivery/test_chatbot.py` | Automated tests for RAG pipeline, RBAC, CSRF, error handling, and ChromaDB sync |

---

## Setup & Run Instructions (Windows PowerShell)

### 1. Activate Virtual Environment & Install Dependencies
```powershell
cd C:\Users\pc\Desktop\JNT\jobify
.\myenv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Install and Start Ollama
Download and install Ollama for Windows from https://ollama.com/download (or via winget):
```powershell
winget install Ollama.Ollama
```
Start the Ollama local server (if not already running in the system tray):
```powershell
ollama serve
```

### 3. Download the Lightweight Small Language Model
In a new PowerShell window:
```powershell
ollama pull llama3.2:3b
```
*(Optional smaller alternative for low-RAM systems: `ollama pull llama3.2:1b`, then set `$env:OLLAMA_MODEL="llama3.2:1b"`.)*

Verify it is installed:
```powershell
ollama list
```

### 4. Apply Migrations & Synchronize the Vector Database
```powershell
cd C:\Users\pc\Desktop\JNT\jobify
.\myenv\Scripts\python.exe manage.py migrate
.\myenv\Scripts\python.exe manage.py sync_vector_db --clear
```
Check indexed chunks anytime:
```powershell
.\myenv\Scripts\python.exe manage.py sync_vector_db --stats
```
*(The first run downloads `sentence-transformers/all-MiniLM-L6-v2` (~90 MB) once and caches it locally.)*

### 5. Start the Django Development Server
```powershell
.\myenv\Scripts\python.exe manage.py runserver
```
Open `http://127.0.0.1:8000/`, sign in as a **job seeker** or **admin**, and click the green floating **Jobify AI Assistant** icon in the bottom-right corner.

### 6. Run Automated Tests
```powershell
.\myenv\Scripts\python.exe manage.py test delivery -v 2
```

---

## Optional Environment Variables
| Variable | Default | Description |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `OLLAMA_MODEL` | `llama3.2:3b` | Ollama model tag |
| `OLLAMA_TIMEOUT` | `60` | Request timeout in seconds |
| `EMBEDDING_MODEL_NAME` | `sentence-transformers/all-MiniLM-L6-v2` | Sentence Transformers model |
| `CHROMA_COLLECTION_NAME` | `jobify_jobs` | ChromaDB collection name |
| `CHROMA_AUTO_SYNC` | `true` | Auto-update ChromaDB via Django signals |

---

## API Endpoints
- `GET /api/chatbot/status/` — Returns authenticated user role, welcome message, role-based suggested questions, Ollama health, and ChromaDB chunk count. (`401` if unauthenticated)
- `POST /api/chatbot/message/` — CSRF-protected chat endpoint accepting `{"message": "...", "history": [...]}`. Returns `answer`, `role`, `sources`, `used_vector_db`, and optional `warning`.
- `GET /api/arbeitnow/jobs/` — Proxies filtered live job postings from the Arbeitnow public API.
