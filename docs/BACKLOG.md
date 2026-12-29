# Backlog

Not built. None of these appears as a button or menu in the portal.

**Needs a decision or access from the department**
- Live connections to UP Bhulekh, Bhu Naksha, AgriStack, Digital Crop Survey, India-WRIS and IMD. The REST connector is ready, but each needs an approved agreement, address and field mapping
- Real pilot canal data and approved SCADA rates
- Single sign-on
- A language model for free-form questions

**Functions**
- Download and processing of Sentinel-1/2 images. The classifier takes index values per parcel from a file prepared in other software
- MQTT connector (OPC UA, REST and CSV exist)
- GeoServer WMS/WFS sharing
- Water User Association grievances. The association sees its own outlet roster
- Failure prediction for assets, until enough history exists
- Forecast of demand from forecast weather. Future days use climatology
- Yield entry on screen, which the water productivity KPI needs
- Mutation and joint-holding entry on screen. Partition exists in the API; holders and shares can be imported
- Vector labels on the map, and drawing or editing canals on the map
- SCADA stage gates recorded as approvals

**Scale**
- State-wide volume is untested: 75,000 km of canals and several crore parcels need bulk loading outside the browser, table partitioning and a load test on production hardware
- One supply source per network. Canals fed from two sources are reported as an error
