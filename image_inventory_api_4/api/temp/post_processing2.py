"""
Post-Processing Module for Two-Stage Detection Pipeline.
Combines Master + Submodel outputs and generates a detailed summary.

"""

import logging
from typing import List, Dict, Any, Optional
from collections import defaultdict

logger = logging.getLogger(__name__)


class DetectionPostProcessor:
    """Post-processor for combining and filtering detection results."""
    
    def __init__(self,
                 port_max_area: int = 50000,
                 slot_min_area: int = 80000,
                 port_aspect_min: float = 0.5,
                 port_aspect_max: float = 1.8,
                 slot_aspect_threshold: float = 2.5):
        """
        Initialize post-processor with classification thresholds.
        
        Args:
            port_max_area: Maximum area for port classification
            slot_min_area: Minimum area for slot classification  
            port_aspect_min: Minimum aspect ratio for ports
            port_aspect_max: Maximum aspect ratio for ports
            slot_aspect_threshold: Aspect ratio threshold for slots
        """
        self.port_max_area = port_max_area
        self.slot_min_area = slot_min_area
        self.port_aspect_min = port_aspect_min
        self.port_aspect_max = port_aspect_max
        self.slot_aspect_threshold = slot_aspect_threshold
        
        # Keywords for classification
        self.mgmt_keywords = ['MGMT', 'MANAGEMENT']
        self.power_keywords = ['POWER', 'PWR']
        self.excluded_slot_types = ['MGMT_SLOT', 'MGMT_PORT_CONTAINER', 'POWER_SLOT', 'FAN_SLOT']

    def calculate_dimensions(self, bbox: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate dimensions and metrics for bounding box."""
        # Handle different bbox formats
        x_min = bbox.get('x_min') or bbox.get('x1', 0)
        y_min = bbox.get('y_min') or bbox.get('y1', 0)
        x_max = bbox.get('x_max') or bbox.get('x2', 0)
        y_max = bbox.get('y_max') or bbox.get('y2', 0)
        
        width = x_max - x_min
        height = y_max - y_min
        area = width * height
        aspect_ratio = width / height if height > 0 else 1.0
        
        return {
            'width': width,
            'height': height,
            'area': area,
            'aspect_ratio': aspect_ratio
        }

    def is_port_by_name(self, name: str) -> bool:
        """Check if name matches port pattern (0-99 or 'UP')."""
        name_stripped = name.strip()
        
        if name_stripped.upper() == "UP":
            return True
        
        if name_stripped.isdigit():
            num = int(name_stripped)
            if 0 <= num <= 99:
                return True
        
        return False

    def classify_object(self, bbox: Dict[str, Any], name: str = "") -> str:
        """
        Classify object as PORT or SLOT based on dimensions and name.
        
        Args:
            bbox: Bounding box coordinates
            name: Object name for additional context
            
        Returns:
            'PORT' or 'SLOT'
        """
        name_upper = name.upper()
        
        # Special cases: containers/regions - treat as SLOT
        slot_keywords = ['MGMT', 'POWER', 'FAN', 'SLOT', 'BEARING']
        if any(kw in name_upper for kw in slot_keywords):
            return 'SLOT'
        
        # Plural "PORTS" indicates a container region
        if 'PORTS' in name_upper:
            return 'SLOT'
        
        # If name matches port pattern (0-99 or "UP"), classify as PORT
        if self.is_port_by_name(name):
            return 'PORT'
        
        dims = self.calculate_dimensions(bbox)
        area = dims['area']
        aspect_ratio = dims['aspect_ratio']
        width = dims['width']
        height = dims['height']
        
        # Rule 1: Very large areas are slots
        if area > self.slot_min_area:
            return 'SLOT'
        
        # Rule 2: Extreme aspect ratios suggest slots/containers
        if aspect_ratio > self.slot_aspect_threshold or aspect_ratio < (1/self.slot_aspect_threshold):
            return 'SLOT'
        
        # Rule 3: Small areas with normal aspect ratio are ports
        if area <= self.port_max_area:
            if self.port_aspect_min <= aspect_ratio <= self.port_aspect_max:
                return 'PORT'
            else:
                return 'SLOT'
        
        # Rule 4: Medium areas with reasonable dimensions are ports
        max_port_dimension = 250
        if width <= max_port_dimension and height <= max_port_dimension:
            if self.port_aspect_min <= aspect_ratio <= self.port_aspect_max:
                return 'PORT'
        
        return 'SLOT'

    def classify_slot_subtype(self, name: str) -> str:
        """
        Classify slot subtype based on name keywords.
        
        Args:
            name: Object name
            
        Returns:
            Slot type string
        """
        name_upper = name.upper()
        
        # MGMT Ports container
        if 'MGMT' in name_upper and 'PORT' in name_upper:
            return 'MGMT_PORT_CONTAINER'
        
        if any(kw in name_upper for kw in self.mgmt_keywords):
            return 'MGMT_SLOT'
        elif any(kw in name_upper for kw in self.power_keywords):
            return 'POWER_SLOT'
        elif 'FAN' in name_upper:
            return 'FAN_SLOT'
        elif 'TRAFFIC' in name_upper and 'BEARING' in name_upper:
            return 'TRAFFIC_BEARING_SLOT'
        else:
            return 'TRAFFIC_BEARING_SLOT'

    def is_bbox_inside(self, inner_bbox: Dict, outer_bbox: Dict, tolerance: int = 10) -> bool:
        """Check if inner bounding box is inside outer bounding box."""
        inner_x_min = inner_bbox.get('x_min') or inner_bbox.get('x1', 0)
        inner_y_min = inner_bbox.get('y_min') or inner_bbox.get('y1', 0)
        inner_x_max = inner_bbox.get('x_max') or inner_bbox.get('x2', 0)
        inner_y_max = inner_bbox.get('y_max') or inner_bbox.get('y2', 0)
        
        outer_x_min = outer_bbox.get('x_min') or outer_bbox.get('x1', 0)
        outer_y_min = outer_bbox.get('y_min') or outer_bbox.get('y1', 0)
        outer_x_max = outer_bbox.get('x_max') or outer_bbox.get('x2', 0)
        outer_y_max = outer_bbox.get('y_max') or outer_bbox.get('y2', 0)
        
        return (inner_x_min >= outer_x_min - tolerance and
                inner_y_min >= outer_y_min - tolerance and
                inner_x_max <= outer_x_max + tolerance and
                inner_y_max <= outer_y_max + tolerance)

    def _extract_predictions(self, aml_result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Extract predictions from AML result, handling nested 'result.predictions' wrapper.
        
        Args:
            aml_result: Raw AML response
            
        Returns:
            List of prediction dictionaries
        """
        if not aml_result:
            return []
        
        # Handle nested result.predictions format from AML
        if 'result' in aml_result and isinstance(aml_result['result'], dict):
            return aml_result['result'].get('predictions', [])
        
        # Direct predictions array
        return aml_result.get('predictions', [])

    def _get_image_shape(self, aml_result: Dict[str, Any]) -> Dict[str, int]:
        """Extract image shape from AML result."""
        if not aml_result:
            return {'width': 0, 'height': 0}
        
        # Handle nested result format
        if 'result' in aml_result and isinstance(aml_result['result'], dict):
            shape = aml_result['result'].get('image_shape', {})
            return {'width': shape.get('width', 0), 'height': shape.get('height', 0)}
        
        shape = aml_result.get('image_shape', {})
        return {'width': shape.get('width', 0), 'height': shape.get('height', 0)}

    def _standardize_bbox(self, bbox: Dict[str, Any]) -> Dict[str, Any]:
        """Convert bbox to standard format with type: rectangle."""
        return {
            'type': 'rectangle',
            'x_min': int(bbox.get('x_min') or bbox.get('x1', 0)),
            'y_min': int(bbox.get('y_min') or bbox.get('y1', 0)),
            'x_max': int(bbox.get('x_max') or bbox.get('x2', 0)),
            'y_max': int(bbox.get('y_max') or bbox.get('y2', 0))
        }

    def combine_and_filter(self, 
                           master_result: Dict[str, Any], 
                           submodel_result: Optional[Dict[str, Any]],
                           device_name: str,
                           file_name: str = "image.jpg") -> Dict[str, Any]:
        """
        Combine Master + Submodel outputs, filter, and generate a detailed summary.
        
        
        Args:
            master_result: Output from master model (device + ports)
            submodel_result: Output from submodel (slots), can be None
            device_name: Detected device name
            file_name: Original image file name
            
        Returns:
            Filtered and combined result with summary 
        """
        logger.info(f"Post-processing results for device: {device_name}")
        
        # --- Step 1: Extract and Combine Predictions ---
        master_predictions = self._extract_predictions(master_result)
        submodel_predictions = self._extract_predictions(submodel_result) if submodel_result else []
        all_predictions = master_predictions + submodel_predictions
        
        # Get image shape from master result
        image_shape = self._get_image_shape(master_result)
        
        # --- Step 2: First Pass - Classify all objects and build annotations ---
        annotations = []
        all_slots = []
        all_ports = []
        slot_details = defaultdict(lambda: {
            'count': 0,
            'ports': [],
            'ports_count': 0,
            'port_type_counts': defaultdict(int),
            'bbox': None,
            'type': 'SLOT',
            'all_bboxes': []
        })
        
        annotation_id = 0
        
        # First pass: classify and categorize all predictions
        for pred in all_predictions:
            annotation_id += 1
            name = pred.get('class_name', 'Unknown')
            bbox = pred.get('bbox', {})
            confidence = pred.get('confidence', 0)
            
            # Standardize bbox format
            bbox_std = self._standardize_bbox(bbox)
            
            # Create annotation entry
            annotation = {
                'annotation_id': annotation_id,
                'class_name': name,
                'confidence': confidence,
                'bbox': bbox_std
            }
            annotations.append(annotation)
            
            obj_class = self.classify_object(bbox_std, name)
            
            if obj_class == 'SLOT':
                slot_type = self.classify_slot_subtype(name)
                all_slots.append({
                    'name': name,
                    'type': slot_type,
                    'bbox': bbox_std,
                    'confidence': confidence
                })
                slot_details[name]['count'] += 1
                slot_details[name]['type'] = slot_type
                slot_details[name]['all_bboxes'].append(bbox_std)
                if slot_details[name]['bbox'] is None:
                    slot_details[name]['bbox'] = bbox_std
            else: # PORT
                all_ports.append({
                    'name': name,
                    'bbox': bbox_std,
                    'type': 'PORT',
                    'confidence': confidence
                })

        # --- Step 3: Second Pass - Map ports to their innermost slots ---
        port_counted = set()  # To avoid double-counting a single physical port
        
        for port in all_ports:
            port_name = port['name']
            port_bbox = port['bbox']
            port_instance_key = f"{port_name}_{port_bbox['x_min']}_{port_bbox['y_min']}"

            containing_slots = [s for s in all_slots if self.is_bbox_inside(port_bbox, s['bbox'])]
            
            innermost_slot = None
            if containing_slots:
                # Find the slot that isn't a parent to any other containing slot
                for slot in containing_slots:
                    is_parent = False
                    for other_slot in containing_slots:
                        if slot['name'] != other_slot['name'] and self.is_bbox_inside(other_slot['bbox'], slot['bbox']):
                            is_parent = True
                            break
                    if not is_parent:
                        innermost_slot = slot
                        break
                # If no definitive innermost found (e.g., overlapping), default to first one
                if not innermost_slot:
                    innermost_slot = containing_slots[0]

            if innermost_slot and port_instance_key not in port_counted:
                slot_name = innermost_slot['name']
                
                # Update counts for the containing slot
                slot_details[slot_name]['ports_count'] += 1
                slot_details[slot_name]['port_type_counts'][port_name] += 1
                if port_name not in slot_details[slot_name]['ports']:
                    slot_details[slot_name]['ports'].append(port_name)
                
                port_counted.add(port_instance_key)
        
        # --- Step 4: Finalize Slot Types and Build Detailed Summary ---
        slots_summary = {}
        for slot_name, details in slot_details.items():
            # Format ports as ["PortName: count"]
            ports_with_counts = [f"{port_name}: {details['port_type_counts'][port_name]}" 
                                 for port_name in sorted(details['ports'])]
            
            slots_summary[slot_name] = {
                'count': details['count'],
                'type': details['type'],
                'ports_count': details['ports_count'],
                'ports': ports_with_counts
            }

        # Calculate all the new summary statistics
        mgmt_ports_count = sum(1 for details in slot_details.values() if details['type'] == 'MGMT_PORT_CONTAINER')
        mgmt_ports_ports_count = sum(details['ports_count'] for details in slot_details.values() if details['type'] == 'MGMT_PORT_CONTAINER')

        mgmt_slot_count = sum(1 for details in slot_details.values() if details['type'] == 'MGMT_SLOT')
        mgmt_slot_ports_count = sum(details['ports_count'] for details in slot_details.values() if details['type'] == 'MGMT_SLOT')

        power_slot_count = sum(1 for details in slot_details.values() if details['type'] == 'POWER_SLOT')
        power_slot_ports_count = sum(details['ports_count'] for details in slot_details.values() if details['type'] == 'POWER_SLOT')

        fan_slot_count = sum(1 for details in slot_details.values() if details['type'] == 'FAN_SLOT')
        fan_slot_ports_count = sum(details['ports_count'] for details in slot_details.values() if details['type'] == 'FAN_SLOT')

        traffic_bearing_slot_count = sum(1 for details in slot_details.values() if details['type'] == 'TRAFFIC_BEARING_SLOT')
        traffic_bearing_slot_ports_total = sum(details['ports_count'] for details in slot_details.values() if details['type'] == 'TRAFFIC_BEARING_SLOT')

        # --- Step 5: Construct Final Output ---
        final_result = {
            'image': {
                'file_name': file_name,
                'width': image_shape['width'],
                'height': image_shape['height']
            },
            'annotations': annotations,
            'summary': {
                'device_name': device_name,
                'classification_method': 'dimension_based_on_yolo_output',
                'slots': slots_summary,
                'number_of_MGMT_Ports': mgmt_ports_count,
                'number_of_ports_in_MGMT_Ports': mgmt_ports_ports_count,
                'number_of_MGMT_SLOT': mgmt_slot_count,
                'number_of_ports_in_MGMT_SLOT': mgmt_slot_ports_count,
                'number_of_POWER_SLOT': power_slot_count,
                'number_of_ports_in_POWER_SLOT': power_slot_ports_count,
                'number_of_FAN_SLOT': fan_slot_count,
                'number_of_ports_in_FAN_SLOT': fan_slot_ports_count,
                'number_of_TRAFFIC_BEARING_SLOT': traffic_bearing_slot_count,
                'number_of_ports_in_TRAFFIC_BEARING_SLOT': traffic_bearing_slot_ports_total,
                'total_ports_in_device': len(all_ports)
            }
        }
        
        logger.info(f"Post-processing complete. Found {traffic_bearing_slot_ports_total} traffic-bearing ports.")
        
        return final_result