"""Armazenamento privado de anexos: local ou S3-compatível com assinatura SigV4 e URLs temporários."""
from __future__ import annotations

import hashlib
import hmac
import os
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import httpx

from .config import STORAGE_DIR

MAX_PRESIGN_SECONDS = 900  # 15 minutos


class StorageBackend(ABC):
    name: str

    @abstractmethod
    def put(self, sha256: str, content: bytes, content_type: str) -> str: ...

    @abstractmethod
    def get(self, key: str) -> bytes: ...

    @abstractmethod
    def presigned_url(self, key: str, expires_seconds: int = 300) -> str | None: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    def retention_policy_xml(self, days: int = 3650, prefix: str = "documents/") -> str:
        return f"""<LifecycleConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
  <Rule>
    <ID>isp-rh-retencao-documental</ID>
    <Status>Enabled</Status>
    <Filter><Prefix>{prefix}</Prefix></Filter>
    <Expiration><Days>{days}</Days></Expiration>
    <NoncurrentVersionExpiration><NoncurrentDays>90</NoncurrentDays></NoncurrentVersionExpiration>
  </Rule>
</LifecycleConfiguration>"""


class LocalPrivateStorage(StorageBackend):
    """Ficheiros em directório privado; o acesso passa sempre pela API com permissões."""

    name = "local-private"

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else STORAGE_DIR
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = Path(key).name
        if safe != key or not safe:
            raise ValueError("Chave de armazenamento inválida")
        return self.root / safe

    def put(self, sha256: str, content: bytes, content_type: str) -> str:
        key = sha256
        self._path(key).write_bytes(content)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def presigned_url(self, key: str, expires_seconds: int = 300) -> str | None:
        # Sem URL pública: download sempre autenticado via /api/documents/{asset_id}
        return None

    def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            p.unlink()


def _sigv4_key(secret: str, datestamp: str, region: str, service: str = "s3") -> bytes:
    k_date = hmac.new(("AWS4" + secret).encode(), datestamp.encode(), hashlib.sha256).digest()
    k_region = hmac.new(k_date, region.encode(), hashlib.sha256).digest()
    k_service = hmac.new(k_region, service.encode(), hashlib.sha256).digest()
    return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()


class S3PrivateStorage(StorageBackend):
    """Cliente S3 mínimo (SigV4) com acesso privado, SHA-256 e URL temporária."""

    name = "s3-compatible"

    def __init__(self, endpoint: str, bucket: str, region: str, access_key: str, secret_key: str,
                 prefix: str = "documents"):
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self.region = region
        self.access_key = access_key
        self.secret_key = secret_key
        self.prefix = prefix.strip("/")
        self.parsed = urlparse(endpoint)
        self.host = self.parsed.netloc

    def _key(self, sha256: str) -> str:
        return f"{self.prefix}/{sha256}" if self.prefix else sha256

    def _url(self, key: str) -> str:
        return f"{self.endpoint}/{quote(self.bucket, safe='')}/{quote(key, safe='/')}"

    def _canonical_uri(self, key: str) -> str:
        return f"/{quote(self.bucket, safe='')}/{quote(key, safe='/')}"

    def _signed_headers(self, method: str, key: str, payload_hash: str,
                        amz_date: str | None = None) -> dict[str, str]:
        """Cabeçalhos SigV4 S3 com host, x-amz-content-sha256 e x-amz-date assinados."""
        amz_date = amz_date or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        canonical_headers = (
            f"host:{self.host}\n"
            f"x-amz-content-sha256:{payload_hash}\n"
            f"x-amz-date:{amz_date}\n"
        )
        signed_headers = "host;x-amz-content-sha256;x-amz-date"
        canonical_request = "\n".join([
            method, self._canonical_uri(key), "", canonical_headers,
            signed_headers, payload_hash,
        ])
        scope = f"{amz_date[:8]}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256", amz_date, scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ])
        signature = hmac.new(
            _sigv4_key(self.secret_key, amz_date[:8], self.region),
            string_to_sign.encode(), hashlib.sha256,
        ).hexdigest()
        return {
            "Authorization": (
                f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            ),
            "X-Amz-Date": amz_date,
            "X-Amz-Content-Sha256": payload_hash,
        }

    def put(self, sha256: str, content: bytes, content_type: str) -> str:
        key = self._key(sha256)
        payload_hash = hashlib.sha256(content).hexdigest()
        headers = self._signed_headers("PUT", key, payload_hash)
        headers["Content-Type"] = content_type
        r = httpx.put(self._url(key), content=content, headers=headers, timeout=30)
        r.raise_for_status()
        return key

    def get(self, key: str) -> bytes:
        empty_hash = hashlib.sha256(b"").hexdigest()
        headers = self._signed_headers("GET", key, empty_hash)
        r = httpx.get(self._url(key), headers=headers, timeout=30)
        r.raise_for_status()
        return r.content

    def presigned_url(self, key: str, expires_seconds: int = 300) -> str | None:
        ttl = min(max(int(expires_seconds), 30), MAX_PRESIGN_SECONDS)
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        scope = f"{amz_date[:8]}/{self.region}/s3/aws4_request"
        query = urlencode({
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{self.access_key}/{scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(ttl),
            "X-Amz-SignedHeaders": "host",
        })
        canonical_req = "\n".join([
            "GET", self._canonical_uri(key), query, f"host:{self.host}\n",
            "host", "UNSIGNED-PAYLOAD",
        ])
        sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                         hashlib.sha256(canonical_req.encode()).hexdigest()])
        sig = hmac.new(_sigv4_key(self.secret_key, amz_date[:8], self.region), sts.encode(), hashlib.sha256).hexdigest()
        return f"{self._url(key)}?{query}&X-Amz-Signature={sig}"

    def delete(self, key: str) -> None:
        headers = self._signed_headers("DELETE", key, hashlib.sha256(b"").hexdigest())
        r = httpx.delete(self._url(key), headers=headers, timeout=30)
        r.raise_for_status()


def get_storage(default_root: Path | None = None) -> StorageBackend:
    backend = os.environ.get("ISP_RH_STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        required = ["ISP_RH_S3_ENDPOINT", "ISP_RH_S3_BUCKET", "ISP_RH_S3_REGION",
                    "ISP_RH_S3_ACCESS_KEY_ID", "ISP_RH_S3_SECRET_ACCESS_KEY"]
        missing = [k for k in required if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"Configuração S3 incompleta: {', '.join(missing)}")
        return S3PrivateStorage(
            os.environ["ISP_RH_S3_ENDPOINT"], os.environ["ISP_RH_S3_BUCKET"],
            os.environ["ISP_RH_S3_REGION"], os.environ["ISP_RH_S3_ACCESS_KEY_ID"],
            os.environ["ISP_RH_S3_SECRET_ACCESS_KEY"],
            os.environ.get("ISP_RH_S3_PREFIX", "documents"),
        )
    return LocalPrivateStorage(default_root)
