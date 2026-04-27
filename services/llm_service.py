
from langchain_openai import ChatOpenAI
from utils.config import AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_DEPLOYMENT_NAME


# Format base_url for ChatOpenAI: endpoint should end with /openai/v1/
def _format_azure_base_url(endpoint: str) -> str:
    """Format Azure OpenAI endpoint to include /openai/v1/ path"""
    endpoint = endpoint.rstrip('/')  # Remove trailing slash if present
    if not endpoint.endswith('/openai/v1'):
        endpoint = f"{endpoint}/openai/v1"
    return f"{endpoint}/"

# Create or return a single LangChain ChatOpenAI client instance for Azure OpenAI
def get_langchain_client() -> ChatOpenAI:
    """
    Create a ChatOpenAI LangChain client configured for Azure OpenAI.
    Uses base_url format: https://{resource-name}.openai.azure.com/openai/v1/
    """
    if not AZURE_OPENAI_API_KEY or not AZURE_OPENAI_ENDPOINT or not AZURE_DEPLOYMENT_NAME:
        raise ValueError("Missing Azure OpenAI configuration in environment variables")

    base_url = _format_azure_base_url(AZURE_OPENAI_ENDPOINT)
    
    client = ChatOpenAI(
        model=AZURE_DEPLOYMENT_NAME,
        base_url=base_url,
        api_key=AZURE_OPENAI_API_KEY
    )
    return client
