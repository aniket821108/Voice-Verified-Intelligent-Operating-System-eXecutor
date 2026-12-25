"""Local extraction and semantic retrieval. Answers quote stored source text only."""

import asyncio
import hashlib
import io
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select

from vyronix.config import VyronixSettings
from vyronix.core.security import validate_safe_path
from vyronix.db.models import KnowledgeChunk, PersonalDocument, Resume
from vyronix.db.session import DatabaseManager
from vyronix.tools.registry import RiskTier, ToolRegistry


def extract(path: Path) -> tuple[str, list[str]]:
    if not path.is_file() or path.stat().st_size > 12 * 1024 * 1024:
        raise ValueError("Select a local document up to 12 MB.")
    raw = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(io.BytesIO(raw))
        if len(pdf.pages) > 200:
            raise ValueError("Select a PDF of at most 200 pages.")
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    elif suffix == ".docx":
        from docx import Document

        document = Document(io.BytesIO(raw))
        lines = [p.text for p in document.paragraphs]
        lines.extend(c.text for t in document.tables for row in t.rows for c in row.cells)
        text = "\n".join(lines)
    elif suffix in {".txt", ".md"}:
        text = raw.decode("utf-8-sig")
    else:
        raise ValueError("Choose a TXT, Markdown, DOCX or text PDF.")
    if not text.strip() or len(text) > 500000:
        raise ValueError("No usable text or document exceeds 500,000 characters.")
    chunks = []
    current = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        for part in re.findall(r".{1,650}", line):
            if len(current) + len(part) > 650 and current:
                chunks.append(current)
                current = ""
            current = (current + "\n" + part).strip()
    if current:
        chunks.append(current)
    return hashlib.sha256(raw).hexdigest(), chunks


class Knowledge:
    def __init__(self, db: DatabaseManager, cfg: VyronixSettings) -> None:
        self.db = db
        self.cfg = cfg
        self.directory = cfg.resolved_data_dir / "vectors"
        self.model: Any = None
        self.tokenizer: Any = None
        self.lock = asyncio.Lock()

    def embed(self, texts: list[str]) -> Any:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if self.model is None:
            base = self.cfg.resolved_data_dir / "models" / "minilm"
            self.tokenizer = Tokenizer.from_file(str(base / "tokenizer.json"))
            self.tokenizer.enable_truncation(max_length=256)
            self.tokenizer.enable_padding()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            self.model = ort.InferenceSession(
                str(base / "model_quint8_avx2.onnx"),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        batches = []
        for i in range(0, len(texts), 16):
            tokens = self.tokenizer.encode_batch(texts[i : i + 16])
            ids = np.array([x.ids for x in tokens], dtype=np.int64)
            mask = np.array([x.attention_mask for x in tokens], dtype=np.int64)
            hidden = self.model.run(
                None,
                {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)},
            )[0]
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
            batches.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
        return np.vstack(batches).astype("float32")

    async def ingest(self, path: str) -> dict[str, Any]:
        import numpy as np

        file = validate_safe_path(path, self.cfg.allowed_workspace_roots)
        digest, chunks = await asyncio.to_thread(extract, file)
        async with self.lock, self.db.session() as session:
            doc = await session.scalar(select(PersonalDocument).filter_by(sha256_hash=digest))
            self.directory.mkdir(exist_ok=True)
            target = self.directory / (digest + ".npy")
            if not doc or not target.exists():
                vectors = await asyncio.to_thread(self.embed, chunks)
                tmp = target.with_suffix(".tmp")
                with tmp.open("wb") as f:
                    np.save(f, vectors, allow_pickle=False)
                tmp.replace(target)
            duplicate = bool(doc)
            if not doc:
                doc = PersonalDocument(
                    user_id=1,
                    filename=file.name,
                    file_type=file.suffix,
                    storage_path=str(file),
                    sha256_hash=digest,
                )
                session.add(doc)
                await session.flush()
                session.add_all(
                    [
                        KnowledgeChunk(
                            document_id=doc.id,
                            chunk_index=i,
                            content=text,
                            vector_id=f"{digest}:{i}",
                            token_count=len(text.split()),
                        )
                        for i, text in enumerate(chunks)
                    ]
                )
                await session.commit()
            return {
                "id": doc.id,
                "source": doc.filename,
                "chunks": len(chunks),
                "duplicate": duplicate,
            }

    async def search(self, query: str) -> dict[str, Any]:
        import numpy as np

        if not query.strip() or len(query) > 500:
            raise ValueError("Enter a short question.")
        async with self.lock, self.db.session() as session:
            docs = (await session.scalars(select(PersonalDocument))).all()
            if not docs:
                return {"matches": [], "answer": "UNKNOWN"}
            q = (await asyncio.to_thread(self.embed, [query]))[0]
            results = []
            terms = words(query)
            for doc in docs:
                chunks = (
                    await session.scalars(
                        select(KnowledgeChunk)
                        .filter_by(document_id=doc.id)
                        .order_by(KnowledgeChunk.chunk_index)
                    )
                ).all()
                path = self.directory / (doc.sha256_hash + ".npy")
                if not path.exists():
                    continue
                scores = np.load(path, allow_pickle=False) @ q
                for chunk, score in zip(chunks, scores, strict=True):
                    overlap = terms & words(chunk.content)
                    if not overlap or (score < 0.18 and overlap != terms):
                        continue
                    results.append(
                        {
                            "source": doc.filename,
                            "chunk": chunk.chunk_index + 1,
                            "quote": chunk.content,
                            "similarity": round(float(score), 4),
                        }
                    )
            results.sort(key=lambda r: r["similarity"], reverse=True)
            return {"matches": results[:4], "answer": results[0]["quote"] if results else "UNKNOWN"}

    async def tailor(self, document_id: int, role: str) -> dict[str, Any]:
        async with self.db.session() as session:
            doc = await session.get(PersonalDocument, document_id)
            if not doc:
                raise ValueError("Select an indexed resume by ID.")
            chunks = (
                await session.scalars(
                    select(KnowledgeChunk)
                    .filter_by(document_id=doc.id)
                    .order_by(KnowledgeChunk.chunk_index)
                )
            ).all()
            terms = words(role)
            lines = list(dict.fromkeys(line for c in chunks for line in c.content.splitlines()))
            matches = [line for line in lines if words(line) & terms]
            if not matches:
                return {"answer": "UNKNOWN", "reason": "No supported experience found."}
            ranked = sorted(matches, key=lambda line: -len(terms & words(line)))[:15]
            draft = "\n".join(ranked)
            resume = Resume(
                user_id=1,
                profile_name=doc.filename,
                raw_text=draft,
                version_tag="extractive",
                is_base=False,
            )
            session.add(resume)
            await session.commit()
            return {
                "resume_id": resume.id,
                "source": doc.filename,
                "relevant_experience": draft,
                "unverified_terms": sorted(terms - words(draft))[:40],
            }

    def outline(self, path: str) -> dict[str, Any]:
        import ast

        source = validate_safe_path(path, self.cfg.allowed_workspace_roots)
        if source.suffix.lower() != ".py" or source.stat().st_size > 1_000_000:
            raise ValueError("Choose Python source up to 1 MB.")
        tree = ast.parse(source.read_bytes())
        nodes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        return {
            "file": source.name,
            "symbols": sorted(
                [
                    {"line": n.lineno, "name": n.name, "kind": type(n).__name__}
                    for n in ast.walk(tree)
                    if isinstance(n, nodes)
                ],
                key=lambda item: item["line"],
            )[:300],
        }

    def pdf_page(self, path: str, page: int = 1) -> dict[str, Any]:
        from pypdf import PdfReader

        source = validate_safe_path(path, self.cfg.allowed_workspace_roots)
        if source.suffix.lower() != ".pdf" or source.stat().st_size > 12 * 1024 * 1024:
            raise ValueError("Choose a PDF up to 12 MB.")
        pdf = PdfReader(io.BytesIO(source.read_bytes()))
        if not 1 <= page <= len(pdf.pages) <= 200:
            raise ValueError("Invalid page or PDF exceeds 200 pages.")
        return {
            "source": source.name,
            "page": page,
            "pages": len(pdf.pages),
            "text": pdf.pages[page - 1].extract_text()[:30000] or "No embedded text.",
        }

    def register(self, registry: ToolRegistry) -> None:
        for name, handler, level, desc in [
            (
                "code.outline",
                self.outline,
                RiskTier.LEVEL_1,
                "List symbols without executing Python.",
            ),
            ("documents.pdf_page", self.pdf_page, RiskTier.LEVEL_1, "Read one PDF page."),
            (
                "documents.ingest",
                self.ingest,
                RiskTier.LEVEL_2,
                "Index one selected document locally.",
            ),
            ("documents.search", self.search, RiskTier.LEVEL_1, "Find exact passages and sources."),
            (
                "resume.tailor",
                self.tailor,
                RiskTier.LEVEL_2,
                "Extract matching, sourced resume lines.",
            ),
        ]:
            registry.register(
                handler, name=name, risk_level=level, category="knowledge", description=desc
            )


def words(text: str) -> set[str]:
    return {term.rstrip(".") for term in re.findall(r"[a-z0-9][a-z0-9+#.-]*", text.lower())} - {
        "a",
        "an",
        "is",
        "the",
        "to",
        "are",
        "what",
        "do",
        "my",
        "i",
        "we",
        "for",
        "in",
        "of",
        "and",
        "or",
        "experience",
        "with",
        "does",
        "have",
        "can",
        "skills",
        "skill",
        "know",
        "you",
        "me",
        "about",
    }
