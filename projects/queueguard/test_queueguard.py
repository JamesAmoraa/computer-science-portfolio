import concurrent.futures
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from queueguard import Queue, server_for

class QueueHttpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "test.sqlite3"
        self.now = 1_000.0
        self.start()

    def start(self):
        self.server = server_for(("127.0.0.1", 0), Queue(self.db, lambda: self.now))
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def request(self, path, body=None, key=None, raw=None):
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if key:
            headers["Idempotency-Key"] = key
        req = Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=data, headers=headers)
        op = build_opener(ProxyHandler({}))
        try:
            response = op.open(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(len(response.headers["X-Request-ID"]), 32)
            return response.code, json.load(response)

    def submit(self, key="dispatch-01", shipment="S-029"):
        return self.request("/jobs", {"shipment_id": shipment, "depot": "DAL-2"}, key=key)

    def claim(self, seconds=30):
        code, value = self.request("/claim", {"lease_seconds": seconds})
        self.assertEqual(code, 200)
        return value["job"]

    def settle(self, job, success=True):
        return self.request(f"/jobs/{job['id']}/settle", {"token": job["token"], "success": success})

    def test_concurrent_replays_create_exactly_one_job(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as clients:
            results = list(clients.map(lambda _: self.submit(), range(6)))
        self.assertEqual(sorted(code for code, _ in results), [200] * 5 + [201])
        self.assertEqual(len({res["id"] for _, res in results}), 1)
        self.assertEqual(self.submit(shipment="S-030")[0], 409)

    def test_concurrent_workers_cannot_claim_the_same_job(self):
        self.assertEqual(self.submit()[0], 201)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as clients:
            results = list(clients.map(lambda _: self.claim(), range(6)))
        self.assertEqual(sum(job is not None for job in results), 1)

    def test_retry_backoff_and_dead_letter(self):
        self.submit()
        first = self.claim()
        self.assertEqual(self.settle(first, False)[1]["available_at"], 1002)
        self.assertIsNone(self.claim())
        self.now += 2
        second = self.claim()
        self.assertEqual(self.settle(second, False)[1]["available_at"], 1006)
        self.now += 4
        third = self.claim()
        self.assertEqual(third["attempts"], 3)
        self.assertEqual(self.settle(third, False)[1]["state"], "dead")
        self.assertEqual(self.request("/metrics")[1]["jobs"]["dead"], 1)

    def test_crash_recovery_uses_fresh_token_and_rejects_stale_worker(self):
        self.submit()
        first = self.claim(5)
        self.now += 5
        self.assertEqual(self.settle(first)[0], 409)
        second = self.claim(5)
        self.assertEqual(first["id"], second["id"])
        self.assertNotEqual(first["token"], second["token"])
        self.assertEqual(self.settle(first)[0], 409)
        self.assertEqual(self.settle(second)[1]["state"], "done")
        result = self.request(f"/jobs/{second['id']}")[1]
        self.assertNotIn("token", result)

    def test_exhausted_worker_crashes_are_reconciled_on_metrics(self):
        self.submit()
        for _ in range(3):
            self.assertIsNotNone(self.claim(1))
            self.now += 1
        metrics = self.request("/metrics")[1]
        self.assertEqual(metrics["jobs"], {"queued":0, "leased":0, "done":0, "dead":1})
        self.assertIsNone(metrics["oldest_ready_seconds"])

    def test_restart_preserves_pending_jobs_and_idempotency(self):
        job = self.submit()[1]
        self.stop()
        self.start()
        code, replay = self.submit()
        self.assertEqual((code,replay["id"]), (200,job["id"]))
        self.assertEqual(self.claim()["id"],job["id"])

    def test_metrics_measure_ready_not_scheduled_retry(self):
        self.submit()
        self.now += 7
        self.assertEqual(self.request("/metrics")[1]["oldest_ready_seconds"],7)
        self.settle(self.claim(), False)
        self.assertIsNone(self.request("/metrics")[1]["oldest_ready_seconds"])

    def test_validation_health_and_not_found(self):
        self.assertEqual(self.request("/health"),(200,{"status":"ok"}))
        self.assertEqual(self.request("/not-a-route")[0],404)
        self.assertEqual(self.request("/claim",{"lease_seconds":True})[0],400)
        self.assertEqual(self.request("/jobs",{"shipment_id":"S-1","depot":"DAL"})[0],400)
        self.assertEqual(self.request("/claim",raw=b"bad")[0],400)
        self.assertEqual(self.request("/claim",raw=b" " * 4097)[0],413)
        self.assertEqual(self.request("/jobs/" + "0"*32)[0],404)

if __name__ == "__main__":
    unittest.main()
