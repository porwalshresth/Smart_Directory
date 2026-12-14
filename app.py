from difflib import SequenceMatcher
from io import BytesIO
import json, re, sqlite3, traceback, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
import faiss
import numpy as np
from fastapi import FastAPI, Form, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sentence_transformers import SentenceTransformer
from pypdf import PdfReader
from PIL import Image, ImageOps
from docx import Document
from pptx import Presentation
import openpyxl
from pydantic import BaseModel
from ollama import chat
from rapidocr_onnxruntime import RapidOCR

app = FastAPI()
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
BASE_UPLOAD = UPLOAD_DIR.resolve()

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}
BINARY_EXTS = {
    ".zip", ".tar", ".gz", ".7z", ".rar", ".zst", ".pkg", ".deb",
    ".mp4", ".mkv", ".avi", ".mp3", ".wav", ".flac",
    ".exe", ".bin", ".so", ".o", ".a", ".pyc", ".db", ".sqlite", ".whl",
}
IGNORE_DIRS = {".git", "venv", ".venv", "node_modules", "__pycache__", ".idea", ".vscode", ".pytest_cache"}
IGNORE_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}

# 1. Lightweight CPU models (~450 MB RAM combined)
ocr_engine = RapidOCR(**{"Global.max_side_len": 2500, "Det.box_thresh": 0.3})
text_model = SentenceTransformer("all-MiniLM-L6-v2")

# 2. SQLite setup (main index + Pass-1 vision cache)
db = sqlite3.connect("tags.db", check_same_thread=False)
db.execute(
    "CREATE TABLE IF NOT EXISTS files "
    "(path TEXT PRIMARY KEY, tags TEXT, summary TEXT DEFAULT '', content TEXT DEFAULT '')"
)
db.execute(
    "CREATE TABLE IF NOT EXISTS image_vision "
    "(path TEXT PRIMARY KEY, visual_desc TEXT DEFAULT '', ocr_text TEXT DEFAULT '')"
)
for col in ("summary", "content"):
    try:
        db.execute(f"ALTER TABLE files ADD COLUMN {col} TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
db.commit()

# 3. Two-Pass Ensemble Helpers (Moondream -> qwen2.5:1.5b)
class FileMeta(BaseModel):
    tags: list[str]
    summary: str

def describe_image_visuals(image_path: Path, keep_alive: int | str = "30s") -> str:
    try:
        with Image.open(image_path) as img:
            thumb = img.convert("RGB")
            thumb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            buf = BytesIO()
            thumb.save(buf, format="JPEG", quality=88)
            img_bytes = buf.getvalue()

        res = chat(
            model="moondream",
            messages=[{
                "role": "user",
                "content": (
                    "List every distinct object, icon, illustration, and person visible in this image "
                    "followed by a 1-sentence description."
                ),
                "images": [img_bytes],
            }],
            options={"temperature": 0, "num_predict": 130},
            keep_alive=keep_alive,
        )
        return (res.message.content or "").strip()
    except Exception as exc:
        print(f"[Moondream fallback for {image_path.name}]: {exc}")
        return ""

def summarize_and_tag(
    filename: str,
    text: str,
    visual_desc: str = "",
    is_image: bool = False,
    keep_alive: int | str = "30s",
) -> tuple[list[str], str]:
    combined = "\n".join(
        part for part in [
            f"Visual objects and scene: {visual_desc}" if visual_desc else "",
            f"Extracted text: {text[:1800]}" if text.strip() else "",
        ] if part
    )
    if not combined:
        if is_image:
            return ["Image"], f"Image file without readable text: {filename}"
        return ["Document"], f"File without extractable text: {filename}"

    prompt = (
        f"Analyze this file strictly based on the details below and return:\n"
        f"1. Exactly 3 concise 1-to-2 word topic tags in English.\n"
        f"2. A 2-sentence factual summary in English combining both the visual objects and text content, "
        f"without guessing or inventing names not present in the details.\n"
        f"Filename: {filename}\n"
        f"{combined}"
    )
    try:
        res = chat(
            model="qwen2.5:1.5b",
            messages=[
                {
                    "role": "system",
                    "content": "You are a precise file-indexing assistant. Respond strictly in English only.",
                },
                {"role": "user", "content": prompt},
            ],
            format=FileMeta.model_json_schema(),
            options={"temperature": 0},
            keep_alive=keep_alive,
        )
        parsed = FileMeta.model_validate_json(res.message.content)
        tags = [t.strip().title() for t in parsed.tags[:3] if t.strip()] or ["General"]
        return tags, parsed.summary.strip()
    except Exception as exc:
        print(f"[Tagger fallback for {filename}]: {exc}")
        return ["General"], (visual_desc or text[:160])

# 4. Full-document content + padded OCR extractor
def extract_full_text(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    raw = ""

    try:
        if ext == ".pdf":
            reader = PdfReader(str(file_path))
            raw = " ".join(page.extract_text() or "" for page in reader.pages[:50])

        elif ext == ".docx":
            doc = Document(str(file_path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.extend(c.text.strip() for c in row.cells if c.text.strip())
            raw = " ".join(parts)

        elif ext == ".pptx":
            prs = Presentation(str(file_path))
            parts = []
            for slide in prs.slides:
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        parts.append(shape.text_frame.text)
                    if shape.has_table:
                        for row in shape.table.rows:
                            parts.extend(c.text.strip() for c in row.cells if c.text.strip())
            raw = " ".join(parts)

        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            parts = []
            for sheet in wb.worksheets[:10]:
                for row in list(sheet.iter_rows(values_only=True))[:300]:
                    parts.extend(str(v) for v in row if v is not None)
            wb.close()
            raw = " ".join(parts)

        elif ext in {".odt", ".ods", ".odp"}:
            with zipfile.ZipFile(file_path) as zf:
                root = ET.fromstring(zf.read("content.xml"))
                raw = " ".join(t.strip() for t in root.itertext() if t.strip())

        elif ext == ".epub":
            with zipfile.ZipFile(file_path) as zf:
                pages = [n for n in zf.namelist() if n.endswith((".xhtml", ".html", ".htm"))][:25]
                chunks = [zf.read(n).decode("utf-8", errors="ignore") for n in pages]
                raw = re.sub(r"<[^>]+>", " ", " ".join(chunks))

        elif ext in {".html", ".htm", ".xml", ".svg"}:
            raw = re.sub(r"<[^>]+>", " ", file_path.read_text(errors="ignore"))

        elif ext in IMAGE_EXTS:
            with Image.open(file_path) as img:
                img = img.convert("RGB")
                w, h = img.size
                if h < 160 or w < 900:
                    scale = max(2, int(180 / max(h, 1)))
                    img = img.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
                img = ImageOps.expand(img, border=40, fill="white")
                result, _ = ocr_engine(np.array(img))
            raw = " ".join(line[1] for line in result) if result else ""

        elif ext not in BINARY_EXTS:
            candidate = file_path.read_text(errors="ignore")[:30000]
            if "\x00" not in candidate:
                raw = candidate

    except Exception as exc:
        print(f"[Extractor warning for {file_path.name}]: {exc}")
        raw = ""

    return " ".join(raw.split())[:30000]

def is_ignored(rel_path: Path) -> bool:
    if rel_path.name in IGNORE_FILES or rel_path.name.startswith("."):
        return True
    return any(part in IGNORE_DIRS or part.startswith(".") for part in rel_path.parts[:-1])

def resolve_safe_path(rel_str: str) -> Path:
    target = (UPLOAD_DIR / rel_str).resolve()
    if not target.is_relative_to(BASE_UPLOAD):
        raise HTTPException(status_code=400, detail="Invalid file path")
    return target

# 5. Persistent FAISS semantic index (384-d)
DIM = 384
INDEX_FILE = Path("files.index")
faiss_index = (
    faiss.read_index(str(INDEX_FILE))
    if INDEX_FILE.exists()
    else faiss.IndexIDMap(faiss.IndexFlatIP(DIM))
)

def build_search_text(rel_str: str, tags: list[str], summary: str, content: str) -> str:
    tag_str = " ".join(tags)
    return f"{rel_str} | {tag_str} | {summary} | {content[:1200]}"

def upsert_vector(rowid: int, text_for_search: str):
    vec = text_model.encode(text_for_search, normalize_embeddings=True)
    vec = np.asarray(vec, dtype="float32").reshape(1, DIM)
    faiss_index.add_with_ids(vec, np.array([rowid], dtype="int64"))

if faiss_index.ntotal == 0:
    for rowid, rel_str, tags_json, summary, content in db.execute(
        "SELECT rowid, path, tags, summary, content FROM files"
    ).fetchall():
        f_path = UPLOAD_DIR / rel_str
        if f_path.exists():
            full_text = content or extract_full_text(f_path)
            upsert_vector(rowid, build_search_text(rel_str, json.loads(tags_json), summary or "", full_text))
    if faiss_index.ntotal > 0:
        faiss.write_index(faiss_index, str(INDEX_FILE))

# 6. Routes
@app.get("/", response_class=HTMLResponse)
def home():
    return Path("index.html").read_text(encoding="utf-8")

@app.post("/stage-image")
def stage_image(
    file: UploadFile = File(...),
    rel_path: str = Form(...),
    unload_after: bool = Form(False),
):
    try:
        if is_ignored(Path(rel_path)):
            return {"status": "skipped", "path": rel_path}

        dest = resolve_safe_path(rel_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(file.file.read())

        ocr_text = extract_full_text(dest)
        visual_desc = describe_image_visuals(dest, keep_alive=(0 if unload_after else "30s"))

        db.execute(
            "REPLACE INTO image_vision (path, visual_desc, ocr_text) VALUES (?, ?, ?)",
            (rel_path, visual_desc, ocr_text),
        )
        db.commit()
        return {"status": "staged", "path": rel_path}
    except Exception as exc:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"detail": str(exc)})
    finally:
        if unload_after:
            try:
                chat(model="moondream", messages=[], keep_alive=0)
            except Exception:
                pass

@app.post("/index-file")
def index_file(
    rel_path: str = Form(...),
    unload_after: bool = Form(False),
    file: UploadFile | None = File(None),
):
    try:
        if is_ignored(Path(rel_path)):
            return {"status": "skipped", "path": rel_path}

        dest = resolve_safe_path(rel_path)
        if file is not None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(file.file.read())
        elif not dest.is_file():
            raise HTTPException(status_code=404, detail="Staged file not found")

        ext = dest.suffix.lower()
        keep = 0 if unload_after else "30s"

        if ext in BINARY_EXTS:
            tags, summary = [ext.lstrip(".").upper()], f"Binary archive or media file ({ext})."
            full_text = ""
        elif ext in IMAGE_EXTS:
            cached = db.execute(
                "SELECT visual_desc, ocr_text FROM image_vision WHERE path = ?", (rel_path,)
            ).fetchone()
            if cached:
                visual_desc, ocr_text = cached[0] or "", cached[1] or ""
            else:
                ocr_text = extract_full_text(dest)
                visual_desc = ""
            tags, summary = summarize_and_tag(
                dest.name, ocr_text, visual_desc=visual_desc, is_image=True, keep_alive=keep
            )
            full_text = f"Visual objects: {visual_desc} | OCR text: {ocr_text}".strip() if visual_desc else ocr_text
        else:
            full_text = extract_full_text(dest)
            tags, summary = summarize_and_tag(
                dest.name, full_text, is_image=False, keep_alive=keep
            )

        old = db.execute("SELECT rowid FROM files WHERE path = ?", (rel_path,)).fetchone()
        if old:
            faiss_index.remove_ids(np.array([old[0]], dtype="int64"))

        db.execute(
            "REPLACE INTO files (path, tags, summary, content) VALUES (?, ?, ?, ?)",
            (rel_path, json.dumps(tags), summary, full_text),
        )
        new_id = db.execute("SELECT rowid FROM files WHERE path = ?", (rel_path,)).fetchone()[0]
        upsert_vector(new_id, build_search_text(rel_path, tags, summary, full_text))

        db.commit()
        faiss.write_index(faiss_index, str(INDEX_FILE))
        return {"status": "indexed", "path": rel_path, "tags": tags}
    except Exception as exc:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"detail": str(exc)})
    finally:
        if unload_after:
            try:
                chat(model="qwen2.5:1.5b", messages=[], keep_alive=0)
            except Exception:
                pass

@app.get("/files")
def list_files(tag: str | None = None):
    rows = db.execute("SELECT path, tags, summary FROM files ORDER BY rowid DESC").fetchall()
    items = [{"path": r[0], "tags": json.loads(r[1]), "summary": r[2] or ""} for r in rows]
    return [i for i in items if not tag or tag in i["tags"]]

def token_matches(tok: str, haystack: str, words: set[str]) -> bool:
    if tok in haystack:
        return True
    if len(tok) < 4:
        return False
    return any(
        abs(len(w) - len(tok)) <= 2 and SequenceMatcher(None, tok, w).ratio() >= 0.80
        for w in words
    )

@app.get("/search")
def search_files(q: str, k: int = 8):
    if faiss_index.ntotal == 0:
        return []
    q_vec = text_model.encode(q, normalize_embeddings=True)
    q_vec = np.asarray(q_vec, dtype="float32").reshape(1, DIM)
    scores, ids = faiss_index.search(q_vec, faiss_index.ntotal)

    q_lower = q.lower().strip()
    q_tokens = [tok for tok in re.split(r"\W+", q_lower) if len(tok) >= 2]

    results = []
    for rowid, vec_score in zip(ids[0], scores[0]):
        if rowid == -1:
            continue
        row = db.execute(
            "SELECT path, tags, summary, content FROM files WHERE rowid = ?", (int(rowid),)
        ).fetchone()
        if not row:
            continue

        path, tags_json, summary, content = row[0], row[1], row[2] or "", row[3] or ""
        tags = json.loads(tags_json)
        haystack = f"{path} {' '.join(tags)} {summary} {content}".lower()
        words = set(re.findall(r"[a-z0-9]{3,}", haystack))

        q_clean = " ".join(q_tokens)
        exact_phrase_bonus = 0.35 if (q_clean and q_clean in haystack) else 0.0
        token_hits = sum(1 for tok in q_tokens if token_matches(tok, haystack, words))
        hit_ratio = (token_hits / len(q_tokens)) if q_tokens else 0.0
        all_tokens_bonus = 0.25 if (q_tokens and token_hits == len(q_tokens)) else 0.0
        token_bonus = (0.25 * hit_ratio) + all_tokens_bonus

        final_score = float(vec_score) + exact_phrase_bonus + token_bonus
        if final_score > 0.22:
            results.append({
                "path": path,
                "tags": tags,
                "summary": summary,
                "score": round(final_score, 3),
            })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:k]

@app.get("/open")
def open_file(path: str):
    target = resolve_safe_path(path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target)

@app.delete("/files")
def delete_file(path: str):
    target = resolve_safe_path(path)
    row = db.execute("SELECT rowid FROM files WHERE path = ?", (path,)).fetchone()
    if row:
        faiss_index.remove_ids(np.array([row[0]], dtype="int64"))
        db.execute("DELETE FROM files WHERE rowid = ?", (row[0],))
    db.execute("DELETE FROM image_vision WHERE path = ?", (path,))
    db.commit()
    faiss.write_index(faiss_index, str(INDEX_FILE))
    if target.is_file():
        target.unlink()
    return {"deleted": path}