import os, requests, json, sys

endpoint = os.environ.get("ASTRA_DB_API_ENDPOINT")
token = os.environ.get("ASTRA_DB_APPLICATION_TOKEN")
ks = os.environ.get("ASTRA_KEYSPACE")

if not (endpoint and token and ks):
    print("Missing one of endpoint/token/keyspace", endpoint, bool(token), ks)
    sys.exit(1)

url = f"{endpoint}/api/rest/v2/namespaces/{ks}/collections/customers"
headers = {"X-Cassandra-Token": token, "Content-Type": "application/json"}
payload = {"name": "py-test", "sample": 1}
r = requests.post(url, headers=headers, json=payload, timeout=20)
print("status:", r.status_code)
print("text:", r.text[:1000])
