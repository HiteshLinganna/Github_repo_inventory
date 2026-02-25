# Consolidated Configuration for all AML models (endpoints and their Key Vault secret names)
AML_MODEL_CONFIGS = {
    "master_model": {
        "endpoint_url": "https://yolov11-main-model-device-port.eastus2.inference.ml.azure.com/score",
        "secret_name": "MASTERAMLKEY"  # Key Vault secret name for the master model
    },
    "submodels": {
        "Cisco ASR-920-24SZ-M": {
            "endpoint_url": "https://yolov11-ciscoasr920-24szm-slot.eastus2.inference.ml.azure.com/score",
            "secret_name": "CISCOASR92024SZMKEY" # Specific secret for Cisco ASR-920-24SZ-M
        },
        "Adva R7 SH7": {
            "endpoint_url": "https://yolov11-advar7-sh7-slot.eastus2.inference.ml.azure.com/score",
            "secret_name": "ADVAR7SH7KEY"  # Specific secret for Adva R7 SH7
        },
        "INFINERA DTC":{
            "endpoint_url": "https://yolov11-infinera-dtc-slot.eastus2.inference.ml.azure.com/score",
            "secret_name": "INFINERADTCKEY"
        },
        "Ciena 6500 7":{
            "endpoint_url": "https://yolov11-ciena6500-7slot-slot.eastus2.inference.ml.azure.com/score",
            "secret_name": "CIENA65007KEY"
        }
        # Add more device-to-submodel mappings here as needed:
        
    },
    
    "legacy_submodel": {
        "endpoint_url": "https://yolov11-slot-count.eastus2.inference.ml.azure.com/score",
        "secret_name": "INVENTORYYOLOKEY" 
    }
}


# AML_MASTER_ENDPOINT_URL = AML_MODEL_CONFIGS["master_model"]["endpoint_url"]
# AML_SUBMODEL_ENDPOINTS = {
#     device_name: config["endpoint_url"]
#     for device_name, config in AML_MODEL_CONFIGS["submodels"].items()
# }
# AML_ENDPOINT_URL = AML_MODEL_CONFIGS["legacy_submodel"]["endpoint_url"] if "legacy_submodel" in AML_MODEL_CONFIGS else ""

# KV_AML_SECRET_NAME = AML_MODEL_CONFIGS["legacy_submodel"]["secret_name"] if "legacy_submodel" in AML_MODEL_CONFIGS else "" 



# -------------------------

# Key Vault (dev)
KEYVAULT_URL = "https://kvlumendlheodev01.vault.azure.net/"

CLIENT_ID = "301f8cc0-bc88-4da0-a21e-ccf69f22652a"

# --- Key Vault Secret Names ---
KV_COSMOS_SECRET_NAME = "COSMOSDBKEY"
APPINSIGHTS_SECRET_NAME ="INVENTORYAPPINSIGHTSCONNECTIONSTRING"

# Timeouts
AML_CONNECT_TIMEOUT = 5
AML_READ_TIMEOUT = 120

# SOAP-specific headers (can be customized per service)
AML_SOAP_ACTION = "http://tempuri.org/AddAttachments"
AML_SOAP_CONTENT_TYPE = "text/xml; charset=utf-8"

# --- Cosmos DB ---
COSMOS_ENDPOINT = "https://cosnodlheodeveastus2-01.documents.azure.com:443/"
COSMOS_DATABASE_NAME = "inventory3680"
# COSMOS_CONTAINER_NAME = "image_data"
COSMOS_INPUT_CONTAINER_NAME = "input_image_data"#"test"
COSMOS_OUTPUT_CONTAINER_NAME = "output_image_data"#"test_o"

# --- Azure Blob Storage ---
KV_BLOB_STORAGE_CONN_STR_NAME = "AZSTORAGECONSASTAIDLHEO"
BLOB_CONTAINER_NAME = "inventory-input-images" # inventory-test

SLOT_MAPPING_CONFIG_PATH = "post_process.yaml"

# --- Debugging and Operational Flags ---
# Set to True to save the full raw JSON output from the master and sub-models in the output DB.
# Set to False for production to save space.
SAVE_RAW_MODEL_RESULTS = False