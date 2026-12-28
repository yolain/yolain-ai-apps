import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mirror as m


class PersonalTests(unittest.TestCase):
    def test_preview(self):
        wid = "1234567890123456789"
        args = ["ensure", "--confirmed-fastuse-id", wid, "--area", "A", "--sku", "S"]
        sku = dict(areaName="A", skuName="S", maxGpuCount=1, price=2)
        image = dict(worksId=wid, name="mine", areaName="A", imageType="3", status="1")
        with patch.object(m, "instances", return_value=[]), patch.object(
            m, "cloud"
        ) as cloud, patch.object(m, "show") as show:
            cloud.side_effect = [[sku], dict(total=1, records=[image])]
            m.main(args)
            body = show.call_args.args[0]["request"]
            self.assertEqual((body["imageType"], body["imageId"]), ("3", wid))
            self.assertIsNone(m.PERSONAL.get())
            with self.assertRaises(ValueError):
                m.main(args + ["--apply", "--expect-works-id", "42"])
            image["areaName"] = "B"
            cloud.side_effect = [[sku], dict(total=1, records=[image])]
            with self.assertRaises(ValueError):
                m.main(args)

    def test_match(self):
        rows = [
            dict(imageType=t, imageId=i)
            for t, i in [("3", "7"), ("3", "8"), ("2", str(m.MARKET_ID))]
        ]
        with patch.object(m, "instances", return_value=rows), patch.object(
            m, "show"
        ) as show:
            m.main(["instances", "--confirmed-fastuse-id", "7"])
            self.assertEqual(
                [r["match"] for r in show.call_args.args[0]["instances"]],
                [True, False, False],
            )
            self.assertFalse(m.target(rows[0]))
