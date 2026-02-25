import httpx
import logging
import traceback
from typing import Dict, Optional
from fastapi import HTTPException, FastAPI

# --- OpenTelemetry Imports ---
from azure.monitor.opentelemetry import configure_azure_monitor
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

try:
    from azure.identity.aio import ChainedTokenCredential as AsyncChainedTokenCredential, DefaultAzureCredential as AsyncDefaultAzureCredential, ManagedIdentityCredential as AsyncManagedIdentityCredential
    from azure.keyvault.secrets.aio import SecretClient as AsyncSecretClient
    AZURE_KV_AVAILABLE = True
except ImportError:
    AZURE_KV_AVAILABLE = False

from config.config import CLIENT_ID, KEYVAULT_URL, AML_SOAP_ACTION, AML_SOAP_CONTENT_TYPE, APPINSIGHTS_SECRET_NAME#, APPINSIGHTS_CONNECTIONSTRING

# Setup logger for this module
logger = logging.getLogger(__name__)


async def get_secret_from_kv_async(kv_client: AsyncSecretClient, secret_name: str) -> Optional[str]:
    """
    Asynchronously fetches a secret from Azure Key Vault using a pre-existing client.
    
    Args:
        kv_client: An active AsyncSecretClient instance.
        secret_name: The name of the secret to fetch.

    Returns:
        The secret value, or None if it fails.
    """
    logger.info(f"Attempting to fetch secret '{secret_name}' from Key Vault (async)")
    
    if not AZURE_KV_AVAILABLE:
        logger.error("Azure libraries for async Key Vault are not installed. Cannot fetch secrets.")
        return None
        
    try:
        # The client is already created and authenticated, so we just use it.
        secret = await kv_client.get_secret(secret_name)
        logger.info(f"Successfully fetched secret '{secret_name}' from Key Vault")
        return secret.value
            
    except Exception as e:
        logger.error(f"Failed to fetch secret '{secret_name}' from Key Vault: {e}")
        return None
# def get_keyvault_secretvalue(key_vault_url: str, secret_name: str) -> str:
#     """
#     Securely retrieves a secret from Azure Key Vault (synchronous version).
#     Used during logging setup to get Application Insights connection string.
    
#     Args:
#         key_vault_url: Azure Key Vault URL
#         secret_name: Name of the secret to retrieve
        
#     Returns:
#         str: The value of the secret
#     """
#     if not key_vault_url:
#         logger.error("Azure Key Vault URL is not configured. Cannot retrieve secrets.")
#         raise ValueError("AZURE_KEY_VAULT_URL variable not set.")
        
#     logger.info(f"Attempting to retrieve secret '{secret_name}' from Key Vault")
    
#     credential = ChainedTokenCredential(
#         ManagedIdentityCredential(client_id=CLIENT_ID), 
#         DefaultAzureCredential()
#     )
#     client = SecretClient(vault_url=key_vault_url, credential=credential)
    
#     try:
#         secret = client.get_secret(secret_name)
#         logger.info(f"Successfully retrieved secret '{secret_name}'.")
#         return secret.value
#     except AzureError as e:
#         logger.error(
#             f"Azure SDK error while retrieving secret '{secret_name}'. "
#             f"Check permissions and configuration. Error: {str(e)}"
#         )
#         raise ConnectionError(f"Failed to retrieve secret '{secret_name}' due to an Azure error.")
#     except Exception as e:
#         logger.error(
#             f"An unexpected error occurred while retrieving secret '{secret_name}': {traceback.format_exc()}"
#         )
#         raise ValueError(f"Failed to retrieve secret '{secret_name}' from Azure Key Vault: {e}")

# --- Instrument OpenTelemetry (must be called BEFORE lifespan starts) ---
def instrument_app(app: FastAPI):
    """
    Instruments the FastAPI app with OpenTelemetry middleware.
    This MUST be called before the app's lifespan starts.
    
    Args:
        app: FastAPI application instance
    """
    try:
        FastAPIInstrumentor.instrument_app(app)
        RequestsInstrumentor().instrument()
        logger.info("FastAPI and Requests libraries have been instrumented for tracing.")
    except Exception as e:
        logger.warning(f"Failed to instrument app with OpenTelemetry: {e}")

# --- Centralized Logging Setup Function ---
async def setup_logging(app: FastAPI, appinsights_connection_string_secret_name: str = APPINSIGHTS_SECRET_NAME):
    """
    Configures OpenTelemetry for Azure Monitor and standard Python logging.
    This function should be called once at application startup.
    
    Args:
        app: FastAPI application instance
        appinsights_connection_string_secret_name: Name of the Application Insights connection string secret in Key Vault
    """
    # 1. Configure standard Python logging
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    if root_logger.hasHandlers():
        root_logger.handlers.clear()
    
    # Create formatter for structured logging
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    # Add console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # file_handler = logging.FileHandler('log_file.log',mode="a",encoding="utf-8")
    # file_handler.setFormatter(formatter)
    # root_logger.addHandler(file_handler)

    # Set level for noisy third-party libraries
    logging.getLogger('azure').setLevel(logging.WARNING)
    logging.getLogger("azure.core.pipeline.policies.http_logging_policy").setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('asyncio').setLevel(logging.WARNING)
    
    logger.info("Basic logging configured.")
    
    # 2. Configure OpenTelemetry with Azure Monitor
    try:
        connection_string = None
        # If a Key Vault client has been attached to the app state, use it to fetch the secret
        if AZURE_KV_AVAILABLE and hasattr(app, "state") and hasattr(app.state, "keyvault_client") and app.state.keyvault_client:
            connection_string = await get_secret_from_kv_async(
                app.state.keyvault_client,
                appinsights_connection_string_secret_name
            )
        else:
            logger.warning("Key Vault client not available on app.state; skipping AppInsights secret fetch.")

        if connection_string:
            configure_azure_monitor(connection_string=connection_string)
            logger.info("Azure Monitor OpenTelemetry configured successfully.")
        else:
            logger.info("No Application Insights connection string available; Azure Monitor not configured.")
    except (ValueError, ConnectionError) as e:
        logger.warning(f"Could not configure Azure Monitor: {e}. Telemetry will not be sent to Azure.")
    except Exception as e:
        logger.error(f"An unexpected error occurred during Azure Monitor configuration: {traceback.format_exc()}")


# A generic, asynchronous function to get any secret from Key Vault.

async def get_secret_from_kv(secret_name: str) -> Optional[str]:
    """Asynchronously fetches a secret from Azure Key Vault."""
    logger.info(f"Attempting to fetch secret '{secret_name}' from Key Vault (async)")
    
    if not AZURE_KV_AVAILABLE:
        logger.error("Azure libraries not installed. Cannot fetch secrets.")
        return None
        
    try:
        # Use async credentials for an async function
        default_credential = AsyncDefaultAzureCredential()
        managed_identity_credential = AsyncManagedIdentityCredential(client_id=CLIENT_ID)
        chained_credential = AsyncChainedTokenCredential(managed_identity_credential, default_credential)
        
        async with AsyncSecretClient(vault_url=KEYVAULT_URL, credential=chained_credential) as kv_client:
            secret = await kv_client.get_secret(secret_name)
            logger.info(f"Successfully fetched secret '{secret_name}' from Key Vault")
            return secret.value
            
    except Exception as e:
        logger.error(f"Failed to fetch secret '{secret_name}' from {KEYVAULT_URL}: {e}")
        return None

# Builds headers using a provided key. This is now a stateless function.
def build_aml_headers(aml_key: str) -> Dict[str, str]:
    """Builds the required SOAP headers for the AML service call."""
    logger.debug("Building AML headers for service call")
    
    if not aml_key:
        logger.error("Cannot build AML headers: Key is missing")
        raise HTTPException(
            status_code=503,
            detail="Cannot build AML headers: Key is missing. Check Key Vault connection."
        )
        
    headers = {
        "Authorization": f"Bearer {aml_key}",
        "Content-Type": AML_SOAP_CONTENT_TYPE,
        "SOAPAction": AML_SOAP_ACTION,
    }
    
    logger.debug("AML headers built successfully")
    return headers