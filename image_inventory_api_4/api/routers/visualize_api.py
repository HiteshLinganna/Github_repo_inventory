import logging
# import base64
import asyncio
# import os
import cv2
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, JSONResponse
from core.cosmos_operations import get_input_data_by_id, get_output_data_by_id
from utils.image_utils import draw_predictions_on_image
from config.config import BLOB_CONTAINER_NAME

# Setup logger
logger = logging.getLogger(__name__)

visualize_router = APIRouter()

@visualize_router.get("/visualize", response_class=Response)
# @visualize_router.get("/visualize", response_class=JSONResponse)
async def visualize_results(image_id: str, request: Request, save_image: bool = False):
    """
    For a given image ID, retrieves the original image from Blob Storage and its prediction results,
    overlays the bounding boxes on the image, and returns the resulting image.
    
    - **image_id**: The unique transaction ID for the prediction.
    - **save_image**: If true, saves the overlaid image to the server path.
    """
    logger.info(f"Visualization request received for image_id: {image_id}")
    
    cosmos_client = request.app.state.cosmos_client
    blob_service_client = request.app.state.blob_service_client # Get blob client from app state
    
    try:
        # --- 1. Fetch Input and Output data concurrently from Cosmos DB ---
        logger.info(f"Fetching data for transaction {image_id} from Cosmos DB")
        input_doc, output_doc = await asyncio.gather(
            get_input_data_by_id(cosmos_client, image_id),
            get_output_data_by_id(cosmos_client, image_id)
        )
        
        # --- 2. Extract image URL and prediction data ---
        image_url = input_doc.get("image_url")
        if not image_url:
            raise HTTPException(status_code=404, detail="Image URL not found in the input document.")
            
        # predictions = output_doc.get("aml_result", {}).get("predictions", [])
        predictions = output_doc.get("filtered_result", {}).get("annotations", [])#filtered_result annotations
        if not predictions:
            logger.warning(f"No predictions found for image_id {image_id}. Returning original image.")
        # --- 3. Download image from Blob Storage ---
        logger.info(f"Downloading image from blob URL for image_id {image_id}")
        try:
            # Assumes the blob name is the last part of the URL
            blob_name = image_url.split("/")[-1]
            container_client = blob_service_client.get_container_client(BLOB_CONTAINER_NAME)
            blob_client = container_client.get_blob_client(blob_name)
            download_stream = await blob_client.download_blob()
            image_bytes = await download_stream.readall()
            logger.info(f"Successfully downloaded image '{blob_name}', size: {len(image_bytes)} bytes.")
        except Exception as e:
            logger.exception(f"Failed to download image from blob storage for image_id {image_id}")
            raise HTTPException(status_code=500, detail=f"Failed to download image from Blob Storage: {str(e)}")
        # --- 4. Draw predictions on the downloaded image ---
        logger.info(f"Decoding image and drawing {len(predictions)} predictions.")
        overlaid_image_np = draw_predictions_on_image(image_bytes, predictions)
        
        # --- 5. Encode the final image to PNG format ---
        success, encoded_image = cv2.imencode(".png", overlaid_image_np)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to encode the image.")

        # --- 6. Optionally save the image to the current path ---
        if save_image:
            output_filename = f"overlaid_{image_id}.png"
            with open(output_filename, "wb") as f:
                f.write(encoded_image)
            logger.info(f"Saved overlaid image to: {output_filename}")

        
            
        # --- 6. Return the image as a response ---
        logger.info(f"Successfully processed visualization for {image_id}. Returning image response.")
        return Response(content=encoded_image.tobytes(), media_type="image/png")

        # # --- 7. Encode the image bytes to a Base64 string for JSON response ---
        # image_as_bytes = encoded_image.tobytes()
        # base64_string = base64.b64encode(image_as_bytes).decode("utf-8")
        
        # logger.info(f"Successfully processed visualization for {image_id}. Returning Base64 JSON.")
        
        # # --- 8. Return a JSON response with the Base64 string ---
        # return JSONResponse(content={
        #     "image_id": image_id,
        #     # "filename": f"overlaid_{image_id}.png",
        #     "image_base64": base64_string
        # })

    except HTTPException as http_exc:
        # Re-raise HTTP exceptions to be handled by FastAPI
        raise http_exc
    except Exception as e:
        logger.exception(f"An unexpected error occurred during visualization for image_id {image_id}: {e}")
        # raise HTTPException(status_code=500, detail=f"An internal server error occurred: {str(e)}")
        return JSONResponse(status_code=500, content={"detail": f"An internal server error occurred: {str(e)}"})


# # @visualize_router.get("/visualize/{image_id}", response_class=Response)
# @visualize_router.get("/visualize", response_class=JSONResponse)
# async def visualize_results(image_id: str, request: Request, save_image: bool = False):
#     """
#     For a given image ID, retrieves the original image and its prediction results,
#     overlays the bounding boxes on the image, and returns the resulting image.
    
#     - **image_id**: The unique transaction ID for the prediction.
#     - **save_image**: If true, saves the overlaid image to the server path.
#     """
#     logger.info(f"Visualization request received for image_id: {image_id}")
    
#     cosmos_client = request.app.state.cosmos_client
    
#     try:
#         # --- 1. Fetch Input and Output data concurrently from Cosmos DB ---
#         logger.info(f"Fetching data for transaction {image_id} from Cosmos DB")
#         input_doc, output_doc = await asyncio.gather(
#             get_input_data_by_id(cosmos_client, image_id),
#             get_output_data_by_id(cosmos_client, image_id)
#         )
        
#         # --- 2. Extract image and prediction data ---
#         image_b64 = input_doc.get("image_dataB64")
#         if not image_b64:
#             raise HTTPException(status_code=404, detail="Base64 image data not found in the input document.")
            
#         predictions = output_doc.get("aml_result", {}).get("predictions", [])
#         if not predictions:
#             logger.warning(f"No predictions found for image_id {image_id}. Returning original image.")
        
#         # --- 3. Decode image and draw predictions ---
#         logger.info(f"Decoding image and drawing {len(predictions)} predictions.")
#         image_bytes = base64.b64decode(image_b64)
#         overlaid_image_np = draw_predictions_on_image(image_bytes, predictions)
        
#         # --- 4. Encode the final image to PNG format ---
#         success, encoded_image = cv2.imencode(".png", overlaid_image_np)
#         if not success:
#             raise HTTPException(status_code=500, detail="Failed to encode the image.")

#         # --- 5. Optionally save the image to the current path ---
#         if save_image:
#             output_filename = f"overlaid_{image_id}.png"
#             with open(output_filename, "wb") as f:
#                 f.write(encoded_image)
#             logger.info(f"Saved overlaid image to: {output_filename}")
            
#         # # --- 6. Return the image as a response ---
#         # logger.info(f"Successfully processed visualization for {image_id}. Returning image.")
#         # return Response(content=encoded_image.tobytes(), media_type="image/png")

#         # --- 6. Encode the image bytes to a Base64 string ---
#         image_as_bytes = encoded_image.tobytes()
#         base64_string = base64.b64encode(image_as_bytes).decode("utf-8")
        
#         logger.info(f"Successfully processed visualization for {image_id}. Returning Base64 JSON.")
        
#         # --- 7. Return a JSON response with the Base64 string ---
#         return JSONResponse(content={
#             "image_id": image_id,
#             "filename": f"overlaid_{image_id}.png",
#             "image_base64": base64_string
#         })

#     except HTTPException as http_exc:
#         # Re-raise HTTP exceptions to be handled by FastAPI
#         raise http_exc
#     except Exception as e:
#         logger.exception(f"An unexpected error occurred during visualization for image_id {image_id}: {e}")
#         raise HTTPException(status_code=500, detail=f"An internal server error occurred: {str(e)}")
