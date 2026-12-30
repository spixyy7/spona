import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


RES = Path(__file__).resolve().parents[1] / "android/src/main/res"


def translations(folder):
    strings = ET.parse(RES / folder / "strings.xml").getroot()
    return {entry.attrib["name"]: entry.text for entry in strings.findall("string")}


class AndroidLanguages(unittest.TestCase):
    def test_matching_translations_and_placeholders(self):
        english = translations("values")
        serbian = translations("values-b+sr+Latn")
        self.assertEqual(english.keys(), serbian.keys())
        for key, value in english.items():
            with self.subTest(key=key):
                self.assertTrue(value and serbian[key])
                pattern = r"%\d+\$[sd]"
                self.assertEqual(sorted(re.findall(pattern, value)), sorted(re.findall(pattern, serbian[key])))

    def test_supported_languages(self):
        config = ET.parse(RES / "xml/locales_config.xml")
        key = "{http://schemas.android.com/apk/res/android}name"
        self.assertEqual({item.attrib[key] for item in config.findall("locale")}, {"en", "sr-Latn"})
