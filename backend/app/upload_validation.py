"""Validação do conteúdo real de anexos (assinaturas mágicas, não apenas Content-Type)."""
from __future__ import annotations

DOCUMENT_CONTENT_TYPES = {
    "application/pdf", "image/jpeg", "image/png", "image/webp",
    "text/plain", "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


def validate_upload_content(content: bytes, content_type: str) -> bool:
    if not content or content_type not in DOCUMENT_CONTENT_TYPES:
        return False
    if content_type == "application/pdf":
        return content.startswith(b"%PDF-")
    if content_type == "image/jpeg":
        return content.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    if content_type == "application/msword":
        return content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if content_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        return content.startswith(b"PK\x03\x04")
    if content_type == "text/plain":
        if b"\x00" in content:
            return False
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True
    return False
