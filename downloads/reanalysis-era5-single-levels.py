# Import cdsapi for use in this module.
import cdsapi

# The coordinator reads these literal assignments without executing this file.
# Keep both values literal so discovery and validation remain safe.
dataset = 'reanalysis-era5-single-levels'
# CDS request parameters determine the requested fields, dates, and area.
# The coordinator derives the output filename from the dataset and date range.
request = {'product_type': ['reanalysis'],
 'variable': ['10m_u_component_of_wind', '10m_v_component_of_wind'],
 'year': ['2025'],
 'month': ['09'],
 'day': ['11', '12', '13'],
 'time': ['00:00',
          '01:00',
          '02:00',
          '03:00',
          '04:00',
          '05:00',
          '06:00',
          '07:00',
          '08:00',
          '09:00',
          '10:00',
          '11:00',
          '12:00',
          '13:00',
          '14:00',
          '15:00',
          '16:00',
          '17:00',
          '18:00',
          '19:00',
          '20:00',
          '21:00',
          '22:00',
          '23:00'],
 'data_format': 'netcdf',
 'download_format': 'unarchived',
 'area': [42.25, 25.75, 28.5, 40.75]}

# Direct execution also submits this request through cdsapi; normal project
# operation uses the coordinator instead, which tracks remote IDs and retries.
client = cdsapi.Client()
# Call client.retrieve(dataset, request).download to perform this step.
client.retrieve(dataset, request).download()
