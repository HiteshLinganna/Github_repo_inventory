import logging
import xml.etree.ElementTree as ET
from typing import Optional, List, Dict
from datetime import datetime

# Setup logger
logger = logging.getLogger(__name__)

# Your existing SOAP constants - no changes
NS_SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS_XSD  = "http://www.w3.org/2001/XMLSchema"
NS_XSI  = "http://www.w3.org/2001/XMLSchema-instance"
NS_TEMP = "http://tempuri.org/"

ET.register_namespace("s", NS_SOAP)
ET.register_namespace("xsd", NS_XSD)
ET.register_namespace("xsi", NS_XSI)

# Your exact existing function - no changes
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
    logger.debug(f"Building SOAP XML for file: {file_name}, size: {file_size} bytes")
    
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
    print(f"user_name: {user_name}, status: {status}, data_source_id: {data_source_id}, added_by: {added_by}")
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
        logger.debug(f"Adding {len(metadata_entries)} metadata entries to SOAP XML")
        for kv in metadata_entries:
            entry = ET.SubElement(meta, T("MetaDataEntry"))
            ET.SubElement(entry, T("Key")).text   = kv.get("Key", "")
            ET.SubElement(entry, T("Value")).text = kv.get("Value", "")

    xml_bytes = ET.tostring(envelope, encoding="utf-8", xml_declaration=True)
    logger.debug(f"SOAP XML built successfully, size: {len(xml_bytes)} bytes")
    return xml_bytes