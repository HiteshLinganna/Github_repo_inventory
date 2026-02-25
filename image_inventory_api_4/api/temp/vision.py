from azure.cognitiveservices.vision.computervision import ComputerVisionClient
from msrest.authentication import CognitiveServicesCredentials

# Azure endpoint and key
endpoint = "https://azure-cognitive-mlta2.cognitiveservices.azure.com/"
key = "a51f69b3eaf04848bf51e43e8198fd1d"

# Create the Computer Vision client
client = ComputerVisionClient(endpoint, CognitiveServicesCredentials(key))

# Public image URL
image_url = "https://s4587.pcdn.co/wp-content/uploads/2013/08/Google-Search-Tips-and-Tricks-11-1024x521.png"

# Call the OCR API
read_response = client.read(image_url, raw=True)

# Get the operation location (URL with an ID at the end)
operation_location = read_response.headers["Operation-Location"]
operation_id = operation_location.split("/")[-1]

# Wait for the result
import time
while True:
    read_result = client.get_read_result(operation_id)
    if read_result.status not in ['notStarted', 'running']:
        break
    time.sleep(1)

# Print all detected text
if read_result.status == 'succeeded':
    for page in read_result.analyze_result.read_results:
        for line in page.lines:
            print(line.text)
