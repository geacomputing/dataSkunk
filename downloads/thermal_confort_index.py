# Import cdsapi for use in this module.
import cdsapi

# The coordinator reads these literal assignments without executing this file.
# Keep both values literal so discovery and validation remain safe.
dataset = "derived-utci-historical"
# CDS request parameters determine the requested fields, dates, and area.
# The coordinator derives the output filename from the dataset and date range.
request = {
    "product_type": "consolidated_dataset",
    "variable": ["universal_thermal_climate_index"],
    "version": "1_1",
    "year": ["1993"],
    "month": ["09"],
    "day": [
        "09", "10", "11",
        "12"
    ],
    "area": [90, -180, -60, 180]
}

# Direct execution also submits this request through cdsapi; normal project
# operation uses the coordinator instead, which tracks remote IDs and retries.
client = cdsapi.Client()
# Call client.retrieve(dataset, request).download to perform this step.
client.retrieve(dataset, request).download()
