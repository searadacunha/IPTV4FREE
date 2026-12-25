import io
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_apk  # noqa: E402


def apk(tmp, entries):
    path = Path(tmp) / "t.apk"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


class CheckApkTest(unittest.TestCase):
    def run_check(self, entries, lab_list=None):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / "lab"
            if lab_list is not None:
                (lab / "assets/tv").mkdir(parents=True)
                (lab / "assets/tv/france.m3u").write_text(lab_list)
            with redirect_stdout(io.StringIO()):
                return check_apk.main([str(apk(tmp, entries)), "--lab", str(lab)])

    def test_clean_public_apk_passes(self):
        catalog = '{"rows":[{"items":[{"u":"https://pub.example.org/a.m3u8"}]}]}'
        lab = "#EXTM3U\n#EXTINF:-1,A\nhttps://pub.example.org/a.m3u8\n#EXTINF:-1,B\nhttp://relay.example.net/b\n"
        self.assertEqual(self.run_check({"assets/catalog.json": catalog, "classes.dex": b"\x00pub.example.org\x00"}, lab), 0)

    def test_lab_list_in_assets_fails(self):
        self.assertEqual(self.run_check({"assets/tv/france.m3u": "#EXTM3U\n"}), 1)

    def test_host_only_in_lab_lists_fails_even_inside_dex(self):
        lab = "#EXTM3U\n#EXTINF:-1,B\nhttp://relay.example.net:8080/b\n"
        self.assertEqual(self.run_check({"assets/catalog.json": '{"rows":[]}', "classes.dex": b"\x00relay.example.net\x00"}, lab), 1)

    def test_private_network_address_fails(self):
        self.assertEqual(self.run_check({"res/raw/x.txt": b"tv at 192.168.0.42:5555"}), 1)
        self.assertEqual(self.run_check({"res/raw/x.txt": b"version 1.192.168.1.2.3"}), 0)  # not an address

    def test_a_readable_build_is_never_published(self):
        manifest = b"\x03\x00\x08\x00" + b"\x03\x00\x01\x01" + b"\x0f\x00\x01\x01"  # android:name, then android:debuggable
        self.assertEqual(self.run_check({"AndroidManifest.xml": manifest}), 1)
        self.assertEqual(self.run_check({"AndroidManifest.xml": manifest[:8]}), 0)

    def test_signing_file_fails(self):
        self.assertEqual(self.run_check({"assets/release.p12": b"x"}), 1)


if __name__ == "__main__":
    unittest.main()
