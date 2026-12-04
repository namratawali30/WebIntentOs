from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import sys


BASE_URL = "http://127.0.0.1:8000/api"

if len(sys.argv) != 3:
    raise SystemExit(
        "Usage: python test_concurrent_execution.py "
        "<JWT_TOKEN> <WORKFLOW_ID>"
    )

TOKEN = sys.argv[1]
WORKFLOW_ID = sys.argv[2]


def send_execution_request() -> tuple[int, str]:
    request = Request(
        f"{BASE_URL}/executions/{WORKFLOW_ID}",
        method="POST",
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=120) as response:
            return response.status, response.read().decode()

    except HTTPError as exc:
        return exc.code, exc.read().decode()


with ThreadPoolExecutor(max_workers=2) as executor:
    futures = [
        executor.submit(send_execution_request)
        for _ in range(2)
    ]

    results = [
        future.result()
        for future in futures
    ]


for index, (status_code, body) in enumerate(results, start=1):
    print(f"\nRequest {index}: HTTP {status_code}")
    try:
        print(json.dumps(json.loads(body), indent=2))
    except json.JSONDecodeError:
        print(body)


status_codes = [result[0] for result in results]

if status_codes.count(409) == 1 and (
    status_codes.count(200) == 1
):
    print("\nPASS: Only one request executed successfully.")
else:
    print(
        "\nCHECK RESULT: Expected one HTTP 200 and one HTTP 409. "
        f"Received: {status_codes}"
    )
    raise SystemExit(1)