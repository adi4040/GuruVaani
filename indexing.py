import asyncio
import os
import sys
import time

from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_postgres import PGEngine, PGVectorStore
from langchain_community.document_loaders import JSONLoader 

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

load_dotenv()

#Creating Vector Store 

CONNECTION_STRING = os.getenv("DATABASE_URL")
pg_engine = PGEngine.from_connection_string(url=CONNECTION_STRING)

embeddings = GoogleGenerativeAIEmbeddings(
    model="gemini-embedding-2",
    output_dimensionality=1536
)

TABLE_NAME = "guruvaani_documents"

store = PGVectorStore.create_sync(
    engine=pg_engine,
    embedding_service=embeddings, 
    table_name=TABLE_NAME, 

    # Map your existing table columns
    id_column="langchain_id",
    content_column="content",
    embedding_column="embedding",

    # Map metadata to individual columns
    metadata_columns=[
        "file",
        "language",
        "start_sec",
        "end_sec"
    ],
)

def metadata_func(record, metadata):
    metadata["start"] = record["start"]
    metadata["end"] = record["end"]
    metadata["file"] = "hi__sthiti_banao(MP3_1.mp3"
    metadata["language"] = "hi"

    return metadata

loader = JSONLoader(
    file_path="./transcripts/hi__sthiti_banao(MP3_1.mp3__mpeg.json",
    jq_schema=".chunks[]",
    content_key="text",
    metadata_func=metadata_func
)

documents = loader.load()

print(len(documents))
# To avoid rate limiting errors, send the documents in batches
BATCH_SIZE = 50

for i in range(0, len(documents), BATCH_SIZE):
    batch_docs = documents[i:i + BATCH_SIZE]

    for doc in batch_docs:
        doc.metadata["start_sec"] = doc.metadata.pop("start")
        doc.metadata["end_sec"] = doc.metadata.pop("end")

    store.add_documents(batch_docs)

    print(f"Processed {i + len(batch_docs)} documents")

    if i + BATCH_SIZE < len(documents):
        time.sleep(35)
    
stored_vectors = store.get(
    include=["embeddings", "documents", "metadatas"]
)

print(stored_vectors)


