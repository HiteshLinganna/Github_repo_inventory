import time
import base64
import uuid
import json
import logging
from typing import Optional, List, Dict
from datetime import datetime
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import JSONResponse
import httpx
from core.soap_operations import build_soap_xml
from core.cosmos_operations import save_input_data, save_output_data
from core.post_processing import DetectionPostProcessor
from utils.common_utils import build_aml_headers

from config.config import AML_MODEL_CONFIGS, BLOB_CONTAINER_NAME, SLOT_MAPPING_CONFIG_PATH, SAVE_RAW_MODEL_RESULTS
from urllib.parse import unquote

# Setup logger
logger = logging.getLogger(__name__)

device_router = APIRouter()

# Initialize post-processor
# post_processor = DetectionPostProcessor()
post_processor = DetectionPostProcessor(yaml_path=SLOT_MAPPING_CONFIG_PATH)


def find_device_name(predictions: List[Dict]) -> Optional[str]:
    """
    Find the device name from master model predictions.
    Device name is typically the largest bounding box or a known device class.
    """
    # Use the keys from the submodels dictionary in AML_MODEL_CONFIGS for known devices
    known_devices = list(AML_MODEL_CONFIGS["submodels"].keys()) 
    
    # First, try to find a known device name
    for pred in predictions:
        class_name = pred.get('class_name', '')
        if class_name in known_devices:
            return class_name
    
    # Fallback: find largest bounding box (likely device label)
    largest_area = 0
    device_name = None
    
    for pred in predictions:
        bbox = pred.get('bbox', {})
        x_min = bbox.get('x_min') or bbox.get('x1', 0)
        y_min = bbox.get('y_min') or bbox.get('y1', 0)
        x_max = bbox.get('x_max') or bbox.get('x2', 0)
        y_max = bbox.get('y_max') or bbox.get('y2', 0)
        
        area = (x_max - x_min) * (y_max - y_min)
        if area > largest_area:
            largest_area = area
            device_name = pred.get('class_name', 'Unknown')
    
    return device_name


def get_submodel_info(device_name: str) -> Optional[Dict[str, str]]:
    """
    Retrieves the endpoint URL and secret name for a submodel based on the device name.
    //If no specific submodel is found, it attempts to return the legacy_submodel info.
    """
    # Direct match for specific submodels
    if device_name in AML_MODEL_CONFIGS["submodels"]:
        return AML_MODEL_CONFIGS["submodels"][device_name]

    # Partial match (case-insensitive) for specific submodels
    device_name_upper = device_name.upper()
    for known_device, config in AML_MODEL_CONFIGS["submodels"].items():
        if known_device.upper() in device_name_upper or device_name_upper in known_device.upper():
            return config

    # # Fallback to legacy_submodel if no specific or partial match was found
    # if "legacy_submodel" in AML_MODEL_CONFIGS:
    #     logger.warning(f"No specific or partial match for submodel '{device_name}'. Falling back to legacy submodel config.")
    #     return AML_MODEL_CONFIGS["legacy_submodel"]

    return None


@device_router.post("/detect-devices")
async def infer_soap_file(
    request: Request,
    file: UploadFile = File(..., description="PNG/JPEG image file"),
    user_email: str = Form(..., description="User's email address from the frontend"),
    attachment_id: int = Form(0),
    order_number: int = Form(0),    
    status: str = Form("A"),
    data_source_id: int = Form(91),    
    metadata_json: Optional[str] = Form(None),  
    # ---  Master Dropdown field ---
    master_dropdown: str = Form(..., description="Master Dropdown selection (Lumen Site, TPC Location, Tier 5 Site)"),

    # --- COMMON FIELDS across all choices  ---
    netbuild_id: str = Form(..., description="Netbuild ID / Task ID; e.g. N91234 or S812345"),
    work_location: str = Form(..., description="Work Location / CLLI Code; e.g. BFLNY1234"),
    frab: str = Form(..., description="FRAB (Floor.Room.Suite.Aisle.Bay); e.g. 001.DATA.001.002"),
    power_capacity: str = Form(..., description="Power Capacity (DC Plant, Type & No. of Rectifiers); e.g. Flat-pack 2 RU, 3000-Watt, 1-16"),
    power_consumption: str = Form(..., description="Power Consumption (Amps Draw); e.g. 40 A"),
    additional_comment: Optional[str] = Form(None, description="Optional comments; e.g. More details or Describe more AC Power needs, etc."),

    # --- FIELDS specific to Lumen Site (all optional in Form, validated later) ---
    fuse_panel_type_lumen: Optional[str] = Form(None, description="Fuse Panel Type (Type & Amps); e.g. TRIMM8271001001: FeedA & B, 100 A (for Lumen Site)"),
    fuse_breaker_type_lumen: Optional[str] = Form(None, description="Fuse Breaker Type (Type & Amps); e.g. TPA, 40A (for Lumen Site)"),
    load_on_bdcbb_bdfb: Optional[str] = Form(None, description="Load on BDCBB/BDFB (Type & Amps); e.g. Omni-ON, 180A (for Lumen Site)"),

    # --- FIELDS specific to TPC Location / Tier 5 Site (all optional in Form, validated later) ---
    plant_type: Optional[str] = Form(None, description="Plant Type; e.g. Unity or Flat-Pack (for TPC Location / Tier 5 Site)"),
    ip_enabled: Optional[str] = Form(None, description="IP Enabled; Yes/No (for TPC Location / Tier 5 Site)"),
    fuse_panel_type_tpc_tier5: Optional[str] = Form(None, description="Fuse Panel Type (Type & Amps); e.g. TRIMM8271001001: FeedA & B, 100 A (for TPC Location / Tier 5 Site)"),
    fuse_breaker_type_tpc_tier5: Optional[str] = Form(None, description="Fuse Breaker Type (Type & Amps); e.g. TPA, 40A (for TPC Location / Tier 5 Site)"),
    n_plus_1_redundancy: Optional[str] = Form(None, description="N+1 Power Redundancy?; Yes/No (for TPC Location / Tier 5 Site)"),
):
    
    # --- Field Validation based on Master Dropdown ---
    if master_dropdown == "Lumen Site":
        if not fuse_panel_type_lumen:
            raise HTTPException(status_code=400, detail="Fuse Panel Type is required for Lumen Site.")
        if not fuse_breaker_type_lumen:
            raise HTTPException(status_code=400, detail="Fuse Breaker Type is required for Lumen Site.")
        if not load_on_bdcbb_bdfb:
            raise HTTPException(status_code=400, detail="Load on BDCBB/BDFB is required for Lumen Site.")
    elif master_dropdown in ["TPC Location", "Tier 5 Site"]:
        if not plant_type:
            raise HTTPException(status_code=400, detail=f"Plant Type is required for {master_dropdown}.")
        if ip_enabled not in ["Yes", "No"]:
            raise HTTPException(status_code=400, detail=f"IP Enabled must be 'Yes' or 'No' for {master_dropdown}.")
        if not fuse_panel_type_tpc_tier5:
            raise HTTPException(status_code=400, detail=f"Fuse Panel Type is required for {master_dropdown}.")
        if not fuse_breaker_type_tpc_tier5:
            raise HTTPException(status_code=400, detail=f"Fuse Breaker Type is required for {master_dropdown}.")
        if n_plus_1_redundancy not in ["Yes", "No"]:
            raise HTTPException(status_code=400, detail=f"N+1 Power Redundancy? must be 'Yes' or 'No' for {master_dropdown}.")
    else:
        raise HTTPException(status_code=400, detail="Invalid Master Dropdown selection.")
    
    # --- Set user_id from email ---
    try:
        # Use the part of the email before the '@' as the user ID
        user_id = user_email.split('@')[0]
    except IndexError:
        raise HTTPException(status_code=400, detail="Invalid user_email format provided.")
    
    # Assign the extracted user_id to user_name and added_by
    user_name = user_id
    added_by = user_id

    # Create unique request ID for tracking
    request_id = str(uuid.uuid4())
    start_time = time.perf_counter()
    
    logger.info(f"Device detection request {request_id} started for file: {file.filename}")
    
    # Get shared clients and ALL relevant AML keys from the app state
    http_client = request.app.state.http_client
    cosmos_client = request.app.state.cosmos_client
    blob_service_client = request.app.state.blob_service_client
    
    # Retrieve the dictionary of all fetched AML keys
    aml_keys_dict = request.app.state.secrets.get("aml_keys", {})

    # Retrieve the master model key
    master_model_key = aml_keys_dict.get("master_model")
    if not master_model_key:
        logger.error(f"Request {request_id}: Master AML key (master_model) not found in app state. Check Key Vault setup.")
        raise HTTPException(status_code=503, detail="Master AML key is not available.")

    # --- 1. Prepare Data ---
    data = await file.read()
    file_b64 = base64.b64encode(data).decode("utf-8")
    file_name = file.filename or "image.jpg"
    file_size = len(data)
    content_type_value = file.content_type or "image/jpeg"
    transaction_id = str(uuid.uuid4())

    # Create a unique name for the blob to avoid collisions
    blob_name = f"{uuid.uuid4()}-{file_name}"

    logger.info(f"Request {request_id}: File processed - {file_name}, size: {file_size} bytes")
    logger.info(f"Request {request_id}: Uploading file {blob_name} to Blob Storage.")

    try:
        container_client = blob_service_client.get_container_client(BLOB_CONTAINER_NAME) # Use your container name
        blob_client = container_client.get_blob_client(blob_name)
        await blob_client.upload_blob(data)
        blob_url = blob_client.url
        blob_url= unquote(blob_url)

        logger.info(f"Request {request_id}: File uploaded to {blob_url}")
    except Exception as e:
        logger.error(f"Request {request_id}: Failed to upload to blob storage: {blob_name}, error: {e}")
        raise HTTPException(status_code=500, detail="Failed to upload image to storage.")

    # metadata_entries = json.loads(metadata_json) if metadata_json else None
    if metadata_json:        
        try:
            metadata_entries = json.loads(metadata_json)
        except Exception:
            metadata_entries = [{"Key": "raw", "Value": metadata_json}]
    # if metadata_entries:
    #     logger.info(f"Request {request_id}: Parsed metadata entries: {len(metadata_entries)}")
    # else:
    #     logger.debug(f"Request {request_id}: No metadata provided")

    # --- 2. Save Input to Cosmos DB ---  
    input_item = {
            'id': transaction_id, # Use the shared ID for the input document
            'file_name': file_name,
            'file_size': file_size,
            'content_type': content_type_value,
            'order_number': order_number,
            'user_name': user_name,
            'upload_timestamp': datetime.utcnow().isoformat(),
            'image_url': blob_url,
            # --- Common fields from the new UI ---
            'master_dropdown': master_dropdown,
            'netbuild_id': netbuild_id,
            'work_location': work_location,
            'frab': frab,
            'power_capacity': power_capacity,
            'power_consumption': power_consumption,
            'additional_comment': additional_comment # This is optional, so it might be None        
            
        }
    # Add conditional fields based on master_dropdown selection
    if master_dropdown == "Lumen Site":
        input_item['fuse_panel_type'] = fuse_panel_type_lumen
        input_item['fuse_breaker_type'] = fuse_breaker_type_lumen
        input_item['load_on_bdcbb_bdfb'] = load_on_bdcbb_bdfb
    elif master_dropdown in ["TPC Location", "Tier 5 Site"]:
        input_item['plant_type'] = plant_type
        input_item['ip_enabled'] = ip_enabled
        input_item['fuse_panel_type'] = fuse_panel_type_tpc_tier5
        input_item['fuse_breaker_type'] = fuse_breaker_type_tpc_tier5
        input_item['n_plus_1_redundancy'] = n_plus_1_redundancy
    
    logger.info(f"Request {request_id}: Saving input data to Cosmos DB")
    await save_input_data(cosmos_client, input_item)   
    logger.info(f"Request {request_id}: Input data saved successfully")

    # --- 3. Build SOAP XML (reused for both AML calls) ---
    logger.info(f"Request {request_id}: Building SOAP XML for AML service calls")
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
    
    # headers = build_aml_headers(aml_key)
    
    # ========== STAGE 1: MASTER MODEL (Device + Ports) ==========
    master_endpoint_url = AML_MODEL_CONFIGS["master_model"]["endpoint_url"]
    master_aml_headers = build_aml_headers(master_model_key) # Use the specific master model key

    logger.info(f"Request {request_id}: STAGE 1 - Calling Master Model at {master_endpoint_url}")
    t1_start = time.perf_counter()
    
    try:
        master_resp = await http_client.post(master_endpoint_url, content=xml_bytes, headers=master_aml_headers)
        master_latency_ms = int((time.perf_counter() - t1_start) * 1000)
        logger.info(f"Request {request_id}: Master Model responded with status {master_resp.status_code} in {master_latency_ms}ms")
    except httpx.RequestError as e:
        logger.error(f"Request {request_id}: Master Model call failed: {e}")
        raise HTTPException(status_code=503, detail=f"Master model request error: {e}")
    
    if master_resp.status_code != 200:
        logger.error(f"Request {request_id}: Master Model returned error: {master_resp.status_code}")
        return JSONResponse(status_code=502, content={
            "error": "Master model failed",
            "status_code": master_resp.status_code,
            "text": master_resp.text[:1000]
        })
    
    try:
        master_result = master_resp.json()
    except json.JSONDecodeError:
        master_result = {"raw_text": master_resp.text, "predictions": []}
    
    # --- Find device name from master predictions ---
    master_predictions = master_result.get('predictions', [])
    detected_device_name = find_device_name(master_predictions)
    logger.info(f"Request {request_id}: Detected device: {detected_device_name}")
    
    # ========== STAGE 2: SUBMODEL (Slots) ==========
    submodel_result = None
    submodel_latency_ms = 0
    submodel_endpoint_url = None
    submodel_key_to_use = None

    if detected_device_name:
        submodel_info = get_submodel_info(detected_device_name) # Get the specific config (URL and secret name)

        if submodel_info:
            submodel_endpoint_url = submodel_info["endpoint_url"]
            submodel_secret_name = submodel_info["secret_name"] # For logging/debugging

            # Try to get the specific key from the pre-loaded dictionary
            if detected_device_name in aml_keys_dict["submodels"]:
                submodel_key_to_use = aml_keys_dict["submodels"][detected_device_name]
            elif "legacy_submodel" in AML_MODEL_CONFIGS and submodel_info == AML_MODEL_CONFIGS["legacy_submodel"] :
                 submodel_key_to_use = aml_keys_dict.get("legacy_submodel")
            
            if not submodel_key_to_use:
                logger.warning(f"Request {request_id}: Submodel AML key for '{detected_device_name}' (secret: '{submodel_secret_name}') not found in app state. Submodel call will be skipped.")
                submodel_endpoint_url = None # Ensure it's not called without a key
            
            if submodel_endpoint_url and submodel_key_to_use: # Proceed only if we have both URL and a key
                submodel_aml_headers = build_aml_headers(submodel_key_to_use) # Use the specific submodel key
                logger.info(f"Request {request_id}: STAGE 2 - Calling Submodel at {submodel_endpoint_url}")
                t2_start = time.perf_counter()
                
                try:
                    submodel_resp = await http_client.post(submodel_endpoint_url, content=xml_bytes, headers=submodel_aml_headers)
                    submodel_latency_ms = int((time.perf_counter() - t2_start) * 1000)
                    logger.info(f"Request {request_id}: Submodel responded with status {submodel_resp.status_code} in {submodel_latency_ms}ms")
                    
                    if submodel_resp.status_code == 200:
                        try:
                            submodel_result = submodel_resp.json()
                        except json.JSONDecodeError:
                            submodel_result = {"raw_text": submodel_resp.text, "predictions": []}
                    else:
                        logger.warning(f"Request {request_id}: Submodel returned error: {submodel_resp.status_code} - {submodel_resp.text[:200]}")
                except httpx.RequestError as e:
                    logger.warning(f"Request {request_id}: Submodel call failed: {e}")
            else:
                logger.warning(f"Request {request_id}: Skipping submodel call as no valid endpoint or key was determined for device: {detected_device_name}")
        else:
            logger.warning(f"Request {request_id}: No submodel configuration found for device: {detected_device_name}. Skipping submodel.")
    else:
        logger.warning(f"Request {request_id}: Could not detect device name from master model. Skipping submodel.")

    # ========== STAGE 3: POST-PROCESSING ==========
    logger.info(f"Request {request_id}: STAGE 3 - Post-processing results")
    
    filtered_result = post_processor.combine_and_filter(
        master_result=master_result,
        submodel_result=submodel_result,
        device_name=detected_device_name or "Unknown",
        file_name=file_name
    )

    # --- 4. Save Output to Cosmos DB ---
    total_latency_ms = int((time.perf_counter() - start_time) * 1000)
    
    #  Start with a base output item that does NOT include the raw results.
    output_item = {
        'id': str(uuid.uuid4()),
        'input_item_id': transaction_id,
        'result_timestamp': datetime.utcnow().isoformat(),
        'detection_method': 'two_stage',
        'master_model_endpoint': master_endpoint_url, 
        'master_model_latency_ms': master_latency_ms,
        'submodel_endpoint': submodel_endpoint_url, 
        'submodel_latency_ms': submodel_latency_ms,
        'detected_device_name': detected_device_name,
        'filtered_result': filtered_result,
        'total_latency_ms': total_latency_ms,
        'metadata': {
            "auth": "key",
            "input": "soap+xml",
            "file_name": file_name,
            "size": file_size
        }
    }
    
    #  Conditionally add the raw model results ONLY if the debug flag is True.
    if SAVE_RAW_MODEL_RESULTS:
        logger.info(f"Request {request_id}: Debug flag is ON. Saving raw master and sub-model results to Cosmos DB.")
        output_item['master_model_result'] = master_result
        output_item['submodel_result'] = submodel_result
    else:
        logger.info(f"Request {request_id}: Debug flag is OFF. Raw model results will not be saved.")

    
    logger.info(f"Request {request_id}: Saving final output data to Cosmos DB")
    await save_output_data(cosmos_client, output_item)
    logger.info(f"Request {request_id}: Output data saved successfully")
    
    # --- 5. Return Final Response ---
    total_time = time.perf_counter() - start_time
    logger.info(f"Request {request_id}: Request complete. Total time: {total_time:.2f}s")
    
    return {
        "transaction_id": transaction_id,
        "image": filtered_result.get("image", {}),
        "device_name": detected_device_name,
        "annotations": filtered_result.get("annotations", []),
        "summary": filtered_result.get("summary", {}),
        "timing": {
            "master_model_ms": master_latency_ms,
            "submodel_ms": submodel_latency_ms,
            "total_ms": total_latency_ms
        },
        "endpoints_used": {
            "master": master_endpoint_url,
            "submodel": submodel_endpoint_url 
        },
        "metadata": {"auth": "key", "input": "soap+xml", "file_name": file_name, "size": file_size}
    }