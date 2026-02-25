import logging
from typing import List, Dict, Any
from fastapi import APIRouter, HTTPException, Request
from core.cosmos_operations import get_input_data_list, get_output_data_by_id, get_input_data_by_id
from config.config import BLOB_CONTAINER_NAME
 
from fastapi.responses import Response

# Setup logger
logger = logging.getLogger(__name__)

data_router = APIRouter()

@data_router.get("/list-input-data", response_model=List[Dict[str, Any]])
async def list_input_data(request: Request):
    """
    Retrieves all transaction records from the input Cosmos DB container.
    """
    logger.info("Input data list request received")
    
    try:
        # Get the cosmos_client from the app state
        cosmos_client = request.app.state.cosmos_client
        data = await get_input_data_list(cosmos_client)
        
        count = len(data)
        logger.info(f"Successfully retrieved {count} input data records")
        return data
        
    except Exception as e:
        logger.error(f"Failed to retrieve input data list: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve input data: {str(e)}")

@data_router.get("/output-data", response_model=Dict[str, Any]) 
async def get_output_data(input_item_id: str, request: Request):
    """
    Retrieves a single transaction record from the output Cosmos DB container
    based on the input_item_id.
    """
    logger.info(f"Output data request for input_item_id: {input_item_id}")
    
    try:
        # Get the cosmos_client from the app state
        cosmos_client = request.app.state.cosmos_client
        data = await get_output_data_by_id(cosmos_client, input_item_id)
        if data:
            #.pop() to safely remove top-level keys if they exist
            data.pop("master_model_result", None)
            data.pop("submodel_result", None)

            # # Remove 'annotations' from the nested 'filtered_result' dict
            # if "filtered_result" in data and isinstance(data.get("filtered_result"), dict):
            #     data["filtered_result"].pop("annotations", None)
        
        logger.info(f"Successfully retrieved output data for input_item_id: {input_item_id}")
        return data
        
    except HTTPException:
        logger.warning(f"No output data found for input_item_id: {input_item_id}")
        raise  # Re-raise HTTP exceptions
    except Exception as e:
        logger.error(f"Failed to retrieve output data for input_item_id {input_item_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve output data: {str(e)}")

@data_router.get("/image", response_class=Response)
async def get_image(image_id: str, request: Request):
    """
    Retrieves an image from Azure Blob Storage based on its image_id.
    
    - **image_id**: The unique transaction ID for the image.
    """
    logger.info(f"Image retrieval request received for image_id: {image_id}")
    
    cosmos_client = request.app.state.cosmos_client
    blob_service_client = request.app.state.blob_service_client

    try:
        # --- 1. Fetch image metadata from Cosmos DB ---
        logger.info(f"Fetching metadata for image_id {image_id} from Cosmos DB")
        input_doc = await get_input_data_by_id(cosmos_client, image_id)
        
        image_url = input_doc.get("image_url")
        content_type = input_doc.get("content_type", "image/jpeg") # Default content type

        if not image_url:
            logger.error(f"Image URL not found in Cosmos DB for image_id: {image_id}")
            raise HTTPException(status_code=404, detail="Image URL not found for the given ID.")
            
        # --- 2. Download image from Blob Storage ---
        logger.info(f"Downloading image from blob URL for image_id: {image_id}")
        
        # Extract blob name from the URL
        blob_name = image_url.split("/")[-1]
        container_client = blob_service_client.get_container_client(BLOB_CONTAINER_NAME)
        blob_client = container_client.get_blob_client(blob_name)
        
        # Check if the blob exists before downloading
        if not await blob_client.exists():
            logger.error(f"Blob '{blob_name}' not found in container '{BLOB_CONTAINER_NAME}'")
            raise HTTPException(status_code=404, detail="Image file not found in storage.")

        download_stream = await blob_client.download_blob()
        image_bytes = await download_stream.readall()
        logger.info(f"Successfully downloaded image '{image_id}', size: {len(image_bytes)} bytes.")
        
        # --- 3. Return the image as a response ---
        logger.info(f"Successfully processed request for {image_id}. Returning image response.")
        return Response(content=image_bytes, media_type=content_type)

    except HTTPException as http_exc:
        # Re-raise HTTP exceptions to be handled by FastAPI
        raise http_exc
    except Exception as e:
        logger.exception(f"An unexpected error occurred while retrieving image for image_id: {e}")
        raise HTTPException(status_code=500, detail=f"An internal server error occurred: {str(e)}")