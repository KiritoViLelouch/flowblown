"""Synthetic, isolated regressions for portable voice packs (no real model or engine)."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import voice_assets as va


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class VoicePackTests(unittest.TestCase):
    MODEL_DATA = b"synthetic model block\x00" * 64

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.local = self.root / "localappdata"
        self.local.mkdir()
        self.pack_dir = self.root / "packs"
        self.pack_dir.mkdir()
        self.bundle = self.root / "app-a"
        self.model_data = self.MODEL_DATA

        # Synthetic engine, both notices and CLI; no real bundle path is ever consulted.
        self.engine_data = {
            name: ("synthetic-engine:" + name).encode("utf-8") for name in va.ENGINE
        }
        self.license_data = self.engine_data["LICENSE-whisper-model.txt"]
        pins = {**self.engine_data, va.MODEL: self.model_data}

        patches = (
            mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.local)}),
            mock.patch.object(va, "location",
                              side_effect=lambda: self.bundle / "runtime" / "voice"),
            mock.patch.object(va, "MODEL_BYTES", len(self.model_data)),
            mock.patch.object(va, "FILES",
                              {name: sha256(data) for name, data in pins.items()}),
            mock.patch.object(va, "ENGINE",
                              {name: sha256(data) for name, data in self.engine_data.items()}),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        va._verified.cache_clear()
        self.addCleanup(va._verified.cache_clear)

    @property
    def engine_dir(self):
        return self.bundle / "runtime" / "voice"

    @property
    def shared_model(self):
        return (self.local / "FlowBlown" / "Voice"
                / va.FILES[va.MODEL][:16] / va.MODEL)

    def write_engine(self):
        self.engine_dir.mkdir(parents=True, exist_ok=True)
        for name, data in self.engine_data.items():
            (self.engine_dir / name).write_bytes(data)

    def write_bin(self, name, data=None):
        path = self.pack_dir / name
        path.write_bytes(self.model_data if data is None else data)
        return path

    def make_zip(self, name, *, model=None, manifest=None, license_data=None,
                 model_member=None, manifest_member=None, license_member=None,
                 extras=(), duplicate_model=False):
        path = self.pack_dir / name
        model = self.model_data if model is None else model
        manifest = va.pack_manifest() if manifest is None else manifest
        license_data = self.license_data if license_data is None else license_data
        model_member = model_member or va.PACK_MODEL
        manifest_member = manifest_member or va.PACK_MANIFEST
        license_member = license_member or va.PACK_LICENSE
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)  # intentional duplicate
                pack.writestr(model_member, model)
                if duplicate_model:
                    pack.writestr(model_member, model)
            pack.writestr(manifest_member, json.dumps(manifest).encode("utf-8"))
            pack.writestr(license_member, license_data)
            for member, data in extras:
                pack.writestr(member, data)
        return path

    def changed_byte(self, data):
        return bytes((data[0] ^ 0x01,)) + data[1:]

    def assert_rejected(self, pack, expected=ValueError):
        with self.assertRaises(expected):
            va.install(pack, threading.Event())
        self.assertFalse(self.shared_model.exists())
        self.assertEqual([p for p in self.local.rglob("*") if p.is_file()], [])
        self.assertEqual(list(self.root.rglob("*.partial")), [])

    def test_no_model_defaults_off(self):
        self.assertEqual(va.status(), "missing")
        self.write_engine()
        self.assertEqual(va.status(), "uninstalled")
        self.assertFalse(va.present())
        with self.assertRaises(ValueError):
            va.verified_model()

    def test_valid_zip_install(self):
        self.write_engine()
        va.install(self.make_zip("valid.zip"), threading.Event())
        self.assertEqual(self.shared_model.read_bytes(), self.model_data)
        self.assertEqual(va.status(), "idle")
        self.assertTrue(va.present())
        self.assertEqual(va.verified_model(), self.shared_model)
        self.assertEqual(va.verified_location(), self.engine_dir)
        self.assertEqual(list(self.local.rglob("*.partial")), [])

    def test_second_app_root_reuses_shared_model(self):
        self.write_engine()
        pack = self.make_zip("valid.zip")
        va.install(pack, threading.Event())
        before = self.shared_model.stat()

        self.bundle = self.root / "app-b"
        self.write_engine()
        self.assertEqual(va.verified_model(), self.shared_model)
        self.assertEqual(va.status(), "idle")
        va.install(pack, threading.Event())  # Already verified: allowed to no-op.
        after = self.shared_model.stat()
        self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                         (before.st_ino, before.st_size, before.st_mtime_ns))
        self.assertFalse((self.bundle / "Voice" / va.MODEL).exists())
        self.assertEqual(va.verified_location(), self.engine_dir)

    def test_portable_voice_bare_model_is_recognized(self):
        self.write_engine()
        portable = self.bundle / "Voice" / va.MODEL
        portable.parent.mkdir(parents=True)
        portable.write_bytes(self.model_data)

        self.assertFalse(self.shared_model.exists())
        self.assertEqual(va.verified_model(), portable)
        self.assertEqual(va.status(), "idle")

    def test_reject_native_sidecar_in_model_working_directory(self):
        self.write_engine()
        portable = self.bundle / "Voice" / va.MODEL
        portable.parent.mkdir(parents=True)
        portable.write_bytes(self.model_data)
        (portable.parent / "unexpected.dll").write_bytes(b"not executable")
        self.assertEqual(va.status(), "incompatible")
        with self.assertRaises(ValueError):
            va.verified_model()
        va.install(portable, threading.Event())
        self.assertEqual(va.verified_model(), self.shared_model)
        self.assertFalse((self.shared_model.parent / "unexpected.dll").exists())

    def test_prior_compatible_bin_import(self):
        self.write_engine()
        pack = self.write_bin("compatible.bin")
        va.install(pack, threading.Event())
        self.assertEqual(self.shared_model.read_bytes(), self.model_data)
        self.assertEqual(va.verified_model(), self.shared_model)
        self.assertEqual(va.status(), "idle")

    def test_wrong_version_notice_or_hash_rejected(self):
        self.write_engine()
        manifest = va.pack_manifest()
        wrong_format = dict(manifest, format=manifest["format"] + "-wrong")
        wrong_id = dict(manifest, id=manifest["id"] + "-wrong")
        same_size = self.changed_byte(self.model_data)
        bad_packs = (
            ("format", self.make_zip("wrong-format.zip", manifest=wrong_format)),
            ("id", self.make_zip("wrong-id.zip", manifest=wrong_id)),
            ("license", self.make_zip("wrong-license.zip",
                                      license_data=self.license_data + b"!")),
            ("zip-same-size", self.make_zip("wrong-hash.zip", model=same_size)),
            ("bin-same-size", self.write_bin("wrong-hash.bin", same_size)),
            ("bin-wrong-size", self.write_bin("wrong-size.bin", self.model_data[:-1])),
        )
        for label, pack in bad_packs:
            with self.subTest(label):
                self.assert_rejected(pack)

    def test_bad_members_rejected_without_extraction(self):
        self.write_engine()
        bad_packs = (
            ("extra", self.make_zip("extra.zip",
                                    extras=(("Voice/extra.txt", b"extra"),))),
            ("duplicate", self.make_zip("duplicate.zip", duplicate_model=True)),
            ("traversal", self.make_zip("traversal.zip",
                                        extras=(("../escaped.txt", b"escaped"),))),
        )
        for label, pack in bad_packs:
            with self.subTest(label):
                self.assert_rejected(pack)
        for filename in ("extra.txt", "escaped.txt"):
            self.assertEqual(list(self.root.rglob(filename)), [])

    def test_cancellation_removes_partial_install(self):
        self.write_engine()

        class CancelAfterOneBlock:
            def __init__(self):
                self.checks = 0

            def is_set(self):
                self.checks += 1
                return self.checks > 1

        packs = (("zip", self.make_zip("cancel.zip")),
                 ("bin", self.write_bin("cancel.bin")))
        for label, pack in packs:
            with self.subTest(label):
                token = CancelAfterOneBlock()
                with self.assertRaises(InterruptedError):
                    va.install(pack, token)
                self.assertGreaterEqual(token.checks, 2)
                self.assertFalse(self.shared_model.exists())
                self.assertEqual(list(self.root.rglob("*.partial")), [])
                self.assertEqual([p for p in self.local.rglob("*") if p.is_file()], [])

    def test_mismatch_cannot_overwrite_valid_install(self):
        self.write_engine()
        va.install(self.make_zip("valid.zip"), threading.Event())
        original = self.shared_model.read_bytes()
        same_size = self.changed_byte(self.model_data)
        mismatches = (
            self.make_zip("mismatch.zip", model=same_size),
            self.write_bin("mismatch.bin", same_size),
        )
        for pack in mismatches:
            with self.subTest(pack.name):
                try:
                    va.install(pack, threading.Event())
                except (ValueError, OSError):
                    pass  # Rejecting is fine; the verified install must survive either way.
                self.assertEqual(self.shared_model.read_bytes(), original)
                self.assertEqual(va.status(), "idle")
                self.assertEqual(va.verified_model(), self.shared_model)
                self.assertEqual(list(self.local.rglob("*.partial")), [])


if __name__ == "__main__":
    unittest.main()
