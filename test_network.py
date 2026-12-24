import requests
import os
from dotenv import load_dotenv
load_dotenv()
url = os.getenv("QDRANT_URL", "").rstrip("/") + "/healthz"
print(f"Testing connection to {url}...")

try:
    # force_no_proxy=True prevents Windows system proxy settings from interfering
    response = requests.get(url, timeout=10, proxies={"http": None, "https": None})
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.text}")
except requests.exceptions.ProxyError as e:
    print(f"❌ Proxy Error: Your system proxy is blocking this. {e}")
except requests.exceptions.ConnectTimeout as e:
    print(f"❌ Connection Timeout: Something is blocking Python's outbound traffic (Firewall/Antivirus). {e}")
except Exception as e:
    print(f"❌ Unexpected Error: {e}")