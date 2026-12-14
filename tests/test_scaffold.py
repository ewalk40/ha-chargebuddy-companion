"""Offline checks for the development scaffold."""

import json
from pathlib import Path
import unittest

from custom_components.chargebuddy_companion.const import DOMAIN

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / DOMAIN


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class MetadataTests(unittest.TestCase):
    def test_manifest(self) -> None:
        manifest = read_json(COMPONENT / "manifest.json")
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["version"], "0.3.0-beta.1")
        self.assertTrue(manifest["config_flow"])
        self.assertTrue((COMPONENT / "config_flow.py").is_file())
        self.assertTrue(manifest["codeowners"])
        for key in ("documentation", "issue_tracker"):
            self.assertTrue(manifest[key].startswith("https://"))

    def test_hacs_metadata(self) -> None:
        hacs = read_json(ROOT / "hacs.json")
        self.assertEqual(hacs["name"], read_json(COMPONENT / "manifest.json")["name"])
        self.assertRegex(hacs["homeassistant"], r"^\d{4}\.\d{1,2}\.\d+$")

    def test_english_translations(self) -> None:
        strings = read_json(COMPONENT / "strings.json")
        self.assertEqual(strings["title"], read_json(COMPONENT / "manifest.json")["name"])
        self.assertEqual(read_json(COMPONENT / "translations/en.json"), strings)


    def test_entity_names(self):
        entities = read_json(COMPONENT / "translations/en.json")["entity"]
        icons = read_json(COMPONENT / "icons.json")["entity"]
        self.assertEqual(len(entities["sensor"]), 19)
        for platform in ("sensor", "button"):
            self.assertEqual(set(icons[platform]), set(entities[platform]))
        self.assertEqual(entities["button"]["sync"]["name"], "Sync")
