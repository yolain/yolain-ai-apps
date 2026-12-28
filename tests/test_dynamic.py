import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import studio_catalog as cat
import mirror as m
import aigate


class Dynamic(unittest.TestCase):
    def test_version_pages(self):
        def row(i, v):
            return dict(
                name=m.IMAGE_NAME,
                worksId=str(i),
                imageVersion=v,
                status="1",
                areaName="east",
                imageType="2",
            )

        pages = [
            dict(total=4, records=[row(1, "v1.9.0"), row(2, "v2.0.0-beta")]),
            dict(total=4, records=[row(3, "v1.10.0"), row(4, "v1.2.4")]),
        ]
        with patch.object(m, "cloud", side_effect=pages) as cloud:
            self.assertEqual(m.latest("east", "5090")["worksId"], "3")
            self.assertNotIn("imageVersion", cloud.call_args.args[1])
            self.assertEqual(cloud.call_args.args[1]["current"], 2)

    def test_version_reuse(self):
        with patch.object(
            m,
            "cloud",
            return_value=dict(worksId="55", imageType="2", name=m.IMAGE_NAME),
        ):
            self.assertTrue(m.target(dict(imageId="55", imageType="2")))

    def test_custom_source_and_fallback(self):
        app = dict(
            code="004",
            appId="1234567890123456789",
            mode="custom",
            name="demo",
            description="test",
        )
        data = dict(schema=1, apps=[app])
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(cat, "CACHE", Path(d) / "state.json"),
            patch.object(
                cat,
                "fetch",
                side_effect=[data, dict(schema=1, apps=[app, app]), OSError()],
            ),
        ):
            cat.load(
                source="https://raw.githubusercontent.com/A/B/main/apps.json",
            )
            self.assertEqual(cat.load(), cat.bundled())
            self.assertEqual(cat.load(), cat.bundled())
            cached = cat.validate(data)["004"]
            self.assertEqual(cached, app)
            f = Path(d) / "in.json"
            f.write_text(json.dumps({"text": "ok"}))
            payload, local = aigate.build(
                SimpleNamespace(inputs=f, image=[], audio=[], video=None, ratio=None),
                cached,
            )
            self.assertEqual(
                payload, dict(appId=app["appId"], inputParams=dict(text="ok"))
            )
            self.assertFalse(local)

    def test_default_priority(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cat, "CACHE", Path(folder) / "settings"),
            patch.object(cat, "fetch") as fetch,
        ):
            data = json.loads(cat.DEFAULT.read_text())
            data["apps"][0]["name"] = "remote"
            fetch.return_value = data
            code = data["apps"][0]["code"]
            self.assertEqual(cat.load()[code]["name"], "remote")
            fetch.assert_called_once_with(cat.GITHUB)
            self.assertEqual(cat.load(offline=True), cat.bundled())
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect = TimeoutError()
            self.assertEqual(cat.load(), cat.bundled())

    def test_invalid_url(self):
        for url in (
            "https://evil.invalid/a.json",
            "https://gitee.com/user/a.json?key=x",
            "http://raw.githubusercontent.com/A/B/main/apps.json",
        ):
            with self.assertRaises(ValueError):
                cat.fetch(url)

    def test_hosts(self):
        for url in (
            "https://raw.githubusercontent.com/A/B/main/apps.json",
            "https://gitee.com/A/B/raw/main/apps.json",
        ):
            with patch.object(cat.http.client, "HTTPSConnection") as conn:
                res = conn.return_value.getresponse.return_value
                res.status = 200
                res.read.return_value = cat.DEFAULT.read_bytes()
                self.assertIn("001", cat.validate(cat.fetch(url)))
                self.assertNotIn(
                    "Authorization",
                    conn.return_value.request.call_args.kwargs["headers"],
                )
