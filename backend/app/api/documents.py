from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status

from app.api.auth import require_token
from app.api.deps import get_documents
from app.api.schemas import DocumentSchema, DocumentsSchema
from app.domain.exceptions import DocumentBusyError, DocumentError, DocumentNotFoundError
from app.ports.document_store import DocumentStorePort

router = APIRouter(dependencies=[Depends(require_token)])

DocId = Annotated[str, Path(pattern=r"^[0-9a-f]{12}$")]
Store = Annotated[DocumentStorePort | None, Depends(get_documents)]

# The file is the model's own HTML: even opened directly it must stay inert.
HEADERS = {"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"}

# Phone reading for the panel and app viewers (the PDF keeps the file as written): on a narrow
# screen a plain table becomes one card per row, each value under its column name; a table
# with merged cells scrolls sideways instead.
READER = b"""<style>
@media screen and (max-width: 720px) {
  table.byte-stack, table.byte-stack tbody, table.byte-stack tr, table.byte-stack td {
    display: block !important; width: auto !important; }
  table.byte-stack thead, table.byte-stack tr.byte-head { display: none !important; }
  table.byte-stack { border: 0 !important; }
  table.byte-stack tr { border: 1px solid rgba(127,127,127,.3) !important; border-radius: 10px;
    margin: 0 0 12px; padding: 8px 14px; }
  table.byte-stack td { border: 0 !important; padding: 5px 0 !important; }
  table.byte-stack td:first-child { font-weight: 600; font-size: 1.05em; }
  table.byte-stack td + td[data-label]::before { content: attr(data-label); display: block;
    font-size: .75em; font-weight: 700; letter-spacing: .04em; text-transform: uppercase;
    opacity: .65; }
  table:not(.byte-stack) { display: block !important; max-width: 100%; overflow-x: auto; }
  pre { overflow-x: auto; }
  img, svg, video { max-width: 100%; height: auto; }
}
</style>
<script>
document.addEventListener('DOMContentLoaded', () => {
  for (const table of document.querySelectorAll('table')) {
    const rows = [...table.rows];
    const head = table.tHead?.rows[0]
      ?? (rows[0] && [...rows[0].cells].every((c) => c.tagName === 'TH') ? rows[0] : null);
    if (!head) continue;
    const labels = [...head.cells].map((c) => c.textContent.trim());
    const body = rows.filter((r) => r.parentElement !== table.tHead && r !== head);
    const plain = body.length && body.every((r) => r.cells.length === labels.length
      && [...r.cells].every((c) => c.colSpan === 1 && c.rowSpan === 1));
    if (!plain || table.tHead?.rows.length > 1) continue;
    for (const r of body) {
      [...r.cells].forEach((c, i) => { if (labels[i]) c.dataset.label = labels[i]; });
    }
    head.classList.add('byte-head');
    table.classList.add('byte-stack');
  }
});
</script>
"""
_DOCTYPE = re.compile(rb"^[\s\xef\xbb\xbf]*<!doctype[^>]*>", re.IGNORECASE)


def for_viewer(page: bytes) -> bytes:
    """The page with READER first, right after a doctype if any (before it means quirks mode)."""
    match = _DOCTYPE.match(page)
    at = match.end() if match else 0
    return page[:at] + READER + page[at:]


def _store(store: DocumentStorePort | None) -> DocumentStorePort:
    if store is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Documentos não configurados"
        )
    return store


def _http(exc: DocumentError) -> HTTPException:
    if isinstance(exc, DocumentNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="Documento não encontrado")
    if isinstance(exc, DocumentBusyError):
        return HTTPException(status.HTTP_409_CONFLICT, detail="Documento em escrita")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, detail="Documentos indisponíveis")


@router.get("/documents", response_model=DocumentsSchema)
async def list_documents(store: Store) -> DocumentsSchema:
    try:
        docs = await _store(store).all()
    except DocumentError as exc:
        raise _http(exc) from exc
    return DocumentsSchema(
        documents=[
            DocumentSchema(
                id=d.id,
                title=d.title,
                status=d.status.value,
                created=d.created,
                reason=d.reason,
                has_pdf=d.has_pdf,
            )
            for d in docs
        ]
    )


async def _file(
    store: DocumentStorePort | None, doc_id: str, name: Literal["index.html", "documento.pdf"]
) -> bytes:
    try:
        return await _store(store).file(doc_id, name)
    except DocumentError as exc:
        raise _http(exc) from exc


@router.get("/documents/{doc_id}/html")
async def document_html(doc_id: DocId, store: Store) -> Response:
    body = await _file(store, doc_id, "index.html")
    return Response(for_viewer(body), media_type="text/html; charset=utf-8", headers=HEADERS)


@router.get("/documents/{doc_id}/pdf")
async def document_pdf(doc_id: DocId, store: Store) -> Response:
    body = await _file(store, doc_id, "documento.pdf")
    return Response(body, media_type="application/pdf", headers=HEADERS)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: DocId, store: Store) -> None:
    try:
        await _store(store).delete(doc_id)
    except DocumentError as exc:
        raise _http(exc) from exc
