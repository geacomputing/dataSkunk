# Import cdsapi for use in this module.
import cdsapi

# The coordinator reads these literal assignments without executing this file.
# Keep both values literal so discovery and validation remain safe.
dataset = "derived-era5-land-daily-statistics"
# CDS request parameters determine the requested fields, dates, and area.
# The coordinator derives the output filename from the dataset and date range.
request = {
    "variable": ["2m_dewpoint_temperature"],
    "year": "2025",
    "month": "09",
    "day": [
        "01", "02", "03",
        "04", "05", "06",
        "07", "08", "09",
        "10", "11", "12",
        "13", "14", "15"
    ],
    "daily_statistic": "daily_mean",
    "time_zone": "utc+00:00",
    "frequency": "1_hourly",
    "area": [90, -180, -90, 180]
}

# Direct execution also submits this request through cdsapi; normal project
# operation uses the coordinator instead, which tracks remote IDs and retries.
client = cdsapi.Client()
# Call client.retrieve(dataset, request).download to perform this step.
client.retrieve(dataset, request).download()
