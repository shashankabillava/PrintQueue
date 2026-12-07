from abc import ABC, abstractmethod
from pathlib import Path
from urllib.parse import quote
import uuid

import httpx

from app.config import settings


class StorageBackend(ABC):
    """Abstract storage interface for uploaded PDF documents."""

    @abstractmethod
    def save_bytes(self, data: bytes, original_filename: str) -> str:
        """Store file bytes and return a unique storage key."""

    @abstractmethod
    def read_bytes(self, storage_key: str) -> bytes:
        """Retrieve stored file bytes by storage key."""

    @abstractmethod
    def delete(self, storage_key: str) -> None:
        """Delete stored file by storage key."""


class LocalStorageBackend(StorageBackend):
    """Stores PDF files inside a local directory with randomized UUID keys."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, storage_key: str) -> Path:
        # Prevent directory traversal regardless of caller input
        clean_name = Path(storage_key).name
        target = (self.base_dir / clean_name).resolve()
        if target.parent != self.base_dir:
            raise ValueError("Invalid storage key path")
        return target

    def save_bytes(self, data: bytes, original_filename: str) -> str:
        ext = Path(original_filename).suffix.lower() or ".pdf"
        if ext != ".pdf":
            ext = ".pdf"
        key = f"{uuid.uuid4().hex}{ext}"
        target = self._safe_path(key)
        target.write_bytes(data)
        return key

    def read_bytes(self, storage_key: str) -> bytes:
        target = self._safe_path(storage_key)
        if not target.exists():
            raise FileNotFoundError(f"Stored document not found: {storage_key}")
        return target.read_bytes()

    def delete(self, storage_key: str) -> None:
        target = self._safe_path(storage_key)
        if target.exists():
            target.unlink()


class FirebaseStorageBackend(StorageBackend):
    """Production Firebase Storage backend (requires firebase-admin & credentials)."""

    def __init__(self, credentials_path: str, bucket_name: str) -> None:
        try:
            import firebase_admin
            from firebase_admin import credentials, storage
        except ImportError as exc:
            raise RuntimeError(
                "firebase-admin is required when STORAGE_BACKEND=firebase. "
                "Install it with: pip install firebase-admin"
            ) from exc

        if not firebase_admin._apps:
            cred = credentials.Certificate(credentials_path)
            firebase_admin.initialize_app(cred, {"storageBucket": bucket_name})
        self._bucket = storage.bucket(bucket_name)

    def save_bytes(self, data: bytes, original_filename: str) -> str:
        key = f"documents/{uuid.uuid4().hex}.pdf"
        blob = self._bucket.blob(key)
        blob.upload_from_string(data, content_type="application/pdf")
        return key

    def read_bytes(self, storage_key: str) -> bytes:
        blob = self._bucket.blob(storage_key)
        if not blob.exists():
            raise FileNotFoundError(f"Firebase object not found: {storage_key}")
        return blob.download_as_bytes()

    def delete(self, storage_key: str) -> None:
        blob = self._bucket.blob(storage_key)
        if blob.exists():
            blob.delete()


class SupabaseStorageBackend(StorageBackend):
    """Production Supabase Storage backend using the Storage REST API."""

    def __init__(self, supabase_url: str, supabase_key: str, bucket_name: str) -> None:
        self.base_url = supabase_url.rstrip("/")
        self.bucket_name = bucket_name.strip()
        self._headers = {
            "apikey": supabase_key.strip(),
            "Authorization": f"Bearer {supabase_key.strip()}",
        }

    def _object_url(self, storage_key: str, authenticated: bool = False) -> str:
        encoded_bucket = quote(self.bucket_name, safe="")
        encoded_key = quote(storage_key.lstrip("/"), safe="/")
        prefix = "object/authenticated" if authenticated else "object"
        return f"{self.base_url}/storage/v1/{prefix}/{encoded_bucket}/{encoded_key}"

    def save_bytes(self, data: bytes, original_filename: str) -> str:
        key = f"documents/{uuid.uuid4().hex}.pdf"
        headers = {
            **self._headers,
            "Content-Type": "application/pdf",
            "x-upsert": "true",
        }
        with httpx.Client(timeout=60.0) as client:
            response = client.post(self._object_url(key), headers=headers, content=data)
        if response.status_code >= 400:
            raise RuntimeError(
                f"Supabase Storage upload failed ({response.status_code}): {response.text}"
            )
        return key

    def read_bytes(self, storage_key: str) -> bytes:
        with httpx.Client(timeout=60.0) as client:
            response = client.get(
                self._object_url(storage_key, authenticated=True),
                headers=self._headers,
            )
        if response.status_code == 404 or (
            response.status_code == 400 and "not found" in response.text.lower()
        ):
            raise FileNotFoundError(f"Supabase object not found: {storage_key}")
        if response.status_code >= 400:
            raise RuntimeError(
                f"Supabase Storage download failed ({response.status_code}): {response.text}"
            )
        return response.content

    def delete(self, storage_key: str) -> None:
        with httpx.Client(timeout=30.0) as client:
            response = client.delete(self._object_url(storage_key), headers=self._headers)
        if response.status_code in (200, 204, 404):
            return
        if response.status_code == 400 and "not found" in response.text.lower():
            return
        raise RuntimeError(
            f"Supabase Storage delete failed ({response.status_code}): {response.text}"
        )


def get_storage_backend() -> StorageBackend:
    """Return configured storage backend instance."""
    backend = settings.STORAGE_BACKEND.strip().lower()
    if backend == "firebase":
        if not settings.FIREBASE_CREDENTIALS_PATH or not settings.FIREBASE_STORAGE_BUCKET:
            raise RuntimeError(
                "FIREBASE_CREDENTIALS_PATH and FIREBASE_STORAGE_BUCKET must be configured "
                "for Firebase Storage."
            )
        return FirebaseStorageBackend(
            credentials_path=settings.FIREBASE_CREDENTIALS_PATH,
            bucket_name=settings.FIREBASE_STORAGE_BUCKET,
        )
    if backend == "supabase":
        if not settings.SUPABASE_URL or not settings.SUPABASE_KEY or not settings.SUPABASE_BUCKET:
            raise RuntimeError(
                "SUPABASE_URL, SUPABASE_KEY, and SUPABASE_BUCKET must be configured "
                "for Supabase Storage."
            )
        return SupabaseStorageBackend(
            supabase_url=settings.SUPABASE_URL,
            supabase_key=settings.SUPABASE_KEY,
            bucket_name=settings.SUPABASE_BUCKET,
        )
    return LocalStorageBackend(settings.LOCAL_UPLOAD_DIR)
