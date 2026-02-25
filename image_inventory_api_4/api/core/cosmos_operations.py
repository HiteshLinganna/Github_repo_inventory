import logging
from typing import List, Dict, Any
from fastapi import HTTPException
from azure.cosmos.aio import CosmosClient as CosmosClientAsync#, ContainerProxy
from config.config import COSMOS_DATABASE_NAME, COSMOS_INPUT_CONTAINER_NAME, COSMOS_OUTPUT_CONTAINER_NAME

# Setup logger
logger = logging.getLogger(__name__)

async def save_input_data(cosmos_client: CosmosClientAsync, input_item: Dict[str, Any]):
    """Saves the input item to the input container."""
    logger.info(f"Saving input data item {input_item['id']} to Cosmos DB")
    
    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        input_container = database.get_container_client(COSMOS_INPUT_CONTAINER_NAME)
        await input_container.upsert_item(body=input_item) 
        logger.info(f"Successfully saved input item {input_item['id']} to container '{COSMOS_INPUT_CONTAINER_NAME}'")
    except Exception as e:        
        logger.error(f"Failed to save input item {input_item['id']} to container '{COSMOS_INPUT_CONTAINER_NAME}': {e}")
        raise

async def save_output_data(cosmos_client: CosmosClientAsync, output_item: Dict[str, Any]):
    """Saves the output item to the output container."""
    logger.info(f"Saving output data for input_item_id {output_item['input_item_id']} to Cosmos DB")
    
    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        output_container = database.get_container_client(COSMOS_OUTPUT_CONTAINER_NAME)
        await output_container.upsert_item(body=output_item)
        logger.info(f"Successfully saved output for item {output_item['input_item_id']} to container '{COSMOS_OUTPUT_CONTAINER_NAME}'")
    except Exception as e:
         logger.error(f"Failed to save output for item {output_item['input_item_id']} to container '{COSMOS_OUTPUT_CONTAINER_NAME}': {e}")
         raise

async def get_input_data_list(cosmos_client: CosmosClientAsync) -> List[Dict[str, Any]]:
    """Retrieves a list of all items from the input container."""
    logger.info("Retrieving input data list from Cosmos DB")
    
    items = []
    if not cosmos_client:
        logger.error("Cosmos DB client is not initialized")
        raise HTTPException(status_code=503, detail="Cosmos DB client is not initialized.")

    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        input_container = database.get_container_client(COSMOS_INPUT_CONTAINER_NAME)
        # c.master_dropdown,           -- New field
        # c.power_capacity,            -- New field
        # c.power_consumption,         -- New field
        # c.fuse_panel_type,           -- Conditional field (Lumen, TPC, Tier 5)
        # c.fuse_breaker_type,         -- Conditional field (Lumen, TPC, Tier 5)
        # c.load_on_bdcbb_bdfb,        -- Conditional field (Lumen Site specific)
        # c.plant_type,                -- Conditional field (TPC/Tier 5 specific)
        # c.ip_enabled,                -- Conditional field (TPC/Tier 5 specific)
        # c.n_plus_1_redundancy        -- Conditional field (TPC/Tier 5 specific)
        query = """
            SELECT
                c.id,
                c.file_name,
                c.file_size,
                c.content_type,
                c.order_number,
                c.user_name,
                c.upload_timestamp,
                c.netbuild_id,
                c.work_location,
                c.frab, 
                c.additional_comment,
                c.image_url,
                c.master_dropdown,           
                c.power_capacity,            
                c.power_consumption,         
                c.fuse_panel_type,           
                c.fuse_breaker_type,         
                c.load_on_bdcbb_bdfb,        
                c.plant_type,                
                c.ip_enabled,                
                c.n_plus_1_redundancy        -- Conditional field (TPC/Tier 5 specific)
            FROM c
            ORDER BY c.upload_timestamp DESC
        """
        
        async for item in input_container.query_items(query=query):
            items.append(item)
        
        logger.info(f"Successfully retrieved {len(items)} input data records")
        return items

    except Exception as e:
        logger.error(f"Failed to query input container: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve data from Cosmos DB. Reason: {e}")

async def get_output_data_by_id(cosmos_client: CosmosClientAsync, input_item_id: str) -> Dict[str, Any]:
    """Retrieves a single output item based on the input_item_id."""
    logger.info(f"Retrieving output data for input_item_id: {input_item_id}")
    
    if not cosmos_client:
        logger.error("Cosmos DB client is not initialized")
        raise HTTPException(status_code=503, detail="Cosmos DB client is not initialized.")

    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        output_container = database.get_container_client(COSMOS_OUTPUT_CONTAINER_NAME)

        query = "SELECT * FROM c WHERE c.input_item_id = @input_item_id"
        parameters = [{"name": "@input_item_id", "value": input_item_id}]

        items = [item async for item in output_container.query_items(query=query, parameters=parameters)]
        
        if items:
            logger.info(f"Successfully retrieved output data for input_item_id: {input_item_id}")
            return items[0]
        
        logger.warning(f"No output data found for input_item_id: {input_item_id}")
        raise HTTPException(status_code=404, detail=f"No output data found for input_item_id: {input_item_id}")

    except HTTPException as http_exc:
        raise http_exc
    except Exception as e:
        logger.error(f"Failed to query output container for input_item_id {input_item_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve data from Cosmos DB. Reason: {e}")

async def get_input_data_by_id(cosmos_client: CosmosClientAsync, item_id: str) -> Dict[str, Any]:
    """Retrieves a single input item based on its id."""
    logger.info(f"Retrieving input data for id: {item_id}")
    
    if not cosmos_client:
        logger.error("Cosmos DB client is not initialized")
        raise HTTPException(status_code=503, detail="Cosmos DB client is not initialized.")

    try:
        database = cosmos_client.get_database_client(COSMOS_DATABASE_NAME)
        input_container = database.get_container_client(COSMOS_INPUT_CONTAINER_NAME)

        query = "SELECT * FROM c WHERE c.id = @id"
        parameters = [{"name": "@id", "value": item_id}]

        items = [item async for item in input_container.query_items(query=query, parameters=parameters)]
        
        if items:
            logger.info(f"Successfully retrieved input data for id: {item_id}")
            return items[0]
        
        logger.warning(f"No input data found for id: {item_id}")
        raise HTTPException(status_code=404, detail=f"No input data found for id: {item_id}")

    except HTTPException as http_exc:
        raise http_exc
    except Exception as e:
        logger.error(f"Failed to query input container for id {item_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve data from Cosmos DB. Reason: {e}")
