import os

import requests
import streamlit as st

DEFAULT_BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
ALLOWED_TYPES = ["mp3", "wav", "m4a", "ogg", "flac", "aac", "mpeg", "json", "txt"]

st.set_page_config(page_title="GuruVaani — File Upload", layout="centered")
st.title("GuruVaani")
st.caption("Upload an audio recording or transcript file to the FastAPI backend.")

with st.sidebar:
    st.header("Backend Settings")
    backend_url = st.text_input("FastAPI URL", value=DEFAULT_BACKEND_URL).rstrip("/")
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
    size_kb = uploaded_file.size / 1024
    st.write(f"**Selected:** `{uploaded_file.name}` ({size_kb:.1f} KB)")

    if st.button("Upload File", type="primary"):
        with st.spinner("Uploading to backend..."):
            try:
                files = {
                    "file": (
                        uploaded_file.name,
                        uploaded_file.getvalue(),
                        uploaded_file.type or "application/octet-stream",
                    )
                }
                response = requests.post(
                    f"{backend_url}/api/v1/upload",
                    files=files,
                    timeout=120,
                )
            except requests.RequestException as exc:
                st.error(f"Failed to reach backend at `{backend_url}`: {exc}")
            else:
                if response.ok:
                    st.success("File uploaded successfully!")
                    st.json(response.json())
                else:
                    try:
                        detail = response.json().get("detail", response.text)
                    except ValueError:
                        detail = response.text
                    st.error(f"Upload failed ({response.status_code}): {detail}")
