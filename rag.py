from langchain_core.output_parsers import StrOutputParser, format_instructions, PydanticOutputParser 
from langchain_core.prompts import PromptTemplate 
from langchain_core.vectorstores import VectorStoreRetriever 
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings 
from langchain_postgres import PGVectorStore, PGEngine 
from langchain_core.runnables import RunnableParallel, RunnableLambda, RunnablePassthrough
from pydantic import BaseModel, Field 
import asyncio
import sys
from dotenv import load_dotenv 
import os 
from typing import Literal

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

load_dotenv()

CONNECTION_STRING = os.getenv("DATABASE_URL")

pg_engine =  PGEngine.from_connection_string(url=CONNECTION_STRING)

embeddings = GoogleGenerativeAIEmbeddings(
    model="gemini-embedding-2",
    output_dimensionality=1536
)


store = PGVectorStore.create_sync(
    engine=pg_engine,
    embedding_service=embeddings,
    table_name="guruvaani_documents",
    id_column="langchain_id",
    content_column="content",
    embedding_column="embedding",
    metadata_columns=[
        "file",
        "language",
        "start_sec",
        "end_sec"
    ]
) 

parser = StrOutputParser() 

retriever = VectorStoreRetriever(
    vectorstore=store,
    search_kwargs={'k':3}
)

#Unpacked metadata, and added temporary doc_id into it 
def metadata_extraction(retriever_response): 
    metadata = [{'doc_id':i,**meta.metadata} for i,meta in enumerate(retriever_response, start=1)]  
    return metadata
    

#We'll assign temporary IDs to the chunks in response 
def assign_ids(retriever_response): 

    context = []
    for idx, doc in enumerate(retriever_response, start=1): 
        context.append({
            "doc_id":idx, 
            "content":doc.page_content, 
            "metadata":doc.metadata
        })
    
    return context 



class Summary(BaseModel): 
    doc_id : int | None = Field(description="Integer id assigned to a chunk") 
    summary : str | Literal['IDK'] = Field(description="Short summary of the provided context in a particular chunk") 
    start_sec: float | None = None
    end_sec: float | None = None


prompt = PromptTemplate(
    template="""
    You are a helpful AI assistant. 
    This is the context provided: {context}, create a summary of the content provided in the context based on the query: {query}. 
    Always start with "Swamiji says .." only when the answer is not 'I don't know'
    Do not invent anything new. If you don't know the answer, just say 'I don't know' 
    """, 
    input_variables=['context','query']
)


#Generation 
model = ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite") 
structured_model = model.with_structured_output(Summary)

# chain = prompt | structured_model 
# response = chain.invoke({'context':context, 'query':query})


#We have to somehow map the id,metadata (extracted earlier) with the response (doc_id, summary) 
def mapping_meta_with_llmresponse(data): 

    response = data['response'] 
    metadata = data['metadata']

    matched_metadata = next(
    (meta for meta in metadata if meta["doc_id"] == response.doc_id),
    None
    )
    if matched_metadata:
        response.start_sec = matched_metadata["start_sec"]
        response.end_sec = matched_metadata["end_sec"]

    return response



retrieval_chain = RunnableParallel({
    'docs' : retriever, 
    'query': RunnablePassthrough()
})

processing_chain = RunnableParallel({
    'context': RunnableLambda(lambda x: assign_ids(x['docs'])), 
    'metadata': RunnableLambda(lambda x: metadata_extraction(x['docs'])), 
    'query' : RunnableLambda(lambda x: x['query'])
})

#We just need context and query to be sent to LLM, not the metadata 
generation_chain = RunnableLambda(
    lambda x: {
        'context' : x['context'],
        'query':x['query']
    }
) | prompt | structured_model 


#The generated response will be stored under the key "response" 
#Processing chain's output goes as input to generation_chain 
final_chain = retrieval_chain | processing_chain | RunnablePassthrough.assign(response=generation_chain)

#Finally, mapping metadata with generated response
final_chain = final_chain | RunnableLambda(mapping_meta_with_llmresponse)


query = "What is swamji talking about gurukrupa medium ?" 

response = final_chain.invoke(query) 
print(response) 


