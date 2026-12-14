import re
import unittest
from pathlib import Path

RES = Path(__file__).resolve().parents[2] / "hub/src/main/res"
STRING = re.compile(r'<string name="([^"]+)"( translatable="false")?>(.*?)</string>', re.S)
PLACEHOLDER = re.compile(r"%(?:\d+\$)?[sd]")
LANGS = ["fr", "pt", "es", "de", "it", "ar"]  # values/ is English, the fallback


def strings(folder):
    return {k: v for k, nt, v in STRING.findall((RES / folder / "strings.xml").read_text(encoding="utf-8")) if not nt}


class TranslationsTest(unittest.TestCase):
    def test_every_language_has_every_string_with_the_same_placeholders(self):
        base = strings("values")
        self.assertGreater(len(base), 300)
        for lang in LANGS:
            other = strings(f"values-{lang}")
            self.assertEqual(set(other), set(base), lang)
            for k, v in base.items():
                self.assertEqual(sorted(PLACEHOLDER.findall(other[k])), sorted(PLACEHOLDER.findall(v)), f"{lang} {k}")
                self.assertNotRegex(other[k], r"(?<!\\)'", f"{lang} {k}: unescaped apostrophe") if not other[k].startswith('"') else None

    def test_lab_build_defaults_to_french(self):
        lab = (RES.parent.parent / "lab/res/values/lab.xml").read_text(encoding="utf-8")
        self.assertIn('name="default_ui_lang" translatable="false">fr<', lab)
        self.assertIn('name="default_audio_langs" translatable="false">fr,pt<', lab)


if __name__ == "__main__":
    unittest.main()
