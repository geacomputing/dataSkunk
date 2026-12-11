import cdsapi

dataset = "derived-utci-historical"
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

client = cdsapi.Client()
client.retrieve(dataset, request).download()
