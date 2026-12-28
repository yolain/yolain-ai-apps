"""Offline behavior checks. No account, keychain, browser or network required."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mirror as m
import aigate

ID = "1177994494444830720"
PATH = "工作室/图像.json"
HOST = "demo.region1.waas.aigate.cc"
ROW = dict(
    instanceId=ID,
    areaName="华东一区",
    skuName="Demo",
    count=1,
    imageId="1185544594928574464",
    imageType="2",
    operationStatus="2",
    instanceUtilList=[
        dict(port=8188, host=HOST, httpType="1", password="redacted-test")
    ],
)
GRAPH = {
    "1": {"class_type": "LoadImage", "inputs": {"image": "orig.png"}},
    "2": {
        "class_type": "SaveImage",
        "inputs": {"images": ["1", 0], "filename_prefix": "test"},
    },
}
SKU = dict(areaName="华东一区", skuName="Demo", price="199", maxGpuCount=2)
NEW = ["ensure", "--area", "华东一区", "--sku", "Demo"]


class Transport(unittest.TestCase):
    def test_missing_compute_key_stops_before_request(self):
        with (
            patch.object(aigate, "MIRROR", True),
            patch.object(aigate, "ACCOUNT", "aigate-waas"),
            patch.object(aigate, "credential", return_value=None) as get,
            patch.object(m, "read_token", aigate.read_token),
            patch.object(m, "request") as request,
        ):
            with self.assertRaisesRegex(ValueError, "mirror auth setup"):
                aigate.auth("verify")
            get.assert_called_once_with("get_password")
            request.assert_not_called()

    def test_service_accounts(self):
        for args, account in [
            (["auth", "check"], "aigate"),
            (["mirror", "auth", "check"], "aigate-waas"),
        ]:
            with (
                patch.object(sys, "argv", ["aigate.py", *args]),
                patch.object(sys, "path", sys.path.copy()),
                patch.object(aigate, "use_native_runtime"),
                patch.object(aigate, "MIRROR", False),
                patch.object(aigate, "ACCOUNT", "aigate"),
                patch.object(aigate, "TOKEN_KIND", "工作流"),
                patch.object(aigate, "TOKEN_HELP", ""),
                patch.object(m, "read_token"),
                patch.object(
                    aigate,
                    "auth",
                    side_effect=lambda _: self.assertEqual(aigate.ACCOUNT, account),
                ),
            ):
                aigate.main()

    def test_invalid_override_never_written(self):
        with (
            patch.object(aigate, "MIRROR", True),
            patch.object(aigate, "token_dialog", return_value="invalid"),
            patch.object(aigate, "credential") as store,
            patch.object(m, "request", return_value={"code": 1, "data": None}) as req,
        ):
            with self.assertRaises(ValueError):
                aigate.auth("setup")
            self.assertEqual(req.call_args.args[2], "invalid")
            store.assert_not_called()

    def test_request_encoding_and_isolation(self):
        with (
            patch.object(m.http.client, "HTTPSConnection") as connection,
            patch.object(m, "read_token", return_value="dummy"),
        ):
            client = connection.return_value
            client.getresponse.return_value.status = 200
            client.getresponse.return_value.read.return_value = (
                b'{"code":0,"data":{},"ok":true}'
            )
            m.cloud("start", {"imageId": 1185544594928574464, "imageType": "2"})
            method, route, body, headers = client.request.call_args.args
            self.assertEqual((method, route), ("POST", "/api/openapi/instance/start"))
            self.assertEqual(json.loads(body)["imageId"], 1185544594928574464)
            self.assertEqual(headers["Authorization"], "Bearer dummy")
            with self.assertRaises(ValueError):
                m.request(
                    "https://" + HOST + "/api/openapi/instance/get", token="dummy"
                )
            client.getresponse.return_value.status = 302
            with self.assertRaisesRegex(ValueError, "302"):
                m.cloud("open", instanceId=ID)
            self.assertEqual(client.request.call_count, 2)


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = io.StringIO()
        self.rows = [ROW]
        self.st = "2"
        self.ops = []
        self.posts = []
        self.graph = GRAPH
        self.clock = 0
        self.calls = []
        for cm in (
            patch.object(m, "STATE", self.root),
            patch.object(m, "PENDING", self.root / "guard"),
            patch.object(m, "read_token", return_value="test-only"),
            patch.object(m, "request", self.fake),
            patch.object(m.time, "monotonic", side_effect=lambda: self.clock),
            patch.object(m.time, "sleep", side_effect=self.advance),
            contextlib.redirect_stdout(self.out),
            contextlib.redirect_stderr(self.out),
        ):
            cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)

    def advance(self, seconds):
        self.assertGreater(seconds, 0)
        self.clock += seconds

    def fake(self, url, body=None, token=None, **kw):
        self.calls.append((self.clock, url, kw.get("timeout")))
        if url.startswith("https://waas.aigate.cc/api/openapi/"):
            self.assertEqual(token, "test-only")
            op = url.split("?")[0].split("/")[-1]
            self.ops.append(op)
            if op == "page" and not url.endswith("/image/page"):
                self.assertIsNone(body.get("operationStatus"))
                self.assertEqual(body["pageSize"], 20)
                i = (body["current"] - 1) * 20
                data = dict(records=self.rows[i : i + 20], total=len(self.rows))
            elif op == "get":
                data = self.rows[-1]
            elif op == "status":
                data = self.st
            elif op == "skuList":
                data = [SKU]
            elif url.endswith("/image/page"):
                data = dict(
                    total=1,
                    records=[
                        dict(
                            worksId="1185544594928574464",
                            imageVersion="v1.3.0",
                            status="1",
                            imageChargeInfo={"chargeType": "0"},
                            name=m.IMAGE_NAME,
                            areaName=SKU["areaName"],
                            imageType="2",
                        )
                    ],
                )
            elif op == "start":
                self.assertEqual(body["imageId"], 1185544594928574464)
                self.assertEqual(body["imageType"], "2")
                if self.st == "timeout":
                    raise TimeoutError
                data = dict(ROW, operationStatus=self.st)
                self.rows.append(data)
            elif op in ("open", "close", "restart", "release"):
                data = None
                self.st = "2"
            else:
                self.fail(op)
            return dict(code=0, data=data, ok=True)
        self.assertIsNone(token)
        self.assertTrue(url.startswith("https://" + HOST + "/"))
        path = url.split("/api/")[-1]
        if body is not None:
            self.posts.append((path, body))
        if path == "system_stats":
            return {"system": {}, "devices": []}
        if path.startswith("userdata?"):
            return [{"path": PATH}, "ignore.txt"]
        if path.startswith("userdata/workflows%2F"):
            return json.loads(json.dumps(self.graph))
        if path == "object_info":
            return {"LoadImage": {}, "SaveImage": {}}
        if path == "upload/image":
            return dict(name="new.png")
        if path == "prompt":
            return dict(prompt_id="test-1")
        if path == "history/test-1":
            return {
                "test-1": dict(
                    status=dict(completed=True, status_str="success"),
                    outputs={
                        "2": {"images": [dict(filename="结果.png", type="output")]}
                    },
                )
            }
        self.fail(path)

    def test_later_page_reuse(self):
        self.rows = [
            dict(ROW, instanceId=str(i), imageId="3", imageType="3") for i in range(20)
        ] + [ROW]
        m.main(NEW + ["--apply"])
        self.assertEqual(self.ops[:2], ["page", "page"])
        self.assertNotIn("start", self.ops)
        self.assertIn(PATH, self.out.getvalue())
        self.assertNotIn("redacted-test", self.out.getvalue())

    def test_multiple_or_unknown(self):
        self.rows.append(dict(ROW, instanceId="7"))
        with self.assertRaises(ValueError):
            m.main(NEW + ["--apply"])
        self.rows.pop()
        self.st = "61"
        with self.assertRaises(ValueError):
            m.main(NEW + ["--apply"])
        self.assertNotIn("start", self.ops)

    def test_off(self):
        for self.st in ("22", "26"):
            m.main(["ensure"])
            self.assertEqual(self.ops[-1], "status")
            m.main(["ensure", "--apply"])
        self.assertEqual(self.ops.count("open"), 2)
        self.assertNotIn("start", self.ops)

    def test_market_id_cannot_be_used_for_start(self):
        self.rows = []
        with patch.object(m, "MARKET_ID", 1185544594928574464):
            with self.assertRaisesRegex(ValueError, "worksId"):
                m.main(NEW + ["--apply"])
        self.assertNotIn("start", self.ops)

    def test_create_once(self):
        self.rows = []
        m.main(NEW)
        self.assertNotIn("start", self.ops)
        m.main(NEW + ["--apply"])
        m.main(NEW + ["--apply"])
        self.assertEqual(self.ops.count("start"), 1)
        self.assertFalse(m.PENDING.exists())

    def test_timeout_lock(self):
        self.rows = []
        self.st = "timeout"
        for _ in range(2):
            with self.assertRaises(ValueError):
                m.main(NEW + ["--apply"])
        self.assertEqual(self.ops.count("start"), 1)
        self.assertTrue(m.PENDING.exists())

    def test_starting(self):
        self.st = "9"
        with self.assertRaisesRegex(ValueError, ID):
            m.main(NEW + ["--apply", "--timeout", "0"])
        self.assertNotIn("start", self.ops)
        self.assertNotIn("open", self.ops)

    def test_ready_after_gateway(self):
        with (
            patch.object(m, "status", side_effect=["8", "13", "2"]) as state,
            patch.object(
                m.Comfy,
                "call",
                side_effect=[
                    m.Retry("502"),
                    m.Retry("503"),
                    {"system": {}, "devices": []},
                    [PATH],
                ],
            ),
        ):
            c, paths = m.ready(ID, 60)
            self.assertEqual(state.call_count, 3)
            self.assertEqual(self.clock, 45)
            self.assertIn(PATH, paths)
            self.assertEqual(c.base, "https://" + HOST + "/api")

    def test_immediate_discovery(self):
        m.main(["workflows", ID])
        self.assertEqual(self.ops, ["status", "get"])
        self.assertEqual(self.clock, 0)
        self.assertIn(PATH, self.out.getvalue())

    def test_ensure_reuses_status(self):
        m.main(["ensure", "--apply"])
        self.assertEqual(self.ops, ["page", "status", "get"])
        self.assertEqual(self.clock, 0)

    def test_five_minute_limit(self):
        self.st = "9"
        for cmd in (["ensure", "--apply"], ["workflows", ID]):
            self.clock = 0
            self.calls.clear()
            with self.assertRaisesRegex(ValueError, ID):
                m.main(cmd)
            times = [t for t, url, _ in self.calls if "/status?" in url]
            self.assertEqual(times, [0, 5, *range(15, 300, 15)])
            self.assertEqual(self.clock, 300)
        self.assertNotIn("get", self.ops)

    def test_no_request_after_deadline(self):
        self.st = "8"
        with self.assertRaisesRegex(ValueError, ID):
            m.main(["workflows", ID, "--timeout", "7"])
        self.assertEqual([(t, cap) for t, url, cap in self.calls], [(0, 7), (5, 2)])
        self.assertEqual(self.clock, 7)

    def test_directory_retries_only(self):
        with patch.object(
            m.Comfy, "files", side_effect=[m.Retry("503"), m.Retry("503"), [PATH]]
        ) as files:
            m.main(["workflows", ID])
        self.assertEqual(files.call_count, 3)
        self.assertEqual(self.clock, 15)
        self.assertEqual(self.ops, ["status", "get"])
        self.assertEqual(
            sum(url.endswith("system_stats") for _, url, _ in self.calls), 1
        )

    def test_one_probe_per_round_and_refresh(self):
        times = []

        def unavailable(*args, **kwargs):
            times.append(self.clock)
            raise m.Retry("503")

        with patch.object(m.Comfy, "call", side_effect=unavailable):
            with self.assertRaisesRegex(ValueError, ID):
                m.main(["workflows", ID, "--timeout", "65"])
        self.assertEqual(times, [0, 5, 15, 30, 45, 60])
        self.assertEqual(self.ops, ["status", "get", "status", "get"])

    def test_server_backoff(self):
        with patch.object(m.Comfy, "files", side_effect=[m.Retry("429", 35), [PATH]]):
            m.main(["workflows", ID])
        self.assertEqual(self.clock, 35)

    def test_created_before_list_sync(self):
        self.rows = []
        self.st = "9"
        with self.assertRaisesRegex(ValueError, ID):
            m.main(NEW + ["--apply", "--timeout", "0"])
        self.assertEqual(self.clock, 0)
        self.assertEqual(self.ops, ["page", "skuList", "page", "start", "status"])
        self.assertTrue(m.PENDING.exists())
        self.st = "2"
        m.main(["workflows", ID])
        self.assertFalse(m.PENDING.exists())
        self.assertEqual(self.ops.count("start"), 1)

    def test_released_stops(self):
        self.st = "4"
        with self.assertRaisesRegex(ValueError, "已释放"):
            m.main(["workflows", ID])
        self.assertEqual(self.clock, 0)
        self.assertEqual(self.ops, ["status"])

    def test_control(self):
        m.main(["control", ID, "close"])
        self.assertNotIn("close", self.ops)
        with self.assertRaises(ValueError):
            m.main(["control", ID, "release", "--apply"])
        self.assertNotIn("release", self.ops)
        self.rows = [dict(ROW, imageType="3")]
        with self.assertRaises(ValueError):
            m.main(["control", ID, "restart", "--apply"])
        self.assertNotIn("restart", self.ops)

    def test_graph(self):
        params = self.root / "params.json"
        fn = self.root / "in.png"
        fn.write_bytes(b"placeholder")
        params.write_text(json.dumps({"1": {"image": {"$file": str(fn)}}}))
        args = ["run", ID, PATH, "--params", str(params)]
        m.main(args)
        self.assertEqual(self.posts, [])
        m.main(args + ["--submit"])
        self.assertEqual([p for p, b in self.posts], ["upload/image", "prompt"])
        self.assertEqual(self.posts[1][1]["prompt"]["1"]["inputs"]["image"], "new.png")
        self.assertIn("test-1", self.out.getvalue())
        self.assertIn("结果.png", self.out.getvalue())
        with self.assertRaises(ValueError):
            m.prepare(GRAPH, {"2": {"images": "no"}})

    def test_ui(self):
        self.graph = {
            "nodes": [{"id": 1, "type": "MarkdownNote", "widgets_values": ["示例说明"]}]
        }
        m.main(["workflows", ID, "--describe"])
        self.assertIn("示例说明", self.out.getvalue())
        with self.assertRaises(ValueError):
            m.main(["run", ID, PATH, "--submit"])
        ui = self.root / "ui.json"
        m.main(["inspect", ID, PATH, "--export-ui", str(ui)])
        packet = json.loads(ui.read_text())
        packet["prompt"] = GRAPH
        api = self.root / "api.json"
        api.write_text(json.dumps(packet))
        args = ["run", ID, PATH, "--compiled", str(api)]
        m.main(args)
        self.graph["revision"] = 1
        with self.assertRaises(ValueError):
            m.main(args + ["--submit"])
        self.assertEqual(self.posts, [])

    def test_bad_listing(self):
        with patch.object(
            m, "cloud", return_value={"total": 1, "records": []}
        ) as cloud:
            with self.assertRaises(ValueError):
                m.main(NEW + ["--apply"])
            self.assertEqual(cloud.call_count, 1)

    def test_spec_conflict(self):
        self.st = "22"
        for opts in [
            ["--sku", "unavailable"],
            ["--count", "2"],
            ["--area", "华东二区"],
        ]:
            with self.assertRaisesRegex(ValueError, "不匹配"):
                m.main(["ensure", "--apply"] + opts)
        self.assertFalse(set(self.ops) & {"start", "open"})

    def test_history_without_directory(self):
        with patch.object(m.Comfy, "files", side_effect=AssertionError):
            m.main(["history", ID, "test-1"])
        self.assertIn("结果.png", self.out.getvalue())

    def test_api_changed(self):
        with self.assertRaisesRegex(ValueError, "变化"):
            m.main(["run", ID, PATH, "--expect", "old", "--submit"])
        self.assertFalse(self.posts)

    def test_host(self):
        for host in [
            "evil.invalid",
            "evil.aigate.cc@evil.invalid",
            "bad.aigate.cc?api=secret",
        ]:
            self.assertFalse(
                m.endpoints(dict(instanceUtilList=[dict(host=host, port=8188)]))
            )


if __name__ == "__main__":
    unittest.main()
