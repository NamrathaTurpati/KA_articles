import os
from dotenv import load_dotenv

load_dotenv()

AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_DEPLOYMENT_NAME = os.getenv("AZURE_DEPLOYMENT_NAME")
AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION")
REDIS_URL = os.getenv("REDIS_URL", "localhost:6379")
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD")
TMP_DIR = "/tmp" if os.path.exists("/tmp") else os.path.join(os.getcwd(), "tmp")
os.makedirs(TMP_DIR, exist_ok=True)

AZURE_STORAGE_CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
AZURE_KA_TABLE_NAME = os.getenv("AZURE_KA_TABLE_NAME", "kajobs")
AZURE_SHAREPOINT_SELECTIONS_TABLE_NAME = os.getenv(
    "AZURE_SHAREPOINT_SELECTIONS_TABLE_NAME",
    "sharepointselectedfiles",
)
TENANT_ID = os.getenv("TENANT_ID")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
GRAPH_MAX_CONCURRENCY = os.getenv("GRAPH_MAX_CONCURRENCY", "5")
