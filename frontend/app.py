from collections.abc import Callable
from datetime import datetime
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
JOB_STATUS_BADGES = {
    "PENDING": "🟡",
    "CLAIMED": "🔵",
    "DOWNLOADING": "🔵",
    "TRANSCRIBING": "🟣",
    "TRANSCRIBED": "🟢",
    "FAILED": "🔴",
}
ASSET_STATUS_BADGES = {
    "UPLOADED": "🟡",
    "INGESTED": "🔵",
    "INDEXING": "🟣",
    "INDEXED": "🟢",
    "FAILED": "🔴",
}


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


def _fetch_uploaded_documents(
    backend_url: str,
    status_filter: str | None = None,
    limit: int = 50,
) -> tuple[list[dict], str | None]:
    """Fetch uploaded document ingestion jobs from the backend API."""
    params: dict[str, str | int] = {"limit": limit}
    if status_filter and status_filter != "All":
        params["status"] = status_filter

    try:
        resp = requests.get(f"{backend_url}/api/v1/ingestion-jobs", params=params, timeout=5)
        if not resp.ok:
            return [], f"Failed to load documents ({resp.status_code}): {_extract_error_detail(resp)}"
        return resp.json(), None
    except requests.RequestException as exc:
        return [], f"Backend unreachable: {exc}"


def _fetch_audio_assets(
    backend_url: str,
    limit: int = 200,
) -> tuple[list[dict], str | None]:
    """Fetch audio asset metadata and indexing statuses from the backend API."""
    try:
        resp = requests.get(f"{backend_url}/api/v1/uploads", params={"limit": limit}, timeout=5)
        if not resp.ok:
            return [], f"Failed to load asset statuses ({resp.status_code}): {_extract_error_detail(resp)}"
        return resp.json(), None
    except requests.RequestException as exc:
        return [], f"Backend unreachable: {exc}"


def _trigger_asset_indexing(
    backend_url: str,
    asset_id: str,
) -> tuple[dict | None, str | None]:
    """Trigger indexing for an ingested audio asset via the backend API."""
    try:
        resp = requests.post(
            f"{backend_url}/api/v1/uploads/{asset_id}/index",
            timeout=600,
        )
        if not resp.ok:
            return None, f"Indexing failed ({resp.status_code}): {_extract_error_detail(resp)}"
        return resp.json(), None
    except requests.RequestException as exc:
        return None, f"Backend unreachable: {exc}"


def _format_timestamp(iso_ts: str | None) -> str:
    """Format an ISO timestamp string for display."""
    if not iso_ts:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return iso_ts


def _render_upload_page(backend_url: str, compute_checksum: bool) -> None:
    """Render the file upload UI in the main content area."""
    st.subheader("Upload documents")
    st.caption(
        f"Upload audio or transcript files directly to Supabase S3 "
        f"(multipart automatically used above {MULTIPART_THRESHOLD_MB} MB)."
    )

    uploaded_file = st.file_uploader(
        "Choose an audio or transcript file",
        type=ALLOWED_TYPES,
    )

    if uploaded_file is None:
        return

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
    language = st.selectbox("Audio Language", options=["hi", "en", "gu", "mr", "sa"], index=0)

    if not st.button("Upload File", type="primary"):
        return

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
                "language": language,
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


def _can_index_document(doc: dict, asset: dict | None) -> bool:
    """Return True when a transcribed document has an indexable linked audio asset."""
    if not asset:
        return False
    job_status = (doc.get("status") or "").upper()
    asset_status = (asset.get("status") or "").upper()
    return job_status == "TRANSCRIBED" and asset_status not in {"INDEXING", "INDEXED"}


def _render_uploaded_documents_page(backend_url: str) -> None:
    """Render the uploaded documents list, ingestion/indexing statuses, and Index trigger."""
    st.subheader("Documents Uploaded")

    feedback = st.session_state.pop("index_feedback", None)
    if feedback:
        level, msg = feedback
        if level == "success":
            st.success(msg)
        else:
            st.error(msg)

    col_filter, col_btn = st.columns([4, 1])
    with col_filter:
        selected_status = st.selectbox(
            "Filter by ingestion status",
            options=["All", *JOB_STATUS_BADGES.keys()],
            index=0,
        )
    with col_btn:
        st.write("")
        st.write("")
        st.button("Refresh", key="refresh_uploaded_docs", use_container_width=True)

    docs, err = _fetch_uploaded_documents(backend_url, status_filter=selected_status)
    if err:
        st.warning(err)
        return

    assets, assets_err = _fetch_audio_assets(backend_url)
    if assets_err:
        st.caption(f"Asset indexing status unavailable: {assets_err}")
    assets_by_location = {
        (asset.get("bucket_name"), asset.get("object_key")): asset
        for asset in assets
    }

    if not docs:
        st.info("No uploaded documents found.")
        return

    st.caption(f"Showing {len(docs)} document(s)")
    for doc in docs:
        status_val = doc.get("status", "UNKNOWN")
        badge = JOB_STATUS_BADGES.get(status_val, "⚪")
        asset = assets_by_location.get((doc.get("bucket_name"), doc.get("storage_path")))
        asset_status = asset.get("status") if asset else None
        asset_suffix = f" | Asset: {asset_status}" if asset_status else ""
        title = f"{badge} {doc.get('file_name', 'Unnamed')} — {status_val}{asset_suffix}"
        can_index = _can_index_document(doc, asset)
        with st.expander(title, expanded=can_index):
            col1, col2 = st.columns(2)
            with col1:
                st.markdown(f"**Ingestion Status:** `{status_val}`")
                if asset_status:
                    asset_badge = ASSET_STATUS_BADGES.get(asset_status.upper(), "⚪")
                    st.markdown(f"**Asset Status:** {asset_badge} `{asset_status}`")
                st.markdown(f"**Language:** `{doc.get('language', '-')}`")
                st.markdown(f"**Bucket:** `{doc.get('bucket_name', '-')}`")
            with col2:
                st.markdown(f"**Uploaded:** {_format_timestamp(doc.get('created_at'))}")
                st.markdown(f"**Updated:** {_format_timestamp(doc.get('updated_at'))}")
                st.markdown(f"**Job ID:** `{doc.get('id', '-')}`")
                if asset:
                    st.markdown(f"**Asset ID:** `{asset.get('id', '-')}`")
            st.markdown(f"**Storage Path:** `{doc.get('storage_path', '-')}`")
            if doc.get("error_message"):
                st.error(doc["error_message"])

            if can_index and asset:
                if st.button("Index", key=f"index_{asset['id']}", type="primary"):
                    with st.spinner(f"Indexing {doc.get('file_name', 'document')}..."):
                        updated_asset, index_err = _trigger_asset_indexing(
                            backend_url,
                            str(asset["id"]),
                        )
                    if index_err:
                        st.session_state["index_feedback"] = ("error", index_err)
                    else:
                        new_status = (updated_asset or {}).get("status", "INDEXED")
                        st.session_state["index_feedback"] = (
                            "success",
                            f"Indexed '{doc.get('file_name', 'document')}' (status: {new_status}).",
                        )
                    st.rerun()


def _format_seconds(seconds: float) -> str:
    """Format seconds as MM:SS (or H:MM:SS for durations >= 1 hour)."""
    total_seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _format_citation_timing(start_sec: float | None, end_sec: float | None) -> str:
    """Format source citation timestamp range and computed clip duration."""
    if start_sec is None and end_sec is None:
        return "-"
    if start_sec is None:
        return f"? - {_format_seconds(float(end_sec))}"
    if end_sec is None:
        return f"{_format_seconds(float(start_sec))} - ?"
    start_val = float(start_sec)
    end_val = float(end_sec)
    duration = max(0.0, end_val - start_val)
    return f"{_format_seconds(start_val)} - {_format_seconds(end_val)} (duration: {duration:.1f}s)"


def _render_ask_page(backend_url: str) -> None:
    """Render the GuruVaani RAG question-answering page."""
    st.subheader("Ask GuruVaani")
    question = st.text_area("Your question", placeholder="What is Swamiji talking about?")

    if not st.button("Ask", type="primary"):
        return
    if not question.strip():
        st.warning("Enter a question.")
        return

    payload = {
        "question": question.strip(),
    }

    try:
        resp = requests.post(
            f"{backend_url}/api/v1/rag/query",
            json=payload,
            timeout=120,
        )
        if not resp.ok:
            st.error(f"Query failed ({resp.status_code}): {_extract_error_detail(resp)}")
            return
        data = resp.json()
        sources = data.get("sources") or []
        if not sources:
            st.info(data.get("answer") or "IDK")
            return

        st.caption(f"Found {len(sources)} source reference(s)")
        for idx, source in enumerate(sources, start=1):
            with st.container(border=True):
                st.markdown(f"**Source {idx}**")
                st.markdown(source.get("summary", ""))
                timing = _format_citation_timing(
                    source.get("start_sec"),
                    source.get("end_sec"),
                )
                st.caption(
                    f"Citation: {source.get('file') or '-'} | "
                    f"{source.get('language') or '-'} | "
                    f"{timing}"
                )
    except requests.RequestException as exc:
        st.error(f"Backend unreachable: {exc}")


def main() -> None:
    """Render the GuruVaani Streamlit application."""
    st.set_page_config(page_title="GuruVaani", layout="centered")
    st.title("GuruVaani")

    if "active_page" not in st.session_state:
        st.session_state["active_page"] = "upload"

    with st.sidebar:
        st.header("Navigation")
        if st.button(
            "Upload documents",
            type="primary" if st.session_state["active_page"] == "upload" else "secondary",
            use_container_width=True,
        ):
            if st.session_state["active_page"] != "upload":
                st.session_state["active_page"] = "upload"
                st.rerun()

        if st.button(
            "Documents Uploaded",
            type="primary" if st.session_state["active_page"] == "documents" else "secondary",
            use_container_width=True,
        ):
            if st.session_state["active_page"] != "documents":
                st.session_state["active_page"] = "documents"
                st.rerun()

        if st.button(
            "Ask GuruVaani",
            type="primary" if st.session_state["active_page"] == "ask" else "secondary",
            use_container_width=True,
        ):
            if st.session_state["active_page"] != "ask":
                st.session_state["active_page"] = "ask"
                st.rerun()

        st.divider()
        st.header("Backend Settings")
        backend_url = st.text_input("FastAPI URL", value=DEFAULT_BACKEND_URL).rstrip("/")
        compute_checksum = st.checkbox("Compute SHA-256 checksum", value=True)
        if st.button("Check Backend Health", use_container_width=True):
            try:
                health_resp = requests.get(f"{backend_url}/health", timeout=5)
                health_resp.raise_for_status()
                st.success(f"Connected: {health_resp.json()}")
            except requests.RequestException as exc:
                st.error(f"Backend unreachable: {exc}")

    if st.session_state["active_page"] == "ask":
        _render_ask_page(backend_url)
    elif st.session_state["active_page"] == "documents":
        _render_uploaded_documents_page(backend_url)
    else:
        _render_upload_page(backend_url, compute_checksum)


if __name__ == "__main__":
    main()
