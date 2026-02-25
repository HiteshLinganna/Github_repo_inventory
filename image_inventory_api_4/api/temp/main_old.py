
import os
import time
import base64
from typing import Any, Dict, List, Optional
from datetime import datetime
from contextlib import asynccontextmanager
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import httpx
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

# Import the CosmosClient
from azure.cosmos.aio import CosmosClient as CosmosClientAsync # Use async client
import uuid

import os
from pathlib import Path
from dotenv import load_dotenv

from config.config import (client_id,AML_ENDPOINT_URL,KEYVAULT_URL,KV_SECRET_NAME,AML_CONNECT_TIMEOUT,AML_READ_TIMEOUT,COSMOS_ENDPOINT,COSMOS_KEY,COSMOS_DATABASE_NAME,COSMOS_CONTAINER_NAME)

try:
    from azure.identity import DefaultAzureCredential, ManagedIdentityCredential, ChainedTokenCredential
    from azure.keyvault.secrets import SecretClient
    AZURE_KV_AVAILABLE = True    
except Exception:
    AZURE_KV_AVAILABLE = False    

# Global client for Cosmos DB
cosmos_client: Optional[CosmosClientAsync] = None

AML_ENDPOINT_KEY = None#try_get_aml_key_from_kv() # os.getenv("AML_ENDPOINT_KEY")  # optional: key in env

# SOAP-specific headers (can be customized per service)
AML_SOAP_ACTION        =  "http://tempuri.org/AddAttachments"
AML_SOAP_CONTENT_TYPE  =  "text/xml; charset=utf-8"

# -----------------------------------------------------------------------------
# Basic validation (early, helpful messages)
# -----------------------------------------------------------------------------
if not AML_ENDPOINT_URL:
    raise RuntimeError("AML_ENDPOINT_URL is not set (check your selected env file).")

# If AML_ENDPOINT_KEY is not present, we expect to use Key Vault
if not AML_ENDPOINT_KEY and not (KEYVAULT_URL and KV_SECRET_NAME and AZURE_KV_AVAILABLE):
    raise RuntimeError(
        "No AML_ENDPOINT_KEY in env and Key Vault is not fully configured.\n"
        "Provide AML_ENDPOINT_KEY in env OR set KEYVAULT_URL + KV_SECRET_NAME and install azure-identity & azure-keyvault-secrets."
    )

# Guard: ensure Key Vault URL looks valid when we plan to use it
def _validate_kv_url(url: str):
    u = urlparse(url or "")
    if u.scheme != "https" or not u.netloc.endswith(".vault.azure.net"):
        raise RuntimeError(f"Invalid KEYVAULT_URL: {url} (expected 'https://<vault-name>.vault.azure.net/')")

if not AML_ENDPOINT_KEY:
    _validate_kv_url(KEYVAULT_URL)

# -----------------------------------------------------------------------------
# SOAP namespaces
# -----------------------------------------------------------------------------
NS_SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS_XSD  = "http://www.w3.org/2001/XMLSchema"
NS_XSI  = "http://www.w3.org/2001/XMLSchema-instance"
NS_TEMP = "http://tempuri.org/"

ET.register_namespace("s", NS_SOAP)
ET.register_namespace("xsd", NS_XSD)
ET.register_namespace("xsi", NS_XSI)
# tempuri will be declared on AddAttachments automatically when we use QName

# -----------------------------------------------------------------------------
# FastAPI app
# -----------------------------------------------------------------------------
app = FastAPI(title="Inventory - Device Classification & Ports/cards detection", version="3.0.0")

# Cached AML key (from env or KV)
_cached_aml_key: Optional[str] = AML_ENDPOINT_KEY

# Shared HTTP client
TIMEOUT = httpx.Timeout(connect=AML_CONNECT_TIMEOUT, read=AML_READ_TIMEOUT, write=20.0, pool=5.0)
client: Optional[httpx.AsyncClient] = None


# -----------------------------------------------------------------------------
# Key Vault helpers (only used if key is not in env)
# -----------------------------------------------------------------------------
def try_get_aml_key_from_kv() -> Optional[str]:
    """Attempt to fetch AML key from Azure Key Vault; return None on failure."""
    if not AZURE_KV_AVAILABLE:
        return None
    try:
        default_credential = DefaultAzureCredential()
        managed_identity_credential = ManagedIdentityCredential(client_id=client_id)
        chained_credential = ChainedTokenCredential(managed_identity_credential,default_credential)
        kv_client = SecretClient(vault_url=KEYVAULT_URL, credential=chained_credential)
        #print("test")
        secret = kv_client.get_secret(KV_SECRET_NAME)
        #print(secret.value , "    :    ", secret)
        return secret.value
    except Exception as e:
        # Do not crash startup; let routes report 503 with instructions
        print(f"[KV] Failed to fetch secret '{KV_SECRET_NAME}' from {KEYVAULT_URL}: {e}")
        return None

# AML_ENDPOINT_KEY = try_get_aml_key_from_kv() 

# -----------------------------------------------------------------------------
# Lifespan: start client and pre-fetch KV secret (if needed)
# -----------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    global client, _cached_aml_key, cosmos_client
    client = httpx.AsyncClient(timeout=TIMEOUT)
    if not _cached_aml_key:
        _cached_aml_key = try_get_aml_key_from_kv()  # tolerate failure at startup

    # ---  for Cosmos DB ---
    print("Initializing Cosmos DB client...")
    cosmos_client = CosmosClientAsync(url=COSMOS_ENDPOINT, credential=COSMOS_KEY)
    print("Cosmos DB client initialized.")
    
    yield
    await client.aclose()
    # ---  for Cosmos DB shutdown ---
    if cosmos_client:
        print("Closing Cosmos DB client...")
        await cosmos_client.close()
        print("Cosmos DB client closed.")
    

# Rebind with lifespan (for clean startup/shutdown)
app = FastAPI(title="Inventory - Device Classification & Ports/cards detection", version="3.0.1", lifespan=lifespan)


# -----------------------------------------------------------------------------
# Headers builder (lazy refresh if key missing)
# -----------------------------------------------------------------------------
def build_headers() -> Dict[str, str]:
    global _cached_aml_key
    if not _cached_aml_key:
        _cached_aml_key = try_get_aml_key_from_kv()
        if not _cached_aml_key:
            raise HTTPException(
                status_code=503,
                detail="Cannot fetch AML key. Ensure VPN/DNS access to Key Vault or set AML_ENDPOINT_KEY in env."
            )
    return {
        "Authorization": f"Bearer {_cached_aml_key}",
        "Content-Type": AML_SOAP_CONTENT_TYPE,
        "SOAPAction": AML_SOAP_ACTION,
    }


# -----------------------------------------------------------------------------
# SOAP envelope builder (matches your Postman XML template)
# -----------------------------------------------------------------------------
def build_soap_xml(
    *,
    file_name: str,
    file_size: int,
    content_type_value: str,
    file_b64: str,
    attachment_id: int = 0,
    order_number: int = 0,
    date_created_iso: Optional[str] = None,
    user_name: str = "user",
    status: str = "A",
    data_source_id: int = 91,
    added_by: str = "user",
    added_on_iso: Optional[str] = None,
    modified_on_iso: Optional[str] = None,
    metadata_entries: Optional[List[Dict[str, str]]] = None,
) -> bytes:
    """Builds SOAP envelope like the Postman example you shared."""
    now_iso = datetime.utcnow().isoformat(timespec="milliseconds")
    date_created_iso = date_created_iso or now_iso
    added_on_iso     = added_on_iso or now_iso
    modified_on_iso  = modified_on_iso or now_iso

    envelope = ET.Element(ET.QName(NS_SOAP, "Envelope"))
    body     = ET.SubElement(envelope, ET.QName(NS_SOAP, "Body"))

    add_attachments = ET.SubElement(body, ET.QName(NS_TEMP, "AddAttachments"))
    attachment      = ET.SubElement(add_attachments, ET.QName(NS_TEMP, "attachment"))

    def T(tag: str) -> ET.QName:
        return ET.QName(NS_TEMP, tag)

    # Required fields
    ET.SubElement(attachment, T("AttachmentID")).text = str(attachment_id)
    ET.SubElement(attachment, T("OrderNumber")).text  = str(order_number)
    ET.SubElement(attachment, T("FileName")).text     = file_name
    ET.SubElement(attachment, T("FileSize")).text     = str(file_size)
    ET.SubElement(attachment, T("ContentType")).text  = content_type_value

    # FileData with xsi:type="xsd:base64Binary"
    file_data = ET.SubElement(attachment, T("FileData"))
    file_data.set(ET.QName(NS_XSI, "type"), "xsd:base64Binary")
    file_data.text = file_b64

    # Other fields
    ET.SubElement(attachment, T("DateCreated")).text  = date_created_iso
    ET.SubElement(attachment, T("UserName")).text     = user_name
    ET.SubElement(attachment, T("Status")).text       = status
    ET.SubElement(attachment, T("DataSourceID")).text = str(data_source_id)
    ET.SubElement(attachment, T("AddedBy")).text      = added_by
    ET.SubElement(attachment, T("AddedOn")).text      = added_on_iso
    ET.SubElement(attachment, T("ModifiedOn")).text   = modified_on_iso

    # MetaData entries
    meta = ET.SubElement(attachment, T("MetaData"))
    if metadata_entries:
        for kv in metadata_entries:
            entry = ET.SubElement(meta, T("MetaDataEntry"))
            ET.SubElement(entry, T("Key")).text   = kv.get("Key", "")
            ET.SubElement(entry, T("Value")).text = kv.get("Value", "")

    return ET.tostring(envelope, encoding="utf-8", xml_declaration=True)

@app.get("/")
async def root():
    """Root endpoint - API information"""
    return {
        "status": "healthy",
        "message": "Device & Ports-slots detection API is running",
        "endpoints": {
            "health": "/health",
            "predict": "/detect-devices (POST with JSON {image_base64: string})"#,
            #"predict_file": "/predict-file (POST with multipart/form-data)"
        }
    }

# -----------------------------------------------------------------------------
# Health & maintenance
# -----------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "env": env_name,
        "endpoint": AML_ENDPOINT_URL,
        "key_source": "env" if AML_ENDPOINT_KEY else f"{KEYVAULT_URL} secret:{KV_SECRET_NAME}",
        "soap": {"content_type": AML_SOAP_CONTENT_TYPE, "action": AML_SOAP_ACTION},
        "timeouts": {"connect": AML_CONNECT_TIMEOUT, "read": AML_READ_TIMEOUT},
    }

# @app.post("/reload-key")
# async def reload_key():
#     """Force re-fetch AML key from KV (useful after DNS/VPN fixes or rotations)."""
#     if AML_ENDPOINT_KEY:
#         # If key is supplied via env, prefer env and show info
#         return {"reloaded": False, "message": "Key comes from env; no reload needed."}
#     k = try_get_aml_key_from_kv()
#     if not k:
#         raise HTTPException(status_code=503, detail="Failed to fetch key from Key Vault.")
#     global _cached_aml_key
#     _cached_aml_key = k
#     return {"reloaded": True}


# -----------------------------------------------------------------------------
# Route: Upload image file and send SOAP/XML
# -----------------------------------------------------------------------------
@app.post("/detect-devices")
async def infer_soap_file(
    file: UploadFile = File(..., description="PNG/JPEG image file"),
    attachment_id: int = Form(0),
    order_number: int = Form(0),
    user_name: str = Form("AC83990"),
    status: str = Form("A"),
    data_source_id: int = Form(91),
    added_by: str = Form("AC83990"),
    metadata_json: Optional[str] = Form(None),
):
    data = await file.read()
    file_b64 = base64.b64encode(data).decode("utf-8")
    file_name = file.filename or "image.jpg"
    file_size = len(data)
    content_type_value = file.content_type or "image/jpeg"

    metadata_entries: Optional[List[Dict[str, str]]] = None
    if metadata_json:
        import json
        try:
            metadata_entries = json.loads(metadata_json)
        except Exception:
            metadata_entries = [{"Key": "raw", "Value": metadata_json}]

    # ---  save input data to to Cosmos DB ---
    cosmos_item_id = str(uuid.uuid4()) # Generate a unique ID for this transaction
    cosmos_db_error = None
    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        container = database.get_container_client(COSMOS_CONTAINER_NAME)

        item_to_save = {
            'id': cosmos_item_id, # Unique ID for the document
            'fileName': file_name,
            'fileSize': file_size,
            'contentType': content_type_value,
            'orderNumber': order_number,
            'userName': user_name,
            'uploadTimestamp': datetime.utcnow().isoformat(),
            'imageDataB64': file_b64, # Store the Base64 encoded image
            # Add placeholders for the results
            'amlResult': None,
            'amlLatencyMs': None,
            'amlCallSuccess': False
        }
        
        # Upsert the item into the container
        await container.upsert_item(body=item_to_save)
        print(f"Successfully saved initial item {cosmos_item_id} to Cosmos DB.")

    except Exception as e:       
        
        # If this fails, we log it but continue;
        cosmos_db_error = str(e)
        print(f"[COSMOS_DB_ERROR] Failed to save initial image record to Cosmos DB: {cosmos_db_error}")
    


    xml_bytes = build_soap_xml(
        file_name=file_name,
        file_size=file_size,
        content_type_value=content_type_value,
        file_b64=file_b64,
        attachment_id=attachment_id,
        order_number=order_number,
        user_name=user_name,
        status=status,
        data_source_id=data_source_id,
        added_by=added_by,
        metadata_entries=metadata_entries,
    )

    headers = build_headers()
    t0 = time.perf_counter()
    try:
        resp = await client.post(AML_ENDPOINT_URL, content=xml_bytes, headers=headers)
    except (httpx.ConnectError, httpx.ReadTimeout) as e:
        raise HTTPException(status_code=503, detail=f"Upstream connect/timeout error: {e}")

    latency_ms = int((time.perf_counter() - t0) * 1000)
    # Prepare the payload that will be sent back to the user AND saved to Cosmos DB
    payload = {}
    aml_call_success = resp.status_code == 200
    if aml_call_success:
        try:
            payload = resp.json()
        except Exception:
            aml_call_success = False
            payload = {"raw_text": resp.text}
    else:
        # If the AML call itself failed, create a payload describing the error
        payload = {
            "error": "Upstream AML service failed",
            "status_code": resp.status_code,
            "content_type": resp.headers.get("Content-Type", ""),
            "text": resp.text[:1000],
            "hint": "Verify SOAPAction, Content-Type, and XML schema.",
        }
    ###  Update the Cosmos DB record with the AML result    
    if not cosmos_db_error: # Only try to update if the initial save succeeded
        try:
            # Re-fetch the container client
            container = cosmos_client.get_database_client(COSMOS_DATABASE_NAME).get_container_client(COSMOS_CONTAINER_NAME)
            
            # Read the item we just created
            item_to_update = await container.read_item(item=cosmos_item_id, partition_key=cosmos_item_id)
            
            # Add the new information
            item_to_update['amlResult'] = payload
            item_to_update['amlLatencyMs'] = latency_ms
            item_to_update['amlCallSuccess'] = aml_call_success

            # Replace the old item with the updated one
            await container.replace_item(item=cosmos_item_id, body=item_to_update)
            print(f"Successfully updated item {cosmos_item_id} with AML result.")

        except Exception as e:
             print(f"[COSMOS_DB_ERROR] Failed to UPDATE item {cosmos_item_id} with AML result: {e}")


    # Finally, return the result to the API caller
    if not aml_call_success:
        return JSONResponse(status_code=502, content=payload)
    # if resp.status_code != 200:
    #     return JSONResponse(
    #         status_code=502,
    #         content={
    #             "status_code": resp.status_code,
    #             "content_type": resp.headers.get("Content-Type", ""),
    #             "text": resp.text[:1000],
    #             "hint": "Verify SOAPAction, Content-Type, and XML schema.",
    #         },
    #     )

    # try:
    #     payload = resp.json()
    # except Exception:
    #     payload = {"raw_text": resp.text}

    return {
        "result": payload,
        "cosmos_item_id": cosmos_item_id, # Return the ID for reference
        "endpoint": AML_ENDPOINT_URL,
        "latency_ms": latency_ms,
        "metadata": {"auth": "key", "input": "soap+xml", "file_name": file_name, "size": file_size},
    }


# -----------------------------------------------------------------------------
# Route: Base64 string → SOAP/XML
# -----------------------------------------------------------------------------
# @app.post("/image-base64")
# async def infer_soap_b64(
#     file_name: str = Form("image.jpg"),
#     file_b64: str = Form(...),
#     content_type_value: str = Form("image/jpeg"),
#     attachment_id: int = Form(0),
#     order_number: int = Form(0),
#     user_name: str = Form("AC83990"),
#     status: str = Form("A"),
#     data_source_id: int = Form(91),
#     added_by: str = Form("AC83990"),
#     metadata_json: Optional[str] = Form(None),
# ):
#     # Quick base64 sanity check (short prefix)
#     try:
#         base64.b64decode(file_b64[:64] + "====")
#     except Exception:
#         return JSONResponse(status_code=400, content={"error": "Invalid base64 input"})

#     metadata_entries: Optional[List[Dict[str, str]]] = None
#     if metadata_json:
#         import json
#         try:
#             metadata_entries = json.loads(metadata_json)
#         except Exception:
#             metadata_entries = [{"Key": "raw", "Value": metadata_json}]

#     xml_bytes = build_soap_xml(
#         file_name=file_name,
#         file_size=len(base64.b64decode(file_b64)),
#         content_type_value=content_type_value,
#         file_b64=file_b64,
#         attachment_id=attachment_id,
#         order_number=order_number,
#         user_name=user_name,
#         status=status,
#         data_source_id=data_source_id,
#         added_by=added_by,
#         metadata_entries=metadata_entries,
#     )

#     headers = build_headers()
#     t0 = time.perf_counter()
#     try:
#         resp = await client.post(AML_ENDPOINT_URL, content=xml_bytes, headers=headers)
#     except (httpx.ConnectError, httpx.ReadTimeout) as e:
#         raise HTTPException(status_code=503, detail=f"Upstream connect/timeout error: {e}")

#     latency_ms = int((time.perf_counter() - t0) * 1000)
#     if resp.status_code != 200:
#         return JSONResponse(
#             status_code=502,
#             content={
#                 "status_code": resp.status_code,
#                 "content_type": resp.headers.get("Content-Type", ""),
#                 "text": resp.text[:1000],
#             },
#         )

#     try:
#         payload = resp.json()
#     except Exception:
#         payload = {"raw_text": resp.text}

#     return {
#         "result": payload,
#         "endpoint": AML_ENDPOINT_URL,
#         "latency_ms": latency_ms,
#         "metadata": {"auth": "key", "input": "soap+xml"},
#     }


# -----------------------------------------------------------------------------
# Main (run without calling uvicorn.exe directly)
# -----------------------------------------------------------------------------
# --- Run via python (bypasses uvicorn.exe policy) ---
if __name__ == "__main__":
    import importlib
    import uvicorn

    try:
        importlib.import_module("app")
        target = "app.main:app"
    except ModuleNotFoundError:
        target = "main:app"

    uvicorn.run(target, host="127.0.0.1", port=8000, reload=True)
