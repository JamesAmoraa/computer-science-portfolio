"""Run a brief, disposable dispatch workflow against a real local HTTP server."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import ProxyHandler, Request, build_opener

from queueguard import Queue, server_for

def demo():
    with TemporaryDirectory() as workspace, server_for(("127.0.0.1", 0), Queue(Path(workspace) / "demo.db")) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        def call(path, data=None, key=None):
            headers = {"Content-Type": "application/json"} if data is not None else {}
            if key:
                headers["Idempotency-Key"] = key
            endpoint = f"http://127.0.0.1:{server.server_port}{path}"
            req = Request(endpoint, json.dumps(data).encode() if data is not None else None, headers)
            with build_opener(ProxyHandler({})).open(req, timeout=5) as response:
                return response.status, json.load(response)
        try:
            shipment = {"shipment_id": "SHIP-001", "depot": "DAL-WEST"}
            with ThreadPoolExecutor(max_workers=4) as clients:
                submissions = list(clients.map(lambda _: call("/jobs", shipment, "dispatch-01"), range(4)))
                claims = list(clients.map(lambda _: call("/claim", {"lease_seconds": 60})[1]["job"], range(4)))
            leased = [job for job in claims if job]
            assert sorted(r[0] for r in submissions) == [200, 200, 200, 201]
            assert len({r[1]["id"] for r in submissions}) == 1
            assert len(leased) == 1
            job = leased[0]
            state = call(f"/jobs/{job['id']}/settle", {"token": job["token"], "success": True})[1]["state"]
            metrics = call("/metrics")[1]
            assert state == "done" and metrics["jobs"]["done"] == 1
            print("Four concurrent submissions -> one durable dispatch and three safe replays.")
            print("Four concurrent claimants -> one worker got the lease.")
            print("Final state:", state)
            print("On-call metrics:", json.dumps(metrics))
        finally:
            server.shutdown()
            worker.join()

if __name__ == "__main__":
    demo()
