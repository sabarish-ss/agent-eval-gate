import os


def build_gemini_llm(model: str, max_output_tokens: int | None = None):
    """Returns a LangChain Gemini chat model for either GCP Vertex AI or Gemini API.

    Set USE_VERTEX_AI=1 (or GOOGLE_CLOUD_PROJECT) to route calls through GCP Vertex AI.
    Otherwise uses GOOGLE_API_KEY via langchain-google-genai.
    """
    use_vertex = os.getenv("USE_VERTEX_AI") == "1" or bool(os.getenv("GOOGLE_CLOUD_PROJECT"))
    kwargs = {"model": model, "temperature": 0}
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = max_output_tokens

    if use_vertex:
        from langchain_google_vertexai import ChatVertexAI

        return ChatVertexAI(
            project=os.getenv("GOOGLE_CLOUD_PROJECT"),
            location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
            **kwargs,
        )

    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(**kwargs)
