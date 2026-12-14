# AI Smart Directory

A local-first, non-destructive multimodal file indexer and semantic search engine built to run smoothly on **8 GB RAM** machines without Docker or external cloud APIs.

Instead of moving or renaming files on disk, it layers AI-generated tags, visual and textual descriptions, full extracted text, and 384-dimensional vector embeddings over your directory structure inside SQLite and FAISS.

---

## How It Works

1. **Two-Pass Multimodal Indexing (Memory-Safe for 8 GB RAM)**
   - **Pass 1 — Vision & OCR (`Moondream` + `RapidOCR`):** Upscales and pads screenshots to extract embedded text via ONNX-based RapidOCR, then runs `moondream` (1.8B) across all images in a single warm pass to list visible objects, icons, and scenes (such as dice, calculators, or charts) before unloading the model.
   - **Pass 2 — Text Extraction & Fusion (`qwen2.5:1.5b`):** Parses full text (up to 30,000 characters) from `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.odt`/`.ods`/`.odp`, `.epub`, `.html`/`.svg`, and source-code files, then fuses extracted text and image descriptions into 3 concise topic tags and a 2-sentence summary using structured JSON output.
2. **Dual-Store Persistence (`SQLite` + `FAISS`)**
   - Stores file paths, tags, summaries, and full extracted text in `tags.db`, paired with L2-normalized 384-dimensional embeddings (`all-MiniLM-L6-v2`) in `files.index` (`IndexFlatIP`).
3. **Three-Signal Hybrid Search**
   - Combines dense semantic cosine similarity, contiguous phrase matching, and fuzzy token matching (`SequenceMatcher`) so both conceptual queries and exact filenames or minor typos rank accurately.
4. **Non-Destructive Browser UI**
   - Streams folder uploads one file at a time with live progress, ignores noisy folders (`.git`, `venv`, `node_modules`, `__pycache__`), opens matched files directly in the browser via path-traversal-guarded `/open` links, and keeps deletions synchronized across disk, SQLite, and FAISS.

---

## Project Structure

- `app.py` — FastAPI backend handling file extraction, OCR, Ollama model orchestration, SQLite + FAISS storage, and hybrid search.
- `index.html` — Vanilla HTML/JS frontend for two-pass folder uploads, tag filtering, semantic search, and file actions.
- *Generated automatically at runtime:* `uploads/` (stored files), `tags.db` (SQLite metadata and text), and `files.index` (FAISS vector index).

---

## Windows 11 Setup Guide

### Prerequisites

Before starting, make sure you have:
- **Windows 11** (64-bit) with at least **8 GB RAM** and **~5 GB free disk space**.
- **Python 3.10, 3.11, or 3.12** from [python.org/downloads](https://www.python.org/downloads/)
  - **Important:** On the very first screen of the Python installer, check the box **"Add python.exe to PATH"** before clicking **Install Now**.
- **Git for Windows** from [git-scm.com/download/win](https://git-scm.com/download/win) *(optional — only needed if using Option A below instead of downloading a ZIP)*.

---

### Step 1: Download or Clone the Repository

Choose **either** Option A (using Git) or Option B (downloading as a ZIP file in your browser).

#### Option A: Clone via Git (Recommended)
1. Press **`Win + X`** on your keyboard and click **Terminal** (or **PowerShell**).
2. Navigate to where you want to store the project (for example, your Desktop) and clone the repository:
   ```powershell
   cd $HOME\Desktop
   git clone [https://github.com/porwalshresth/Smart_Directory.git](https://github.com/porwalshresth/Smart_Directory.git)
   cd Smart_Directory
   ```
3. Verify the project files are present:
   ```powershell
   dir
   ```
   You should see `app.py`, `index.html`, and `README.md`.

#### Option B: Download as ZIP (No Git Required)
1. Open **[https://github.com/porwalshresth/Smart_Directory](https://github.com/porwalshresth/Smart_Directory)** in your browser.
2. Click the green **`<> Code`** button near the top-right of the file list and select **Download ZIP**.
3. Open **File Explorer**, go to your **Downloads** folder, right-click **`Smart_Directory-main.zip`**, and click **Extract All...** $\rightarrow$ **Extract**.
4. Open the extracted folder until you see **`app.py`** and **`index.html`** directly inside it *(note: Windows sometimes creates an outer `Smart_Directory-main` folder containing a second `Smart_Directory-main` folder—make sure you are inside the inner folder that directly holds `app.py`)*.
5. Right-click on an empty white space inside that folder and click **Open in Terminal** (or **Open PowerShell window here**).

---

### Step 2: Install Ollama for Windows & Pull the Local Models

1. Install Ollama using **either** method:
   - **Installer:** Download and run `OllamaSetup.exe` from [ollama.com/download/windows](https://ollama.com/download/windows).
   - **PowerShell (`winget`):**
     ```powershell
     winget install --id Ollama.Ollama
     ```
2. Confirm the **Ollama llama icon** appears in your Windows 11 system tray (bottom-right corner of the taskbar, near the clock). If it is not running, open the **Start Menu**, type `Ollama`, and launch it.
3. Open a **new** PowerShell / Terminal window (so the updated `PATH` loads) and download the two required AI models:
   ```powershell
   ollama pull moondream
   ollama pull qwen2.5:1.5b
   ```
4. Verify both models finished downloading:
   ```powershell
   ollama list
   ```
   Both `moondream:latest` and `qwen2.5:1.5b` should appear in the output.

---

### Step 3: Set Up the Python Virtual Environment & Dependencies

In your Terminal / PowerShell window inside the **`Smart_Directory`** folder (the folder containing `app.py`), run these commands one by one:

1. **Create an isolated virtual environment:**
   ```powershell
   python -m venv venv
   ```

2. **Activate the virtual environment:**
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
   *(If PowerShell shows a red security error saying `"running scripts is disabled on this system"`, run the command below once, type `Y` if prompted, and then re-run `.\venv\Scripts\Activate.ps1`:)*
   ```powershell
   Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
   ```
   When activated, **`(venv)`** will appear at the start of your terminal prompt.

3. **Upgrade `pip` and install all required packages:**
   ```powershell
   python -m pip install --upgrade pip
   pip install fastapi uvicorn python-multipart pydantic ollama sentence-transformers faiss-cpu numpy pillow rapidocr-onnxruntime pypdf fonttools python-docx python-pptx openpyxl
   ```
   *(First-time installation downloads PyTorch/ONNX runtime libraries and may take 2–4 minutes depending on your internet speed.)*

---

### Step 4: Run & Use the Application

1. With **`(venv)`** active inside the `Smart_Directory` folder, start the local server:
   ```powershell
   uvicorn app:app
   ```
   Wait until you see:
   ```text
   INFO:     Uvicorn running on [http://127.0.0.1:8000](http://127.0.0.1:8000) (Press CTRL+C to quit)
   ```
   *(Leave this terminal window open while using the app.)*

2. Open your browser (Chrome, Edge, or Firefox) and go to:
   **`http://localhost:8000`**

3. **Index a folder:**
   - Click **Browse...**, pick any folder containing PDFs, Office documents, notes, code, or images, and click **Upload & Auto-Tag Folder**.
   - **Pass 1 (Vision):** Processes all images using `RapidOCR` + `Moondream` while keeping the vision model warm in RAM. *(On an 8 GB RAM CPU-only laptop, the first image takes ~30–90 seconds while Ollama loads `moondream` into memory; remaining files run much faster.)*
   - **Pass 2 (Tagging):** Extracts text from all documents and fuses everything via `qwen2.5:1.5b` into searchable tags and summaries.

4. **Search & manage files:**
   - Type natural-language queries, visual object names (e.g., `dice`, `calculator`), or exact keywords into the search bar and press **Enter** or click **Semantic Search**.
   - Click any **`#Tag`** button at the top to filter by topic, click a file name to open it in a new browser tab, or click **`×`** to remove a file from the index and `uploads/` folder.

5. **Stopping and restarting later:**
   - To stop the server, press **`Ctrl + C`** in the PowerShell window.
   - The next time you want to use the app, you do **not** need to reinstall anything—just open Terminal inside `Smart_Directory` and run:
     ```powershell
     .\venv\Scripts\Activate.ps1
     uvicorn app:app
     ```

---

## Troubleshooting (Windows 11)

- **`'python' is not recognized as an internal or external command`:** Re-run the Python installer, select **Modify**, check **Add Python to environment variables**, and open a new Terminal window.
- **`ERROR: Error loading ASGI app. Could not import module "app"`:** You are one folder level too high (common when extracting a GitHub ZIP). Run `cd Smart_Directory-main` until `dir` shows `app.py`, then run `uvicorn app:app`.
- **Connection error to Ollama during upload:** Click the **`^`** arrow in the bottom-right Windows taskbar to verify the Ollama icon is running; if not, launch **Ollama** from the Start Menu.