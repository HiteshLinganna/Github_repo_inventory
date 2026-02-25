import logging
import uuid
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import httpx
import importlib
import uvicorn

# Import your existing routers
from routers.device_api import device_router
from routers.data_api import data_router
from routers.visualize_api import visualize_router

from config.config import (
    COSMOS_ENDPOINT, KV_COSMOS_SECRET_NAME, KEYVAULT_URL, AML_MODEL_CONFIGS,
    AML_SOAP_ACTION, AML_CONNECT_TIMEOUT, AML_READ_TIMEOUT, ENV, AML_SOAP_CONTENT_TYPE, CLIENT_ID, KV_BLOB_STORAGE_CONN_STR_NAME
    )
from utils.common_utils import get_secret_from_kv_async, setup_logging, instrument_app
from azure.cosmos.aio import CosmosClient as CosmosClientAsync
from azure.keyvault.secrets.aio import SecretClient as AsyncSecretClient
from azure.identity.aio import ChainedTokenCredential as AsyncChainedTokenCredential, DefaultAzureCredential as AsyncDefaultAzureCredential, ManagedIdentityCredential as AsyncManagedIdentityCredential
from azure.storage.blob.aio import BlobServiceClient

# Lifespan context manager to handle startup and shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger = logging.getLogger(__name__)
    logger.info("Application starting up...")
    # --- Initialize Clients ---
    logger.info("Initializing Azure Key Vault, HTTP, and Cosmos DB clients...")
    credential = AsyncChainedTokenCredential(
        AsyncManagedIdentityCredential(client_id=CLIENT_ID), 
        AsyncDefaultAzureCredential()
    )
    #Create and store the Key Vault client in app.state
    app.state.keyvault_client = AsyncSecretClient(vault_url=KEYVAULT_URL, credential=credential)
    timeout = httpx.Timeout(connect=AML_CONNECT_TIMEOUT, read=AML_READ_TIMEOUT, write=20.0, pool=5.0)
    app.state.http_client = httpx.AsyncClient(timeout=timeout)
    # Configure logging and tracing now that a Key Vault client is available
    await setup_logging(app)
    # --- Fetch Secrets using the shared Key Vault client ---
    logger.info("Fetching secrets from Azure Key Vault...")
    # Initialize secrets dictionary
    app.state.secrets = {}
    

    # aml_key = await get_secret_from_kv_async(app.state.keyvault_client, KV_AML_SECRET_NAME) 
    # Initialize a dictionary to hold all fetched AML keys
    aml_keys = {}  
    # Fetch master model key
    master_model_config = AML_MODEL_CONFIGS["master_model"]
    master_aml_key = await get_secret_from_kv_async(app.state.keyvault_client, master_model_config["secret_name"])
    if not master_aml_key:
        logger.error(f"Failed to fetch master AML key: {master_model_config['secret_name']}. Shutting down.")
        raise RuntimeError(f"Failed to fetch master AML key: {master_model_config['secret_name']}.")
    aml_keys["master_model"] = master_aml_key
    # Fetch submodel keys dynamically
    aml_keys["submodels"] = {}
    for device_name, config in AML_MODEL_CONFIGS["submodels"].items():
        secret_name = config["secret_name"]
        key = await get_secret_from_kv_async(app.state.keyvault_client, secret_name)
        if not key:
            # Log a warning, but don't shut down the app if one submodel key is missing,
            # as other submodels or the master model might still work.
            logger.warning(f"Failed to fetch submodel AML key for '{device_name}' (secret: '{secret_name}'). This submodel might not function correctly.")
        aml_keys["submodels"][device_name] = key

    # # Fetch legacy/default submodel key if configured
    # if "legacy_submodel" in AML_MODEL_CONFIGS:
    #     legacy_submodel_config = AML_MODEL_CONFIGS["legacy_submodel"]
    #     legacy_aml_key = await get_secret_from_kv_async(app.state.keyvault_client, legacy_submodel_config["secret_name"])
    #     if not legacy_aml_key:
    #          logger.warning(f"Failed to fetch legacy AML key: {legacy_submodel_config['secret_name']}. Legacy submodel might not function correctly.")
    #     aml_keys["legacy_submodel"] = legacy_aml_key
    # Store all AML keys in app.state.secrets under a dedicated key
    app.state.secrets["aml_keys"] = aml_keys
    # Fetch other distinct secrets
    cosmos_key = await get_secret_from_kv_async(app.state.keyvault_client, KV_COSMOS_SECRET_NAME)
    blob_conn_str = await get_secret_from_kv_async(app.state.keyvault_client, KV_BLOB_STORAGE_CONN_STR_NAME)
       
    
    if not cosmos_key:
        logger.error("Failed to fetch Cosmos DB key. Shutting down.")
        raise RuntimeError("Failed to fetch Cosmos DB key. Shutting down.")

    if not blob_conn_str:
        logger.error("Failed to fetch Blob Storage connection string. Shutting down.")
        raise RuntimeError("Failed to fetch Blob Storage connection string.")

    # Store other secrets in app state
    app.state.secrets["cosmos"] = cosmos_key
    app.state.secrets["blob_conn_str"] = blob_conn_str

    # Initialize clients that need secrets
    app.state.cosmos_client = CosmosClientAsync(url=COSMOS_ENDPOINT, credential=cosmos_key)
    
    app.state.blob_service_client = BlobServiceClient.from_connection_string(blob_conn_str)

    logger.info("Secrets fetched and clients initialized successfully.")
    
    yield # The application is now running
    
    # --- Cleanup on Shutdown ---
    logger.info("Application shutting down...")
    logger.info("Closing clients...")
    await app.state.http_client.aclose()
    await app.state.cosmos_client.close()
    await app.state.blob_service_client.close()
    # Properly close the Key Vault client
    await app.state.keyvault_client.close()
    logger.info("Clients closed successfully.")

# Create the FastAPI app with the lifespan manager
app = FastAPI(title="Inventory - Device Classification & Ports/cards detection", version="3.0.1", lifespan=lifespan)

# Instrument the app with OpenTelemetry BEFORE lifespan starts
instrument_app(app)

# Get a logger for this module after setup
logger = logging.getLogger(__name__)

# ---  Global Exception Handler ---
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    Catches any unhandled exceptions anywhere in the application and returns a generic 500 error response.
    It logs the full error with a unique ID for tracking.
    """
    error_id = str(uuid.uuid4())
    # Log the exception with the unique ID for later lookup
    logger.exception(f"Unhandled exception, ID: {error_id} caught by global handler for request {request.url.path}")
    return JSONResponse(
        status_code=500,
        content={
            "message": f"An internal server error occurred. Please contact the technical team for support (error ID: {error_id}).",
            "error_id": error_id
        },
    )

logger.info("FastAPI application configured with comprehensive logging.")

# Include the API routers
app.include_router(device_router, prefix="/api", tags=["Device Detection"])
app.include_router(data_router, prefix="/api", tags=["Data Access"])
app.include_router(visualize_router, prefix="/api", tags=["Visualization"])

# Root and Health endpoints
@app.get("/", tags=["Monitoring"])
async def root():
    """Root endpoint providing API information."""
    logger.info("Root endpoint accessed")
    return {
        "status": "healthy",
        "message": "Device & Ports-slots detection API is running",
        "environment": ENV,
        "docs": "/docs",
        "endpoints": {
            "health": "/health",
            "predict": "/api/detect-devices (POST with JSON {image_base64: string})",
            "list_inputs": "/api/list-input-data (GET)",
            "get_output": "/api//output-data (GET)",
            "image": "/api/image (GET with query param image_id=string)",
            "visualize": "/api/visualize (GET, optionally ?save_image=true)"
        }
    }

@app.get("/health", tags=["Monitoring"])
async def health():
    """Health check endpoint providing service status and configuration."""
    logger.info("Health check endpoint accessed")
    
    try:
        # Test if we can access the application state (which means startup was successful)
        aml_key_available = bool(app.state.secrets.get("aml"))
        cosmos_key_available = bool(app.state.secrets.get("cosmos"))
        
        logger.info(f"Health check - AML key: {aml_key_available}, Cosmos key: {cosmos_key_available}")
        master_endpoint_url = AML_MODEL_CONFIGS["master_model"]["endpoint_url"]
        master_model_config = AML_MODEL_CONFIGS["master_model"]
        AML_SECRET_NAME=master_model_config["secret_name"]
        
        return {
            "status": "ok",
            "environment": ENV,
            "endpoint": master_endpoint_url,
            "key_source": {
                "aml_key": f"Key Vault: '{KEYVAULT_URL}', Secret: '{AML_SECRET_NAME}'",
                "cosmos_key": f"Key Vault: '{KEYVAULT_URL}', Secret: '{KV_COSMOS_SECRET_NAME}'"
            },
            "soap": {"content_type": AML_SOAP_CONTENT_TYPE, "action": AML_SOAP_ACTION},
            "timeouts": {"connect": AML_CONNECT_TIMEOUT, "read": AML_READ_TIMEOUT},
            "secrets_available": {
                "aml_key": aml_key_available,
                "cosmos_key": cosmos_key_available
            }
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            "status": "unhealthy",
            "error": str(e),
            "environment": ENV
        }
if __name__ == "__main__":
    
    try:
        importlib.import_module("app")
        target = "app.main:app"
    except ModuleNotFoundError:
        target = "main:app"

    uvicorn.run(target, host="127.0.0.1", port=8000)#, reload=True)