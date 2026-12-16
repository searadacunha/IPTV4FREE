import io
import sys
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_apk  # noqa: E402


def apk(tmp, entries):
    path = Path(tmp) / "t.apk"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


class CheckApkTest(unittest.TestCase):
    def run_check(self, entries, lab_list=None, public_catalog='{"rows":[]}'):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / "lab"
            source = Path(tmp) / "hub/src/main/assets/catalog.json"
            source.parent.mkdir(parents=True)
            source.write_text(public_catalog)
            if lab_list is not None:
                (lab / "assets/tv").mkdir(parents=True)
                (lab / "assets/tv/france.m3u").write_text(lab_list)
            with patch.object(check_apk, "ROOT", Path(tmp)), redirect_stdout(io.StringIO()) as out:
                status = check_apk.main([str(apk(tmp, entries)), "--lab", str(lab)])
            self.assertNotIn("relay.example.net", out.getvalue())
            self.assertNotIn("203.0.113.42", out.getvalue())
            return status

    def test_clean_public_apk_passes(self):
        catalog = '{"rows":[{"items":[{"u":"https://pub.example.org/a.m3u8"}]}]}'
        lab = "#EXTM3U\n#EXTINF:-1,A\nhttps://pub.example.org/a.m3u8\n#EXTINF:-1,B\nhttp://relay.example.net/b\n"
        self.assertEqual(self.run_check({"assets/catalog.json": catalog, "classes.dex": b"\x00pub.example.org\x00"}, lab, catalog), 0)

    def test_packaged_catalog_cannot_declare_a_lab_host_public(self):
        catalog = '{"rows":[{"items":[{"u":"https://relay.example.net/a.m3u8"}]}]}'
        self.assertEqual(self.run_check({"assets/catalog.json": catalog}, "http://relay.example.net/b"), 1)

    def test_lab_host_with_userinfo_and_numeric_host(self):
        for host in ("relay.example.net", "203.0.113.42"):
            with self.subTest(host=host):
                lab = f"https://demo:fixture@{host}:8080/list"
                self.assertEqual(self.run_check({"classes.dex": host.encode()}, lab), 1)

    def test_duplicate_entries_are_each_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = apk(tmp, {"classes.dex": "relay.example.net"})
            with warnings.catch_warnings(), zipfile.ZipFile(path, "a") as z:
                warnings.simplefilter("ignore", UserWarning)
                z.writestr("classes.dex", "example.org")
            self.assertEqual(len(check_apk.scan(path, {"relay.example.net"})), 1)

    def test_lab_list_in_assets_fails(self):
        self.assertEqual(self.run_check({"assets/tv/france.m3u": "#EXTM3U\n"}), 1)

    def test_host_only_in_lab_lists_fails_even_inside_dex(self):
        lab = "#EXTM3U\n#EXTINF:-1,B\nhttp://relay.example.net:8080/b\n"
        self.assertEqual(self.run_check({"assets/catalog.json": '{"rows":[]}', "classes.dex": b"\x00relay.example.net\x00"}, lab), 1)

    def test_private_network_address_fails(self):
        self.assertEqual(self.run_check({"res/raw/x.txt": b"tv at 192.168.0.42:5555"}), 1)
        self.assertEqual(self.run_check({"res/raw/x.txt": b"version 1.192.168.1.2.3"}), 0)  # not an address

    def test_signing_file_fails(self):
        self.assertEqual(self.run_check({"assets/release.p12": b"x"}), 1)


if __name__ == "__main__":
    unittest.main()
