from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.config import get_settings


# Builds the Gemini embeddings client (documents and queries use matching task types).
def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    s = get_settings()
    return GoogleGenerativeAIEmbeddings(
        model=s.gemini_embedding_model, google_api_key=s.google_api_key
    )
