import base64
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from albumtrace.audit import audit
from albumtrace.cli import _path, main
from albumtrace.report import write_report
from albumtrace.scan import BLOCK, _fingerprint, read_stamp

HERE = Path(__file__).resolve().parents[1]
MAY = "2024-05-01T00:00:00Z"
AUGUST = "2024-08-07T00:00:00Z"
TS = "1714521600"


class AuditTest(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory(prefix=".album-test-", dir=_path(str(HERE)))
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        self.src = self.root / "A"
        self.other = self.root / "B"
        self.dst = self.root / "T"
        self.manifest = self.root / "dates.csv"
        self.out = self.root / "out"
        for place in (self.src, self.other, self.dst):
            place.mkdir()

    @staticmethod
    def media(root, name, content=b"first", timestamp=TS):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        if timestamp is not None:
            sidecar = {"title": path.name, "photoTakenTime": {"timestamp": timestamp}}
            path.with_name(path.name + ".json").write_text(json.dumps(sidecar), encoding="utf-8")
        return path

    def dates(self, *rows):
        with self.manifest.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(("path", "taken_at"))
            writer.writerows(rows)
        return self.manifest

    def report(self, *dates):
        return audit([self.src], self.dst, self.dates(*dates) if dates else None)

    def invoke(self, *args, expected=0):
        cwd = Path.cwd()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            code = main([str(arg) for arg in args])
        self.assertEqual(cwd, Path.cwd())
        self.assertEqual(code, expected, err.getvalue())

    def command(self, dest, *extra, expected=0):
        self.invoke("run", "--source", self.src, "--target", self.dst, *extra,
                    "-o", dest, expected=expected)

    def test_end_to_end_demo_and_repeat_run(self):
        self.invoke("demo", "-o", self.out)
        sample = self.out / "sample"
        reread = self.root / "reread"
        self.invoke("run", "--source", sample / "source-a", "--source", sample / "source-b",
                    "--target", sample / "target", "--manifest", sample / "manifest.csv",
                    "-o", reread)
        for ext in ("csv", "html", "json"):
            name = f"report.{ext}"
            self.assertEqual((self.out / name).read_bytes(), (reread / name).read_bytes())
        data = json.loads((reread / "report.json").read_text("utf-8"))
        expected = dict(source_files=7, target_files=7, matched=5, missing=2, extra=2,
                        renamed=1, transcode_review=1, duplicate_extra=1, date_unknown=1,
                        date_mismatch=1, date_swap_suspected=1, date_equal=3)
        self.assertEqual(expected, {k: data["summary"][k] for k in expected})
        rows = [r for r in data["rows"] if r["source_path"] == "旅行/IMG_1.png"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["batch"], "S01")
        self.assertEqual(rows[0]["date_status"], "suspected_swap")
        self.assertEqual(rows[0]["candidate"], "S02 / 旅行/IMG_1.png")
        self.assertEqual(rows[1]["date_status"], "equal")
        self.assertTrue(rows[1]["source_metadata"].endswith(".supplemental-metadata.json"))

    def test_equivalent_count_with_missing_duplicate_and_conflicting_names(self):
        self.media(self.src, "IMG.jpg", b"one")
        self.media(self.other, "IMG.jpg", b"two")
        self.media(self.dst, "IMG.jpg", b"two")
        self.media(self.dst, "other/IMG.jpg", b"two")
        report = audit([self.src, self.other], self.dst, None)
        counts = report["summary"]
        self.assertEqual((counts["matched"], counts["missing"], counts["extra"],
                          counts["duplicate_extra"], counts["transcode_review"]), (1, 1, 1, 1, 0))
        self.assertEqual(report["rows"][0]["status"], "missing")
        self.assertTrue(report["rows"][0]["name_collision"])

    def test_same_size_and_name_never_prove_content_or_date(self):
        self.media(self.src, "photo.jpg", b"abc")
        self.media(self.dst, "photo.jpg", b"def")
        result = self.report(("photo.jpg", MAY))
        self.assertEqual(result["summary"]["matched"], 0)
        self.assertEqual(result["summary"]["transcode_review"], 1)
        self.assertTrue(all(row["date_status"] == "na" for row in result["rows"]))

    def test_duplicate_shortage_does_not_assign_conflicting_metadata(self):
        self.media(self.src, "one.png")
        self.media(self.src, "two.png", timestamp="100")
        self.media(self.dst, "two.png")
        result = self.report(("two.png", MAY))
        self.assertEqual(result["summary"]["missing"], 1)
        self.assertEqual(result["summary"]["date_unknown"], 1)
        self.assertEqual(result["summary"]["date_mismatch"], 0)
        self.assertEqual(result["rows"][0]["source_path"], "two.png")
        self.assertIn("按份数", result["rows"][1]["reason"])

    def test_conflicting_date_on_extra_copy_is_not_assigned(self):
        self.media(self.src, "one.png")
        self.media(self.dst, "one.png")
        self.media(self.dst, "two.png")
        result = self.report(("one.png", MAY), ("two.png", AUGUST))
        self.assertEqual(result["summary"]["date_unknown"], 1)
        self.assertEqual(result["summary"]["duplicate_extra"], 1)

    def test_rename_with_identical_content_and_normalized_timezone(self):
        self.media(self.src, "旧名.MP4")
        self.media(self.dst, "视频/新名.mp4", timestamp=None)
        row = self.report(("视频\\新名.mp4", "2024-04-30 19:00:00-0500"))["rows"][0]
        self.assertTrue(row["renamed"])
        self.assertEqual(row["date_status"], "equal")
        self.assertEqual(row["source_utc"], MAY)
        self.assertEqual(row["target_utc"], MAY)

    def test_no_manifest_does_not_use_target_json_or_mtime(self):
        self.media(self.src, "a.heic")
        self.media(self.dst, "a.heic")
        result = self.report()
        self.assertEqual(result["summary"]["date_unknown"], 1)
        self.assertIn("日期清单", result["rows"][0]["reason"])

    def test_time_formats_and_second_resolution(self):
        for value in ("2024-05-01", "2024-05-01T08:00:00", "2024-05-01T08:00:00-00:00",
                      "2024-02-31T01:02:03Z", "1714521600000", "junk", "2024-05-01T00:00:00+08:61"):
            self.assertFalse(read_stamp("CSV", value).utc, value)
        self.assertEqual(read_stamp("CSV", "2024-05-01 08:00:00+08:00").utc, MAY)
        self.media(self.src, "a.jpg")
        self.media(self.dst, "a.jpg")
        result = self.report(("a.jpg", "2024-05-01T00:00:00.345Z"))
        self.assertEqual(result["summary"]["date_unknown"], 1)

    def test_date_difference_alone_is_not_a_swap(self):
        self.media(self.src, "a.jpg")
        self.media(self.src, "unrelated.jpg", b"other", "1722988800")
        self.media(self.dst, "a.jpg")
        result = self.report(("a.jpg", AUGUST))
        self.assertEqual(result["summary"]["date_mismatch"], 1)
        self.assertEqual(result["summary"]["date_swap_suspected"], 0)

    def test_duplicate_and_unknown_manifest_paths_never_fall_back_to_basename(self):
        for folder in ("x", "y"):
            name = f"{folder}/IMG.jpg"
            for root in (self.src, self.dst):
                self.media(root, name, folder.encode())
        result = self.report(("x/IMG.jpg", MAY), ("x\\IMG.jpg", AUGUST), ("IMG.jpg", AUGUST),
                             ("../IMG.jpg", AUGUST), ("C:/IMG.jpg", AUGUST))
        self.assertEqual(result["summary"]["date_unknown"], 2)
        self.assertEqual(result["summary"]["issues"], 4)
        self.assertEqual(result["summary"]["date_mismatch"], 0)

    def test_bad_sidecars_and_empty_file_are_traceable(self):
        broken = ('{', '{"creationTime":{"timestamp":1}}',
                  '{"title":"other.jpg","photoTakenTime":{"timestamp":1}}',
                  '{"photoTakenTime":{"timestamp":1,"timestamp":2}}')
        for n, contents in enumerate(broken):
            name = f"{n}.jpg"
            self.media(self.src, name, name.encode(), None)
            self.media(self.dst, name, name.encode(), None)
            (self.src / (name + ".json")).write_text(contents, encoding="utf-8")
        self.media(self.src, "empty.png", b"", None)
        result = self.report(*[(f"{i}.jpg", MAY) for i in range(len(broken))])
        self.assertEqual(result["summary"]["date_unknown"], 4)
        self.assertEqual(result["summary"]["issues"], 5)
        self.assertTrue(any(e["path"] == "empty.png" for e in result["issues"]))

    def test_two_sidecars_for_one_photo_require_review(self):
        self.media(self.src, "A.jpg")
        self.media(self.dst, "A.jpg")
        (self.src / "A.jpg.supplemental-metadata.json").write_bytes(b"{}")
        result = self.report(("A.jpg", MAY))
        self.assertEqual(result["summary"]["date_unknown"], 1)
        self.assertIn("多份", result["issues"][0]["detail"])

    def test_streamed_hash_and_file_changed_during_scan(self):
        content = b"x" * (2 * BLOCK + 7) + b"!"
        path = self.media(self.src, "big.mov", content, None)
        info = path.lstat()
        self.assertEqual(_fingerprint(path, info), hashlib.sha256(content).hexdigest())
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(OSError, "发生变化"):
            _fingerprint(path, info)

    def test_input_read_failure_is_logged_with_location(self):
        self.media(self.src, "folder/a.png")
        with mock.patch("albumtrace.scan._fingerprint", side_effect=PermissionError("denied")):
            result = self.report()
        self.assertTrue(any(i["batch"] == "S01" and i["path"] == "folder/a.png"
                            and "denied" in i["detail"] for i in result["issues"]))

    def test_long_paths_and_single_source(self):
        name = "/".join(["长目录" * 15] * 7 + ["原件.png"])
        self.media(self.src, name)
        self.media(self.dst, "new.png")
        self.invoke("run", "--source", HERE / self.root.name / "A",
                    "--target", self.dst, "-o", self.out)
        row = json.loads((self.out / "report.json").read_text("utf-8"))["rows"][0]
        self.assertEqual(row["source_path"], name)
        self.assertEqual(row["status"], "matched")

    def test_no_overwrite_or_overlapping_roots(self):
        src_file = self.media(self.src, "file.jpg")
        self.media(self.dst, "new.jpg")
        original = src_file.read_bytes(), src_file.stat().st_mtime_ns
        self.command(self.src / "inside", expected=2)
        self.command(self.dst / "inside", expected=2)
        self.command(self.out, "--source", self.src, expected=2)
        self.command(self.out, "--source", self.dst, expected=2)
        self.assertFalse((self.src / "inside").exists())
        self.assertFalse((self.dst / "inside").exists())
        self.command(self.out)
        report = self.out / "report.json"
        report.write_bytes(b"preserve")
        self.command(self.out, expected=2)
        self.invoke("demo", "-o", self.out, expected=2)
        self.assertEqual(report.read_bytes(), b"preserve")
        self.assertEqual(original, (src_file.read_bytes(), src_file.stat().st_mtime_ns))

    def test_invalid_cli_and_manifest_fail_without_exit_or_output(self):
        self.invoke("run", expected=2)
        self.command(self.out, "--manifest", self.manifest, expected=2)
        for data in ("wrong,taken_at\n", "path,taken_at\none.jpg\n", "path,taken_at,path\n"):
            self.manifest.write_text(data, encoding="utf-8")
            self.command(self.out, "--manifest", self.manifest, expected=2)
        self.assertFalse(self.out.exists())

    def test_html_script_and_spreadsheet_formulas_are_inert(self):
        name = "=1+2.png"
        self.media(self.src, name)
        self.media(self.dst, name)
        payload = "</script><script>alert(1)</script>"
        result = self.report((name, payload), (" =danger", "other"))
        self.out.mkdir()
        write_report(self.out, result)
        html = (self.out / "report.html").read_text("utf-8")
        self.assertNotIn(payload, html)
        self.assertNotIn("innerHTML", html)
        script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", html)
        with (self.out / "report.csv").open(encoding="utf-8-sig", newline="") as stream:
            items = list(csv.DictReader(stream))
        self.assertEqual(items[0]["目标相对路径"], "'" + name)
        self.assertTrue(any(r["原件相对路径或异常路径"] == "' =danger" for r in items))
        raw = json.loads((self.out / "report.json").read_text("utf-8"))
        self.assertEqual(raw["rows"][0]["target_date"], payload)

    def test_linked_directory_is_logged_not_followed(self):
        self.media(self.other, "outside.jpg")
        link = self.src / "linked"
        if os.name == "nt":
            # Creating an NTFS junction does not require the symlink privilege.
            import _winapi
            base = HERE / self.root.name
            _winapi.CreateJunction(str(base / "B"), str(base / "A" / "linked"))
        else:
            link.symlink_to(self.other, target_is_directory=True)
        result = self.report()
        self.assertEqual(result["summary"]["source_files"], 0)
        self.assertTrue(any(event["path"] == "linked" for event in result["issues"]))

    def test_output_under_an_alias_of_source_is_refused(self):
        self.media(self.src, "original.jpg")
        alias = self.root / "alias"
        if os.name == "nt":
            import _winapi
            base = HERE / self.root.name
            _winapi.CreateJunction(str(base / "A"), str(base / "alias"))
        else:
            alias.symlink_to(self.src, target_is_directory=True)
        self.command(alias / "nested" / "report", expected=2)
        self.assertFalse((self.src / "nested").exists())


if __name__ == "__main__":
    unittest.main()
