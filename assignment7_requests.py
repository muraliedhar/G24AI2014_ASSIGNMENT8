#!/usr/bin/env python3
"""
assignment7_requests.py (fixed)
- usage: python data/assignment7_requests.py path/to/customers.csv
Reads CSV, inserts into Astra Data REST collection 'customers',
runs required queries, deletes a sample doc.
Requires environment variables:
 ASTRA_DB_API_ENDPOINT
 ASTRA_DB_APPLICATION_TOKEN
 ASTRA_KEYSPACE
"""
import os, sys, time, json
from typing import Any, Dict, List, Optional
import requests
import pandas as pd

ENDPOINT = os.environ.get("ASTRA_DB_API_ENDPOINT")
TOKEN = os.environ.get("ASTRA_DB_APPLICATION_TOKEN")
KEYSPACE = os.environ.get("ASTRA_KEYSPACE")
COLLECTION = "customers"
HEADERS = {"X-Cassandra-Token": TOKEN, "Content-Type": "application/json"}

def check_env():
    if not ENDPOINT or not TOKEN or not KEYSPACE:
        print("Missing ASTRA environment variables. Export ASTRA_DB_API_ENDPOINT, ASTRA_DB_APPLICATION_TOKEN and ASTRA_KEYSPACE")
        sys.exit(1)

def rest_url(path: str) -> str:
    return f"{ENDPOINT}{path}"

def to_native(v: Any) -> Any:
    """
    Convert numpy/pandas scalars and timestamps to Python native types
    """
    # pandas / numpy scalars commonly have .item()
    try:
        # pandas.Timestamp -> isoformat
        import pandas as _pd
        if isinstance(v, _pd.Timestamp):
            return v.isoformat()
    except Exception:
        pass

    # numpy/pandas scalar -> .item()
    if hasattr(v, "item"):
        try:
            val = v.item()
            # val may still be numpy types, try again simple conversions
            if isinstance(val, bytes):
                try:
                    return val.decode()
                except Exception:
                    return str(val)
            return val
        except Exception:
            pass

    # fallback: convert bytes to str, otherwise return as-is (json will fail if unsupported)
    if isinstance(v, (bytes, bytearray)):
        try:
            return v.decode()
        except Exception:
            return str(v)
    return v

def normalize_row(row: pd.Series) -> Dict[str, Any]:
    doc = {}
    for k, v in row.items():
        if pd.isna(v):
            continue
        key = str(k).strip()
        doc[key] = to_native(v)
    return doc

def insert_doc(doc: Dict[str, Any]) -> Optional[str]:
    url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections/{COLLECTION}")
    # ensure payload is JSON-serializable: safely dump then load
    try:
        payload = json.loads(json.dumps(doc, default=str))
    except Exception:
        payload = {k: str(v) for k, v in doc.items()}
    r = requests.post(url, headers=HEADERS, json=payload, timeout=30)
    if r.status_code in (200, 201):
        try:
            return r.json().get("documentId")
        except Exception:
            return None
    else:
        print("Insert failed:", r.status_code, r.text[:400])
        return None

def get_collections():
    url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections")
    return requests.get(url, headers={"X-Cassandra-Token": TOKEN}, timeout=20)

def get_doc_by_id(doc_id: str) -> Optional[Dict[str,Any]]:
    url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections/{COLLECTION}/{doc_id}")
    r = requests.get(url, headers={"X-Cassandra-Token": TOKEN}, timeout=20)
    return r.json() if r.status_code == 200 else None

def find_matching(field: str, value: Any, page_size=200) -> List[Dict[str,Any]]:
    # simple approach: fetch page and filter locally
    url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections/{COLLECTION}?page-size={page_size}")
    r = requests.get(url, headers={"X-Cassandra-Token": TOKEN}, timeout=30)
    matches = []
    if r.status_code == 200:
        data = r.json().get("data", [])
        target = str(value).strip().lower()
        for d in data:
            v = d.get(field)
            if v is not None and str(v).strip().lower() == target:
                matches.append(d)
    return matches

def delete_by_id(doc_id: str):
    url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections/{COLLECTION}/{doc_id}")
    r = requests.delete(url, headers={"X-Cassandra-Token": TOKEN}, timeout=20)
    return r.status_code, r.text
def query2(page_size: int = 200) -> List[Dict[str, Any]]:
    """
    Return documents where data.gender == 'MALE' and data.age in (25, 35).

    This will iterate pages until no more results. It returns the full
    document objects returned by Astra (each has keys like 'documentId' and 'data').
    """
    matches: List[Dict[str, Any]] = []
    # base url (we will append paging-state for subsequent pages)
    base_url = rest_url(f"/api/rest/v2/namespaces/{KEYSPACE}/collections/{COLLECTION}?page-size={page_size}")

    next_url = base_url
    while next_url:
        try:
            r = requests.get(next_url, headers={"X-Cassandra-Token": TOKEN}, timeout=30)
        except Exception as exc:
            print("query2: request error:", exc)
            break

        if r.status_code != 200:
            print("query2: request failed:", r.status_code, r.text[:400])
            break

        j = r.json()
        # Astra returns the documents in 'data'
        docs = j.get("data", [])
        for doc in docs:
            # document 'data' object contains the fields (age, gender, ...)
            data_obj = doc.get("data", {}) if isinstance(doc, dict) else {}
            # normalize gender and age safely
            gender = data_obj.get("gender")
            age = data_obj.get("age")

            # convert to native python types / strings, be defensive
            if gender is not None:
                try:
                    gender_s = str(gender).strip().upper()
                except Exception:
                    gender_s = ""
            else:
                gender_s = ""

            # age: try ints (handle numpy types)
            age_val = None
            if age is not None:
                try:
                    # if it's a float like 25.0, convert to int when safe
                    if hasattr(age, "item"):
                        age_candidate = age.item()
                    else:
                        age_candidate = age
                    # coerce string -> int if numeric
                    if isinstance(age_candidate, str) and age_candidate.isdigit():
                        age_val = int(age_candidate)
                    elif isinstance(age_candidate, (int,)):
                        age_val = age_candidate
                    elif isinstance(age_candidate, float) and age_candidate.is_integer():
                        age_val = int(age_candidate)
                    else:
                        # last resort try int()
                        age_val = int(age_candidate)
                except Exception:
                    age_val = None

            if gender_s == "MALE" and age_val in (25, 35):
                matches.append(doc)

        # handle paging-state for next page (Astra returns a 'nextPageState' in meta sometimes)
        # The DataStax Astra REST API uses 'page-state' query param sometimes; check response headers/body
        # We try a few common places: response JSON 'pageState' / 'nextPageState' / headers 'x-next-page-state'
        next_url = None
        # 1) JSON fields
        for key in ("pageState", "nextPageState", "nextPage", "page-state", "next_page_state"):
            val = j.get(key)
            if isinstance(val, str) and val.strip():
                next_url = base_url + "&page-state=" + val
                break
        # 2) headers (some setups send x-next-page-state)
        if not next_url:
            hdr = r.headers.get("x-next-page-state") or r.headers.get("x-page-state")
            if hdr:
                next_url = base_url + "&page-state=" + hdr

        # loop will exit when next_url is falsy
    return matches

def main():
    check_env()
    if len(sys.argv) < 2:
        print("Usage: python data/assignment7_requests.py path/to/customers.csv")
        sys.exit(1)
    csv_path = sys.argv[1]
    print("CSV path:", csv_path)

    r = get_collections()
    print("collections status:", r.status_code, r.text)

    df = pd.read_csv(csv_path)
    print("Loaded rows:", len(df))

    # safety cap (change if you want)
    max_rows = min(len(df), 500)
    print(f"Inserting rows (up to first {max_rows})...")

    inserted_ids = []
    for i in range(max_rows):
        doc = normalize_row(df.iloc[i])
        doc_id = insert_doc(doc)
        if doc_id:
            inserted_ids.append(doc_id)
        if (i+1) % 50 == 0:
            print(f"Inserted {i+1}/{max_rows}")
        # small throttle
        time.sleep(0.02)

    print(f"Inserted {len(inserted_ids)} documents. Example ids: {inserted_ids[:3]}")

    sample_id = inserted_ids[0] if inserted_ids else None
    if sample_id:
        print(f"\n=== Query 1: GET by id {sample_id} ===")
        print(json.dumps(get_doc_by_id(sample_id), indent=2))

    # try Query 2 based on columns
    cols = [c.lower() for c in df.columns]
    field = None
    for tryf in ("city","country"):
        if tryf in cols:
            field = tryf
            break

    sample_val = None
    if field:
        for v in df[field].tolist():
            if pd.notna(v) and str(v).strip() != "":
                sample_val = v
                break

    if field and sample_val:
        print(f"\n=== Query 2: find docs where {field} == '{sample_val}' ===")
        matched = find_matching(field, sample_val)
        print(f"Matched {len(matched)} (showing up to 10):")
        for d in matched[:10]:
            print(json.dumps(d, indent=2))
    else:
        print("\n=== Query 2: gender='MALE' and age in (25, 35) ===")
        q2_matches = query2(page_size=500)  # increase page-size for fewer requests if you want
        print(f"Matched {len(q2_matches)} documents. Showing up to 10:\n")
        for m in q2_matches[:10]:
            print(json.dumps(m, indent=2))

    if sample_id:
        print(f"\n=== Deleting sample id {sample_id} ===")
        code, text = delete_by_id(sample_id)
        print("Delete status:", code, "text:", text[:400])
        print("Verify (should be None or 404):", get_doc_by_id(sample_id))

    print("\nDone.")

if __name__ == "__main__":
    main()
