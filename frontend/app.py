from collections.abc import Callable
import hashlib
import logging
import os
from typing import BinaryIO

import requests
import streamlit as st

logger = logging.getLogger(__name__)

DEFAULT_BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
ALLOWED_TYPES = ["mp3", "wav", "m4a", "ogg", "flac", "aac", "mpeg", "json", "txt"]
HASH_CHUNK_BYTES = 1024 * 1024
MULTIPART_THRESHOLD_MB = 25


class ProgressFileReader:
    """File-like wrapper that reports read progress while preserving Content-Length."""

    def __init__(
        self,
        stream: BinaryIO,
        total_size: int,
        on_progress: Callable[[int, int], None],
    ) -> None:
        self._stream = stream
        self._total_size = total_size
        self._bytes_read = 0
        self._on_progress = on_progress
        self._stream.seek(0)

    def __len__(self) -> int:
        return self._total_size

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        if chunk:
            self._bytes_read += len(chunk)
            self._on_progress(self._bytes_read, self._total_size)
        return chunk


def _compute_sha256(stream: BinaryIO) -> str:
    """Compute SHA-256 hex digest in chunks without loading the whole file."""
    stream.seek(0)
    digest = hashlib.sha256()
    while chunk := stream.read(HASH_CHUNK_BYTES):
        digest.update(chunk)
    stream.seek(0)
    return digest.hexdigest()


def _extract_error_detail(response: requests.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text


def _abort_upload(backend_url: str, asset_id: str, upload_id: str | None, reason: str) -> None:
    upload_mode = "multipart" if upload_id else "direct"
    logger.warning(
        "Aborting %s upload (asset_id=%s): %s",
        upload_mode,
        asset_id,
        reason,
    )
    try:
        requests.post(
            f"{backend_url}/api/v1/uploads/{asset_id}/abort",
            json={"upload_id": upload_id, "reason": reason},
            timeout=15,
        )
    except requests.RequestException as exc:
        logger.warning("Failed to notify backend of %s upload abort (asset_id=%s): %s", upload_mode, asset_id, exc)


def _upload_direct(
    uploaded_file: BinaryIO,
    total_size: int,
    content_type: str,
    presigned_url: str,
    progress_bar,
    status_text,
) -> None:
    """Stream a <= 25 MB file directly to S3 via its pre-signed PUT URL."""

    def on_progress(sent: int, total: int) -> None:
        progress_bar.progress(min(sent / total, 1.0))
        status_text.text(
            f"Direct upload: {sent / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB"
        )

    reader = ProgressFileReader(uploaded_file, total_size, on_progress)
    put_resp = requests.put(
        presigned_url,
        data=reader,
        headers={
            "Content-Type": content_type,
            "Content-Length": str(total_size),
        },
        timeout=300,
    )
    if not put_resp.ok:
        logger.warning("S3 direct upload failed (%s): %s", put_resp.status_code, put_resp.text)
        raise RuntimeError(f"S3 direct upload failed ({put_resp.status_code}): {put_resp.text}")


def _upload_multipart(
    uploaded_file: BinaryIO,
    total_size: int,
    part_size_bytes: int,
    parts: list[dict],
    progress_bar,
    status_text,
) -> list[dict]:
    """Upload a > 25 MB file part-by-part to S3 pre-signed URLs."""
    uploaded_file.seek(0)
    completed_parts: list[dict] = []
    uploaded_bytes = 0
    total_parts = len(parts)

    for part in parts:
        part_number = part["part_number"]
        chunk = uploaded_file.read(part_size_bytes)
        if not chunk:
            raise RuntimeError(f"Unexpected end of file before part {part_number}.")

        part_resp = requests.put(part["presigned_url"], data=chunk, timeout=300)
        if not part_resp.ok:
            raise RuntimeError(
                f"Part {part_number}/{total_parts} failed ({part_resp.status_code}): {part_resp.text}"
            )

        etag = part_resp.headers.get("ETag")
        if not etag:
            raise RuntimeError(f"Missing ETag header for uploaded part {part_number}.")

        completed_parts.append({"part_number": part_number, "etag": etag})
        uploaded_bytes += len(chunk)
        progress_bar.progress(min(uploaded_bytes / total_size, 1.0))
        status_text.text(
            f"Multipart upload: {uploaded_bytes / (1024 * 1024):.1f} / "
            f"{total_size / (1024 * 1024):.1f} MB — Part {part_number} / {total_parts}"
        )

    return completed_parts


def main() -> None:
    """Render the Streamlit file upload UI."""
    st.set_page_config(page_title="GuruVaani — File Upload", layout="centered")
    st.title("GuruVaani")
    st.caption(
        f"Upload audio or transcript files directly to Supabase S3 "
        f"(multipart automatically used above {MULTIPART_THRESHOLD_MB} MB)."
    )

    with st.sidebar:
        st.header("Backend Settings")
        backend_url = st.text_input("FastAPI URL", value=DEFAULT_BACKEND_URL).rstrip("/")
        compute_checksum = st.checkbox("Compute SHA-256 checksum", value=True)
        if st.button("Check Backend Health"):
            try:
                health_resp = requests.get(f"{backend_url}/health", timeout=5)
                health_resp.raise_for_status()
                st.success(f"Connected: {health_resp.json()}")
            except requests.RequestException as exc:
                st.error(f"Backend unreachable: {exc}")

    uploaded_file = st.file_uploader(
        "Choose an audio or transcript file",
        type=ALLOWED_TYPES,
    )

    if uploaded_file is not None:
        total_size = uploaded_file.size
        size_mb = total_size / (1024 * 1024)
        strategy_label = (
            f"Multipart (> {MULTIPART_THRESHOLD_MB} MB)"
            if size_mb > MULTIPART_THRESHOLD_MB
            else f"Direct (≤ {MULTIPART_THRESHOLD_MB} MB)"
        )
        st.write(
            f"**Selected:** `{uploaded_file.name}` ({size_mb:.2f} MB) — **Mode:** {strategy_label}"
        )

        if st.button("Upload File", type="primary"):
            content_type = uploaded_file.type or "application/octet-stream"
            checksum = _compute_sha256(uploaded_file) if compute_checksum else None

            progress_bar = st.progress(0.0)
            status_text = st.empty()
            status_text.text("Initiating upload...")

            asset_id: str | None = None
            upload_id: str | None = None

            try:
                init_resp = requests.post(
                    f"{backend_url}/api/v1/uploads/initiate",
                    json={
                        "filename": uploaded_file.name,
                        "content_type": content_type,
                        "expected_size_bytes": total_size,
                        "checksum": checksum,
                    },
                    timeout=30,
                )
                if not init_resp.ok:
                    st.error(
                        f"Initiate failed ({init_resp.status_code}): "
                        f"{_extract_error_detail(init_resp)}"
                    )
                    st.stop()

                init_data = init_resp.json()
                asset_id = init_data["asset_id"]
                upload_id = init_data.get("upload_id")
                strategy = init_data["strategy"]

                completed_parts: list[dict] = []
                if strategy == "multipart":
                    completed_parts = _upload_multipart(
                        uploaded_file=uploaded_file,
                        total_size=total_size,
                        part_size_bytes=init_data["part_size_bytes"],
                        parts=init_data["parts"],
                        progress_bar=progress_bar,
                        status_text=status_text,
                    )
                else:
                    _upload_direct(
                        uploaded_file=uploaded_file,
                        total_size=total_size,
                        content_type=content_type,
                        presigned_url=init_data["presigned_url"],
                        progress_bar=progress_bar,
                        status_text=status_text,
                    )

                status_text.text("Finalizing and verifying upload...")
                complete_resp = requests.post(
                    f"{backend_url}/api/v1/uploads/{asset_id}/complete",
                    json={
                        "upload_id": upload_id,
                        "parts": completed_parts,
                        "checksum": checksum,
                    },
                    timeout=60,
                )
                if not complete_resp.ok:
                    st.error(
                        f"Completion failed ({complete_resp.status_code}): "
                        f"{_extract_error_detail(complete_resp)}"
                    )
                    st.stop()

                progress_bar.progress(1.0)
                status_text.text("Upload verified and saved.")
                st.success("File uploaded successfully!")
                st.json(complete_resp.json())

            except Exception as exc:
                if asset_id:
                    _abort_upload(backend_url, asset_id, upload_id, str(exc))
                logger.warning("Upload failed (asset_id=%s): %s", asset_id, exc)
                st.error(f"Upload failed: {exc}")


if __name__ == "__main__":
    main()
