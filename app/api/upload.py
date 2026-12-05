"""Document upload routes. The file is processed in memory and not kept."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, SecretStr

from app.agents.graph import MAX_FILE_BYTES, ingest
from app.api.security import require_login
from app.db.models import DocumentStatus
from app.schemas.ledger import DocType

router = APIRouter(prefix="/documents", tags=["documents"], dependencies=[Depends(require_login)])


class UploadResponse(BaseModel):
    document_id: int | None
    status: DocumentStatus
    message: str
    doc_type: DocType | None
    added: int
    skipped: int
    duplicate_file: bool


@router.post("")
def upload(
    file: Annotated[UploadFile, File()],
    password: Annotated[SecretStr | None, Form()] = None,
    doc_type: Annotated[DocType | None, Form()] = None,
) -> UploadResponse:
    content = file.file.read(MAX_FILE_BYTES + 1)
    secret = password.get_secret_value() if password else ""
    return UploadResponse(**asdict(ingest(content, secret, doc_type)))
