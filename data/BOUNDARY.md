# USA coordinate validation boundary

`us_boundary.geojson` extracts the United States (`ADM0_A3=USA`) feature from Natural Earth's 1:50 million admin-0 countries dataset. Retrieved December 7, 2026 from the [Natural Earth repository](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_countries.geojson). Natural Earth data is [public domain](https://www.naturalearthdata.com/about/terms-of-use/).

This is a coarse land mask, used to reject obvious non-US coordinate inputs locally without an extra reverse-geocoding request. It includes Alaska and Hawaii. It is not a survey boundary: shoreline or border coordinates can be rejected. For such endpoints use an address; the geocoder's explicit US country result is then authoritative. This service targets the fifty states and DC, matching the fuel station state filter.
