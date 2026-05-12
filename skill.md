---
name: lava-query
description: Use when user asks to query Lava/Liport SKU data, look up a QDF, find QDFs for a product, search product names by PdmId, get bucket matrix data, or mentions the Lava REST API
---

# Lava REST API

## Overview

Lava is Intel's product data management system for SKU definitions. The REST API provides read access to SKU line items, QDF attributes, bucket matrices, and product metadata from both **Lava** (primary) and **Liport** (legacy) sources.

**Base URL:** `https://lava-api.app.intel.com`
**Swagger:** `https://lava-api.app.intel.com/index.html`
**Python client:** `~/.claude/skills/lava-query/lava_client.py`

**Auth:** Azure AD via interactive browser login (Intel SSO = single click). Token cached to `~/.lava_token_cache.bin` for ~90 min. Falls back to device code flow for headless environments.

**AGS privilege:** "Lava Reader" at goto.intel.com/ags (may also need "Lava Users" for programmatic access).

**Dependencies:** `pip install msal requests truststore`

## Quick Reference

| Command | What it does |
|---------|-------------|
| `python lava_client.py qdf Q9ET` | All attributes for QDF Q9ET |
| `python lava_client.py qdf Q9ET --full` | Raw API response (all collections) |
| `python lava_client.py qdfs-by-product 10047749` | List all QDFs for PdmId |
| `python lava_client.py product-names` | All product names + PdmIds |
| `python lava_client.py product-names -s "Granite Rapids"` | Search products by name |
| `python lava_client.py bucket-matrix 10053348` | Bucket matrices for PdmId |
| `python lava_client.py bucket-matrix 10053348 -g NVL_S28C_A0_01H` | Filter by line item group |
| `python lava_client.py bucket-matrix 10053348 --qdfs` | Include QDF-BOM mappings |

## Python API

```python
import sys
sys.path.insert(0, os.path.expanduser('~/.claude/skills/lava-query'))
from lava_client import (
    lookup_qdf,             # Returns raw line items for a QDF
    lookup_qdf_summary,     # Returns flattened attribute dict per QDF
    qdfs_by_product,        # Returns {lavaQdfs: [...], liportQdfs: [...]}
    product_names,          # Returns [{variantName, productDataManagementId}]
    bucket_matrix,          # Returns [{source, bucketmatrixId, releaseName, ...}]
    bucket_matrix_qdfs,     # Returns [{qdf, buckets: [{bomGroup, boms}]}]
    bucket_matrix_lineitems,# Returns [{lineItemId, qdfSspec, pdmId}]
)
```

## Key Concepts

- **PdmId** — Product Data Management Id (numeric, e.g., `10053348`). Central product key.
- **QDF** — 4-char SKU identifier (uppercase, starts with A/Q/R/L, e.g., `Q9ET`, `L26V`).
- **BOM** — 10-char encoded identifier: package(2) + type(1:2/4/8) + device(3) + DLCP(1) + site(1) + rev(1) + step(1).
- **Line Item** — SKU definition with collections of attributes (Line_Item_Data, Marketing, etc.).
- **Bucket Matrix** — Maps QDFs to BOM groups. Has releases with states (Release, Draft).
- **FlexBom** — Flexible BOM config with HRI, MRV, pass bins. Max 15 buckets.
- **Liport** — Legacy source. Some QDFs exist only in Liport, not Lava.

## All API Endpoints

### Bucket Matrix
| Method | Path | Parameters |
|--------|------|------------|
| GET | `/api/v2/package/{pdmId}/bucketmatrix` | `?lineItemGroupName=` (optional) |
| GET | `/api/v2/bucketmatrix/{id}/qdfbomgroup` | |
| GET | `/api/v2/bucketmatrix/{id}/lineitems` | |
| POST | `/api/v2/bucketmatrix/flexbom` | `?Path=` (optional); body: `{"BomList": [...]}` |

### Line Item Groups
| Method | Path | Parameters |
|--------|------|------------|
| GET | `/api/v2/package/{pdmIds}/line_item_groups_per_product` | |
| GET | `/api/v2/package/{pdmIds}/line_item_groups/{groupId}/line_items_meta_data` | |
| POST | `/api/v2/package/{pdmIds}/line_item_groups/{groupId}/line_items_data` | body: `["QDF1", "QDF2"]` |

### Line Items
| Method | Path | Parameters |
|--------|------|------------|
| GET | `/api/v2/line_items/qdf/{qdf}` | |
| GET | `/api/v2/line_items/pdmId/qdfs_by_product/{pdmId}` | |
| GET | `/api/v2/line_items/pdmId/{pdmId}` | |
| GET | `/api/v2/line_items/pdmId/lava/{pdmId}` | `?qdfs=X,Y` (required) |
| GET | `/api/v2/line_items/pdmId/liport/{pdmId}` | `?qdfs=X,Y` (required) |

### Product
| Method | Path | Parameters |
|--------|------|------------|
| GET | `/api/v2/product/GetProductDataManagementIdVariantIdMapping` | |
| GET | `/api/v2/product/product_data_management_name` | |
| GET | `/api/v2/package/{pdmId}/template` | `?templateId=` (optional) |
| POST | `/api/v2/package/templates` | body: `[{"PdmIds": [...], "TemplateId": "..."}]` |

## Common Problems

| Symptom | Cause | Fix |
|---------|-------|-----|
| `401 Unauthorized` | Token expired or missing AGS privilege | Re-run (auto-refreshes). Check "Lava Reader" in AGS |
| `403 Forbidden` | Insufficient permissions | Request "Lava Users" in AGS |
| `SSL error` | Intel proxy SSL inspection | Ensure `truststore` is installed and injected |
| `IWA failed` | Not on Intel domain network | Use VPN or device code fallback |
| `No data for QDF` | QDF not released or only in Liport | Try `qdfs_by_product` to check both sources |
| Empty response (204) | No matching data | Verify PdmId/QDF exists via `product-names` search |
