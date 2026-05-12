"""
Lava REST API Client — query SKU definitions from Lava and Liport.

Auth: Azure AD via MSAL Integrated Windows Authentication.
Requires: pip install msal requests truststore

Usage:
    python lava_client.py qdf Q9ET
    python lava_client.py qdfs-by-product 10047749
    python lava_client.py product-names
    python lava_client.py product-names --search "Granite Rapids"
    python lava_client.py bucket-matrix 10053348
    python lava_client.py bucket-matrix 10053348 --group NVL_S28C_A0_01H
"""

import argparse
import json
import os
import sys
import time

# Intel SSL inspection fix — must be before any network imports trigger connections
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import msal
import requests

# ── Azure AD config ──────────────────────────────────────────────────────────
TENANT_ID = "46c98d88-e344-4ed4-8496-4ed7712e255d"
CLIENT_ID = "1441a063-45e1-4e47-9479-f2461278c25e"
SCOPE = [f"api://{CLIENT_ID}/access_as_user"]
AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"

# ── Lava API config ─────────────────────────────────────────────────────────
BASE_URL = "https://lava-api.app.intel.com"

# ── Token cache (in-memory, survives across calls within same process) ───────
_token_cache = msal.SerializableTokenCache()
_CACHE_FILE = os.path.join(os.path.expanduser("~"), ".lava_token_cache.bin")

def _load_cache():
    if os.path.exists(_CACHE_FILE):
        _token_cache.deserialize(open(_CACHE_FILE, "r").read())

def _save_cache():
    if _token_cache.has_state_changed:
        with open(_CACHE_FILE, "w") as f:
            f.write(_token_cache.serialize())


def get_token() -> str:
    """Acquire a bearer token. Uses cached token if valid, otherwise interactive browser login."""
    _load_cache()
    app = msal.PublicClientApplication(
        CLIENT_ID, authority=AUTHORITY, token_cache=_token_cache,
    )

    # Try silent (cached) first — works after first login for ~90 min
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(SCOPE, account=accounts[0])
        if result and "access_token" in result:
            _save_cache()
            return result["access_token"]

    # Interactive browser login — Intel SSO makes this a single click
    print("Opening browser for Azure AD login (Intel SSO)...", file=sys.stderr)
    try:
        result = app.acquire_token_interactive(scopes=SCOPE)
        if "access_token" in result:
            _save_cache()
            return result["access_token"]
    except Exception as e:
        print(f"Interactive auth failed: {e}", file=sys.stderr)

    # Fallback: device code flow (works over SSH, headless, etc.)
    print("Trying device code flow...", file=sys.stderr)
    flow = app.initiate_device_flow(scopes=SCOPE)
    if "user_code" in flow:
        print(f"\n  {flow['message']}\n", file=sys.stderr)
        result = app.acquire_token_by_device_flow(flow)
        if "access_token" in result:
            _save_cache()
            return result["access_token"]

    raise RuntimeError(f"Auth failed: {result.get('error_description', result)}")


def _get(path: str, params: dict = None) -> dict | list:
    """GET request with Bearer auth."""
    token = get_token()
    resp = requests.get(
        f"{BASE_URL}{path}",
        params=params,
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )
    resp.raise_for_status()
    if resp.status_code == 204:
        return []
    return resp.json()


def _post(path: str, json_body=None, params: dict = None) -> dict | list:
    """POST request with Bearer auth."""
    token = get_token()
    resp = requests.post(
        f"{BASE_URL}{path}",
        json=json_body,
        params=params,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        timeout=60,
    )
    resp.raise_for_status()
    if resp.status_code == 204:
        return []
    return resp.json()


# ═════════════════════════════════════════════════════════════════════════════
# USE CASE 1: Look up a QDF — get all attributes for a SKU
# ═════════════════════════════════════════════════════════════════════════════

def lookup_qdf(qdf: str) -> list:
    """Get all line item data for a QDF (4-char identifier like Q9ET, L26V).

    Returns list of line items, each with collections of attributes
    (Line_Item_Data, Marketing, etc.).
    """
    return _get(f"/api/v2/line_items/qdf/{qdf.upper()}")


def lookup_qdf_summary(qdf: str) -> dict:
    """Get a compact summary of a QDF's key attributes."""
    items = lookup_qdf(qdf)
    if not items:
        return {"qdf": qdf, "error": "No data found"}

    summaries = []
    for item in items:
        summary = {
            "lineItemId": item.get("lineItemId"),
            "qdf": item.get("qdfSspec"),
            "source": item.get("source", "unknown"),
            "groups": item.get("lineItemGroups", []),
        }
        # Flatten all collections into one dict of attributes
        attrs = {}
        for coll in item.get("collections", []):
            for attr in coll.get("attributes", []):
                name = attr.get("displayName") or attr.get("attributeName")
                val = attr.get("attributeValue")
                if val is not None:
                    attrs[name] = val
        summary["attributes"] = attrs
        summaries.append(summary)

    return {"qdf": qdf.upper(), "lineItems": summaries}


# ═════════════════════════════════════════════════════════════════════════════
# USE CASE 2: List QDFs for a product (by PdmId)
# ═════════════════════════════════════════════════════════════════════════════

def qdfs_by_product(pdm_id: str) -> dict:
    """Get all QDFs (from Lava and Liport) for a given PdmId.

    Returns {"lavaQdfs": [...], "liportQdfs": [...]}
    """
    return _get(f"/api/v2/line_items/pdmId/qdfs_by_product/{pdm_id}")


# ═════════════════════════════════════════════════════════════════════════════
# USE CASE 3: Get product names — find PdmId from product name
# ═════════════════════════════════════════════════════════════════════════════

def product_names(search: str = None) -> list:
    """Get all product names and PdmIds. Optionally filter by search term.

    Returns list of {"variantName": "...", "productDataManagementId": "..."}
    """
    data = _get("/api/v2/product/product_data_management_name")
    if search:
        search_lower = search.lower()
        data = [p for p in data if search_lower in p.get("variantName", "").lower()]
    return data


# ═════════════════════════════════════════════════════════════════════════════
# USE CASE 4: Bucket matrix lookup
# ═════════════════════════════════════════════════════════════════════════════

def bucket_matrix(pdm_id: str, line_item_group: str = None) -> list:
    """Get bucket matrix data for a PdmId, optionally filtered by line item group.

    Returns list of bucket matrices with source, id, release name, revision, state.
    """
    params = {}
    if line_item_group:
        params["lineItemGroupName"] = line_item_group
    return _get(f"/api/v2/package/{pdm_id}/bucketmatrix", params=params)


def bucket_matrix_qdfs(bucket_matrix_id: str) -> list:
    """Get QDF-to-BOM groupings for a specific bucket matrix.

    Returns list of {qdf, buckets: [{bomGroup, boms: [...]}]}
    """
    return _get(f"/api/v2/bucketmatrix/{bucket_matrix_id}/qdfbomgroup")


def bucket_matrix_lineitems(bucket_matrix_id: str) -> list:
    """Get all line items from a bucket matrix.

    Returns list of {lineItemId, qdfSspec, publicLineItemId, pdmId}
    """
    return _get(f"/api/v2/bucketmatrix/{bucket_matrix_id}/lineitems")


# ═════════════════════════════════════════════════════════════════════════════
# CLI interface
# ═════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="Lava REST API Client")
    sub = parser.add_subparsers(dest="command", required=True)

    # qdf
    p_qdf = sub.add_parser("qdf", help="Look up a QDF")
    p_qdf.add_argument("qdf_code", help="4-char QDF (e.g., Q9ET)")
    p_qdf.add_argument("--full", action="store_true", help="Show full raw response")

    # qdfs-by-product
    p_qdfs = sub.add_parser("qdfs-by-product", help="List QDFs for a product")
    p_qdfs.add_argument("pdm_id", help="Product Data Management Id (e.g., 10047749)")

    # product-names
    p_prod = sub.add_parser("product-names", help="List/search product names")
    p_prod.add_argument("--search", "-s", help="Filter by name substring")

    # bucket-matrix
    p_bm = sub.add_parser("bucket-matrix", help="Get bucket matrix for a product")
    p_bm.add_argument("pdm_id", help="Product Data Management Id")
    p_bm.add_argument("--group", "-g", help="Filter by Line Item Group name")
    p_bm.add_argument("--qdfs", action="store_true", help="Also fetch QDF-BOM mappings")

    args = parser.parse_args()

    if args.command == "qdf":
        if args.full:
            data = lookup_qdf(args.qdf_code)
        else:
            data = lookup_qdf_summary(args.qdf_code)
        print(json.dumps(data, indent=2))

    elif args.command == "qdfs-by-product":
        data = qdfs_by_product(args.pdm_id)
        print(json.dumps(data, indent=2))

    elif args.command == "product-names":
        data = product_names(args.search)
        print(json.dumps(data, indent=2))

    elif args.command == "bucket-matrix":
        data = bucket_matrix(args.pdm_id, args.group)
        print(json.dumps(data, indent=2))
        if args.qdfs and data:
            for bm in data:
                bm_id = bm.get("bucketmatrixId")
                if bm_id:
                    print(f"\n--- QDF mappings for {bm.get('releaseName', bm_id)} ---")
                    qdf_data = bucket_matrix_qdfs(bm_id)
                    print(json.dumps(qdf_data, indent=2))


if __name__ == "__main__":
    main()
