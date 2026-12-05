from __future__ import annotations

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
    return Response(body, media_type="text/html; charset=utf-8", headers=HEADERS)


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
