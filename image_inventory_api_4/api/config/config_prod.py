# Key Vault (prod)
KEYVAULT_URL = "https://kvlumendlheoprod01.vault.azure.net/"
CLIENT_ID = "235f6cd0-0148-4f37-a52f-844d4b680900"

# --- Key Vault Secret Names ---
KV_COSMOS_SECRET_NAME = "COSMOSDBKEY"
APPINSIGHTS_SECRET_NAME = "INVENTORYAPPINSIGHTSCONNECTIONSTRING"

# Timeouts
AML_CONNECT_TIMEOUT = 5
AML_READ_TIMEOUT = 120
# SOAP-specific headers (can be customized per service)
AML_SOAP_ACTION = "http://tempuri.org/AddAttachments"
AML_SOAP_CONTENT_TYPE = "text/xml; charset=utf-8"

# --- Cosmos DB ---
COSMOS_ENDPOINT = "https://cosnodlheoprodeastus2-01.documents.azure.com:443/"
COSMOS_DATABASE_NAME = "inventory3680"
COSMOS_INPUT_CONTAINER_NAME = "input_image_data"
COSMOS_OUTPUT_CONTAINER_NAME = "output_image_data"
# --- Azure Blob Storage ---
KV_BLOB_STORAGE_CONN_STR_NAME = "AZSTORAGECONSASTAIDLHEO"
BLOB_CONTAINER_NAME = "inventory-input-images"