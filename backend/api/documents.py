import asyncio
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import BaseModel, Field

from config import QDRANT_ENABLED, RAG_DEFAULT_BUSINESS_ID
from database.mongodb import get_db
from middleware.auth import AuthenticatedUser, require_admin
from services.embeddings import generate_embeddings
from services.hospital_info import get_hospital_info, refresh_hospital_info_from_db
from services.rag import invalidate_rag_cache
from services.vector_store import delete_document_chunks, store_chunks

router = APIRouter()

MAX_PDF_SIZE = 20 * 1024 * 1024  # 20 MB


class DocumentUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    status: Optional[str] = Field(default=None, min_length=1, max_length=50)


def _documents_collection():
    db = get_db()
    if db is None:
        return None
    return db["knowledge_documents"]


def _format_document(doc: dict) -> dict:
    return {
        "doc_id": doc.get("doc_id") or str(doc.get("_id", "")),
        "filename": doc.get("filename", "unknown.pdf"),
        "business_id": doc.get("business_id", ""),
        "category": doc.get("category", "General Documents"),
        "description": doc.get("description", ""),
        "size_bytes": doc.get("size_bytes", 0),
        "page_count": doc.get("page_count", 0),
        "chunk_count": doc.get("chunk_count", 0),
        "stored_count": doc.get("stored_count", 0),
        "status": doc.get("status", "Active"),
        "uploaded_by": doc.get("uploaded_by", "Admin"),
        "upload_date": doc.get("upload_date", ""),
        "last_updated": doc.get("last_updated", ""),
    }


async def _read_pdf_bounded(file: UploadFile) -> bytes:
    """Read uploaded PDF in chunks up to MAX_PDF_SIZE to prevent RAM exhaustion."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_PDF_SIZE:
            raise HTTPException(
                status_code=413,
                detail="The PDF must be 20 MB or smaller.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/documents/extract")
async def extract_pdf(
    file: UploadFile = File(...),
    admin: AuthenticatedUser = Depends(require_admin),
):
    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=400,
            detail="Please upload a PDF file.",
        )

    pdf_bytes = await _read_pdf_bounded(file)

    if not pdf_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    def _parse_pages_sync() -> tuple[int, list[dict]]:
        with pymupdf.open(
            stream=pdf_bytes,
            filetype="pdf",
        ) as document:
            if document.is_encrypted:
                raise HTTPException(
                    status_code=400,
                    detail="Password-protected PDFs are not supported.",
                )
            extracted = []
            for page_number, page in enumerate(document, start=1):
                text = page.get_text().strip()
                if text:
                    extracted.append({
                        "page": page_number,
                        "text": text,
                    })
            return len(document), extracted

    try:
        page_count, pages = await asyncio.to_thread(_parse_pages_sync)
        if not pages:
            raise HTTPException(
                status_code=422,
                detail=(
                    "No extractable text was found. "
                    "This PDF may require OCR."
                ),
            )

        return {
            "filename": file.filename,
            "page_count": page_count,
            "extracted_pages": len(pages),
            "pages": pages,
        }

    except HTTPException:
        raise

    except Exception as error:
        print("PDF extraction error:", repr(error))

        raise HTTPException(
            status_code=400,
            detail="The PDF could not be read.",
        )
    finally:
        await file.close()
        
        

splitter = RecursiveCharacterTextSplitter(
    chunk_size=800,
    chunk_overlap=120,
    separators=["\n\n", "\n", ". ", " ", ""],
)


@router.post("/documents/chunk")
async def chunk_pdf(
    file: UploadFile = File(...),
    admin: AuthenticatedUser = Depends(require_admin),
):
    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=400,
            detail="Please upload a PDF file.",
        )

    pdf_bytes = await _read_pdf_bounded(file)

    if not pdf_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    def _chunk_pdf_sync() -> tuple[int, list[dict]]:
        with pymupdf.open(
            stream=pdf_bytes,
            filetype="pdf",
        ) as document:
            if document.is_encrypted:
                raise HTTPException(
                    status_code=400,
                    detail="Password-protected PDFs are not supported.",
                )
            out_chunks = []
            for page_number, page in enumerate(document, start=1):
                page_text = page.get_text().strip()
                if not page_text:
                    continue
                page_chunks = splitter.split_text(page_text)
                for chunk_index, chunk_text in enumerate(page_chunks):
                    out_chunks.append({
                        "text": chunk_text,
                        "metadata": {
                            "filename": file.filename or "unknown.pdf",
                            "page": page_number,
                            "chunk_index": chunk_index,
                        },
                    })
            return len(document), out_chunks

    try:
        page_count, chunks = await asyncio.to_thread(_chunk_pdf_sync)
        if not chunks:
            raise HTTPException(
                status_code=422,
                detail="No extractable text was found in the PDF.",
            )

        return {
            "filename": file.filename,
            "page_count": page_count,
            "chunk_count": len(chunks),
            "chunks": chunks,
        }

    except HTTPException:
        raise

    except Exception as error:
        print("PDF chunking error:", repr(error))

        raise HTTPException(
            status_code=400,
            detail="The PDF could not be processed.",
        )

    finally:
        await file.close()
        
        
@router.post("/documents/index")
async def index_pdf(
    business_id: Optional[str] = Form(default=None),
    category: str = Form(default="General Documents"),
    description: str = Form(default=""),
    uploaded_by: str = Form(default="Admin"),
    file: UploadFile = File(...),
    admin: AuthenticatedUser = Depends(require_admin),
):
    resolved_business_id = (
        (business_id or "").strip()
        or RAG_DEFAULT_BUSINESS_ID
        or "demo-business-001"
    )

    is_pdf = (
        file.content_type == "application/pdf"
        or (file.filename or "").lower().endswith(".pdf")
    )
    if not is_pdf:
        raise HTTPException(
            status_code=400,
            detail="Please upload a PDF file.",
        )

    pdf_bytes = await _read_pdf_bounded(file)

    if not pdf_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    doc_id = f"DOC-{uuid4().hex[:8].upper()}"

    def _extract_index_chunks_sync() -> tuple[int, list[dict], list[str]]:
        with pymupdf.open(
            stream=pdf_bytes,
            filetype="pdf",
        ) as document:
            if document.is_encrypted:
                raise HTTPException(
                    status_code=400,
                    detail="Password-protected PDFs are not supported.",
                )

            p_count = len(document)
            out_chunks = []
            text_parts = []

            for page_number, page in enumerate(document, start=1):
                page_text = page.get_text().strip()

                if not page_text:
                    continue

                text_parts.append(page_text)

                for chunk_index, text in enumerate(
                    splitter.split_text(page_text)
                ):
                    out_chunks.append({
                        "text": text,
                        "metadata": {
                            "doc_id": doc_id,
                            "filename": file.filename or "unknown.pdf",
                            "category": category.strip() or "General Documents",
                            "page": page_number,
                            "chunk_index": chunk_index,
                        },
                    })
            return p_count, out_chunks, text_parts

    try:
        page_count, chunks, full_text_parts = await asyncio.to_thread(_extract_index_chunks_sync)

        if not chunks:
            raise HTTPException(
                status_code=422,
                detail="No extractable text was found in the PDF.",
            )

        embeddings = await asyncio.to_thread(
            generate_embeddings,
            [chunk["text"] for chunk in chunks],
            15000,
        )

        stored_count = await asyncio.to_thread(
            store_chunks,
            chunks,
            embeddings,
            resolved_business_id,
        )
        if QDRANT_ENABLED and stored_count == 0:
            raise HTTPException(
                status_code=502,
                detail="Qdrant vector store is configured but did not store any chunks. Check QDRANT_URL and QDRANT_API_KEY.",
            )

        invalidate_rag_cache(resolved_business_id)

        today = datetime.now(timezone.utc).date().isoformat()
        now_iso = datetime.now(timezone.utc).isoformat()
        raw_text = "\n\n".join(full_text_parts)[:25000]
        doc_record = {
            "doc_id": doc_id,
            "filename": file.filename or "unknown.pdf",
            "business_id": resolved_business_id,
            "category": category.strip() or "General Documents",
            "description": description.strip() or (
                f"Indexed {len(chunks)} chunks ({stored_count} stored in vector index)."
            ),
            "raw_text": raw_text,
            "size_bytes": len(pdf_bytes),
            "page_count": page_count,
            "chunk_count": len(chunks),
            "stored_count": stored_count,
            "status": "Active" if stored_count > 0 or not QDRANT_ENABLED else "Failed",
            "uploaded_by": uploaded_by.strip() or "Admin",
            "upload_date": today,
            "last_updated": today,
            "created_at": now_iso,
        }

        col = _documents_collection()
        if col is not None:
            await asyncio.to_thread(col.insert_one, dict(doc_record))

        try:
            await asyncio.to_thread(refresh_hospital_info_from_db, resolved_business_id)
        except Exception as info_err:
            print("Hospital info refresh skipped:", repr(info_err))

        return {
            "message": "PDF indexed successfully.",
            "doc_id": doc_id,
            "filename": file.filename,
            "business_id": resolved_business_id,
            "chunk_count": len(chunks),
            "stored_count": stored_count,
            "document": _format_document(doc_record),
        }

    except HTTPException:
        raise

    except Exception as error:
        print("PDF indexing error:", repr(error))

        raise HTTPException(
            status_code=500,
            detail="The PDF could not be indexed.",
        )

    finally:
        await file.close()


@router.get("/documents")
def list_documents(current_admin: AuthenticatedUser = Depends(require_admin)):
    col = _documents_collection()
    if col is None:
        raise HTTPException(
            status_code=503,
            detail="MongoDB connection unavailable",
        )
    docs = [
        _format_document(doc)
        for doc in col.find().sort("created_at", -1)
    ]
    return {
        "documents": docs,
        "qdrant_enabled": QDRANT_ENABLED,
        "business_id": RAG_DEFAULT_BUSINESS_ID or "demo-business-001",
    }


@router.patch("/documents/{doc_id}")
def update_document(
    doc_id: str,
    payload: DocumentUpdateRequest,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    col = _documents_collection()
    if col is None:
        raise HTTPException(
            status_code=503,
            detail="MongoDB connection unavailable",
        )
    existing = col.find_one({"doc_id": doc_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")

    updates: dict = {}
    if payload.name is not None:
        updates["filename"] = payload.name.strip()
    if payload.category is not None:
        updates["category"] = payload.category.strip()
    if payload.description is not None:
        updates["description"] = payload.description.strip()
    if payload.status is not None:
        updates["status"] = payload.status.strip()

    if updates:
        updates["last_updated"] = datetime.now(timezone.utc).date().isoformat()
        col.update_one({"doc_id": doc_id}, {"$set": updates})
        existing.update(updates)
        try:
            refresh_hospital_info_from_db(existing.get("business_id"))
        except Exception as info_err:
            print("Hospital info refresh skipped:", repr(info_err))

    return {
        "message": "Document updated successfully",
        "document": _format_document(existing),
    }


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: str,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    col = _documents_collection()
    if col is None:
        raise HTTPException(
            status_code=503,
            detail="MongoDB connection unavailable",
        )
    existing = col.find_one({"doc_id": doc_id}, {"business_id": 1})
    result = col.delete_one({"doc_id": doc_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Document not found")

    qdrant_deleted = delete_document_chunks(doc_id)
    bid = (existing or {}).get("business_id")
    invalidate_rag_cache(bid)
    try:
        refresh_hospital_info_from_db(bid)
    except Exception as info_err:
        print("Hospital info refresh skipped:", repr(info_err))
    return {
        "message": "Document deleted successfully",
        "doc_id": doc_id,
        "vectors_deleted": qdrant_deleted,
    }


@router.get("/hospital-info")
def fetch_hospital_info(business_id: Optional[str] = None):
    """Public endpoint returning hospital information derived from active Knowledge Base PDFs."""
    return get_hospital_info(business_id)