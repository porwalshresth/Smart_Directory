# AI Smart Directory

A local-first, non-destructive multimodal file indexer and semantic search engine built to run smoothly on **8 GB RAM** machines without Docker or external cloud APIs.

Instead of moving or renaming files on disk, it layers AI-generated tags, visual and textual descriptions, full extracted text, and 384-dimensional vector embeddings over your directory structure inside SQLite and FAISS.

---

## How It Works

1. **Two-Pass Multimodal Indexing (Memory-Safe for 8 GB RAM)**
   - **Pass 1 — Vision & OCR (`Moondream` + `RapidOCR`):** Upscales and pads screenshots to extract embedded text via ONNX-based RapidOCR, then runs `moondream` (1.8B) across all images in a single warm pass to describe visual objects, icons, and scenes (such as dice, calculators, or charts) before unloading the model.
   - **Pass 2 — Text Extraction & Fusion (`qwen2.5:1.5b`):** Parses full text (up to 30,000 characters) from `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.odt`/`.ods`/`.odp`, `.epub`, `.html`/`.svg`, and source-code files, then fuses extracted text and image descriptions into 3 concise topic tags and a 2-sentence summary using structured JSON output.
2. **Dual-Store Persistence (`SQLite` + `FAISS`)**
   - Stores file paths, tags, summaries, and full extracted text in `tags.db`, paired with L2-normalized 384-dimensional embeddings (`all-MiniLM-L6-v2`) in `files.index` (`IndexFlatIP`).
3. **Three-Signal Hybrid Search**
   - Combines dense semantic cosine similarity, contiguous phrase matching, and fuzzy token matching (`SequenceMatcher`) so both conceptual queries and exact filenames or minor typos rank accurately.
4. **Non-Destructive Browser UI**
   - Streams folder uploads one file at a time with live progress, ignores noisy folders (`.git`, `venv`, `node_modules`, `__pycache__`), opens matched files directly in the browser via path-traversal-guarded `/open` links, and keeps deletions synchronized across disk, SQLite, and FAISS.

---

## Project Files

- `app.py` — FastAPI backend handling file extraction, OCR, Ollama model orchestration, SQLite + FAISS storage, and hybrid search.
- `index.html` — Vanilla HTML/JS frontend for two-pass folder uploads, tag filtering, semantic search, and file actions.
- *Generated automatically at runtime:* `uploads/` (stored files), `tags.db` (SQLite metadata and text), and `files.index` (FAISS vector index).

---

## Windows 11 Setup & Installation

### Prerequisites
- **Windows 11** (64-bit) with at least **8 GB RAM** and **~5 GB free disk space**
- **Python 3.10 – 3.12** from [python.org/downloads](https://www.python.org/downloads/) (check **"Add python.exe to PATH"** during installation)
- **Ollama for Windows** from [ollama.com/download/windows](https://ollama.com/download/windows)

### Step 1: Install Ollama & Pull Local Models
1. Download and install Ollama for Windows from [ollama.com/download/windows](https://ollama.com/download/windows) (or run `winget install Ollama.Ollama` in PowerShell).
2. Open **PowerShell** and download the two required local models:
   ```powershell
   ollama pull moondream
   ollama pull qwen2.5:1.5b
   ```
3. Confirm both models are listed:
   ```powershell
   ollama list
   ```

### Step 2: Set Up the Python Environment
Open **PowerShell** inside the `Smart_Directory` folder and run:

```powershell
# 1. Create a virtual environment
python -m venv venv

# 2. Activate the virtual environment
.\venv\Scripts\Activate.ps1

# (If PowerShell blocks script activation, run this once and repeat step 2:)
# Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# 3. Install all required Python dependencies
pip install fastapi uvicorn python-multipart pydantic ollama sentence-transformers faiss-cpu numpy pillow rapidocr-onnxruntime pypdf fonttools python-docx python-pptx openpyxl
```

---

## Running the Application

1. With `(venv)` active in PowerShell inside `Smart_Directory`, start the server:
   ```powershell
   uvicorn app:app
   ```
2. Open **`http://localhost:8000`** in your browser.
3. Click **Browse...** to select any local folder and click **Upload & Auto-Tag Folder**.
   - *Note:* On an 8 GB RAM CPU-only laptop, the first image in Pass 1 takes ~30–90 seconds while Ollama cold-loads `moondream` into memory; subsequent files run significantly faster.
4. Search by natural-language concepts, visual objects, or keywords, click any file link to open it directly, or click a `#Tag` button to filter results.