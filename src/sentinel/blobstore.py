"""Minimal blob storage interface, with an Azure implementation and an
in-memory one for tests."""

from __future__ import annotations

from typing import Protocol


class BlobStore(Protocol):
    def read(self, name: str) -> str | None: ...

    def write(self, name: str, text: str, content_type: str = "text/plain; charset=utf-8") -> None: ...

    def list(self, prefix: str = "") -> list[tuple[str, int]]: ...

    def delete(self, name: str) -> bool: ...


class InMemoryBlobStore:
    def __init__(self) -> None:
        self.blobs: dict[str, str] = {}

    def read(self, name: str) -> str | None:
        return self.blobs.get(name)

    def write(self, name: str, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        self.blobs[name] = text

    def list(self, prefix: str = "") -> list[tuple[str, int]]:
        return sorted(
            (name, len(text.encode("utf-8")))
            for name, text in self.blobs.items()
            if name.startswith(prefix)
        )

    def delete(self, name: str) -> bool:
        return self.blobs.pop(name, None) is not None


class AzureBlobStore:
    """One container, accessed with an Entra ID credential (no account key)."""

    def __init__(self, account_url: str, container: str, credential) -> None:
        from azure.storage.blob import ContainerClient

        self._container = ContainerClient(account_url, container, credential=credential)

    def read(self, name: str) -> str | None:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self._container.download_blob(name).readall().decode("utf-8")
        except ResourceNotFoundError:
            return None

    def write(self, name: str, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        from azure.storage.blob import ContentSettings

        self._container.upload_blob(
            name,
            text.encode("utf-8"),
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )

    def list(self, prefix: str = "") -> list[tuple[str, int]]:
        return sorted(
            (blob.name, blob.size or 0)
            for blob in self._container.list_blobs(name_starts_with=prefix or None)
        )

    def delete(self, name: str) -> bool:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            self._container.delete_blob(name)
            return True
        except ResourceNotFoundError:
            return False
