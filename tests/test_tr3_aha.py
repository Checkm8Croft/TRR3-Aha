"""Self-contained tests: they build synthetic level/SFX files, so no game assets are needed."""
import io
import os
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tr3_aha as t  # noqa: E402


def make_wav(rate, frames=200, value=1000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", value) * frames)
    return buf.getvalue()


def make_level(mapped_ids, n_si=None):
    """Fake level: junk prefix + sound section. mapped_ids -> sound IDs that are enabled."""
    n_sd = len(mapped_ids)
    n_si = n_sd + 3 if n_si is None else n_si
    smap = [-1] * t.SOUNDMAP_ENTRIES
    for i, sid in enumerate(sorted(mapped_ids)):
        smap[sid] = i
    sds = b"".join(struct.pack("<HBBBBH", i, 100, 13, 0, 0, 0x0004) for i in range(n_sd))
    sis = b"".join(struct.pack("<I", 10 + i) for i in range(n_si))
    return (b"\x38\x00\x18\xff" + bytes(range(1, 200)) * 3
            + struct.pack("<%dh" % t.SOUNDMAP_ENTRIES, *smap)
            + struct.pack("<I", n_sd) + sds + struct.pack("<I", n_si) + sis)


def make_sfx(rate, count):
    # sample table: identity for the first 300 slots, the rest unused (-1)
    header = struct.pack("<370h", *[i if i < 300 else -1 for i in range(370)])
    return header + b"".join(make_wav(rate, 50 + i) for i in range(count))


class SoundSectionTests(unittest.TestCase):
    def test_parse(self):
        sec = t.parse_sound_section(make_level([3, 40, 100]))
        self.assertEqual((sec["n_sd"], sec["n_si"]), (3, 6))
        self.assertEqual(sec["smap"][40], 1)
        self.assertEqual(sec["smap"][t.SOUND_ID], -1)

    def test_patch_enables_sound(self):
        orig = make_level([3, 40, 100])
        patched = t.patch_level(orig, 414)
        self.assertEqual(len(patched), len(orig) + 12)
        sec = t.parse_sound_section(patched)
        self.assertEqual(sec["smap"][t.SOUND_ID], 3)
        self.assertEqual((sec["n_sd"], sec["n_si"]), (4, 7))
        sample, vol, rng, chance, pitch, chars = struct.unpack_from("<HBBBBH", patched, sec["p_sd"] + 4 + 8 * 3)
        self.assertEqual((sample, vol, rng, chance, pitch, chars), (6, 204, 13, 0, 0, 0x0004))
        self.assertEqual(struct.unpack_from("<I", patched, sec["p_si"] + 4 + 4 * 6)[0], 414)
        # untouched parts are preserved
        self.assertEqual(patched[:sec["p_map"]], orig[:sec["p_map"]])

    def test_already_mapped_is_skipped(self):
        self.assertIsNone(t.patch_level(make_level([3, t.SOUND_ID]), 414))

    def test_garbage_rejected(self):
        with self.assertRaises(t.ToolError):
            t.parse_sound_section(b"\x01\x02\x03" * 5000)


class SampleTableTests(unittest.TestCase):
    def test_choose_slot_skips_used_and_mapped(self):
        lut = [-1] * 370
        lut[0], lut[2] = 0, 2
        self.assertEqual(t.choose_lut_slot(lut, {1}), 3)       # 0 and 2 mapped, 1 referenced
        self.assertEqual(t.choose_lut_slot(lut, set()), 1)

    def test_choose_slot_prefers_slot_free_in_mss(self):
        lut = [-1] * 370
        mss = [5] * 370
        mss[7] = -1
        self.assertEqual(t.choose_lut_slot(lut, set(), mss), 7)
        self.assertEqual(t.choose_lut_slot(lut, set(), [5] * 370), 0)  # falls back when none is free in MSS

    def test_no_free_slot(self):
        with self.assertRaises(t.ToolError):
            t.choose_lut_slot(list(range(370)), set())

    def test_set_entry_only_changes_two_bytes(self):
        sfx = make_sfx(22050, 3)
        out = t.set_lut_entry(sfx, 305, 99)
        self.assertEqual(t.read_lut(out)[305], 99)
        self.assertEqual(sum(a != b for a, b in zip(sfx, out)), 2)


class AudioTests(unittest.TestCase):
    def test_convert_doubles_rate(self):
        out = t.convert_wav(make_wav(11025, 200), 22050)
        with wave.open(io.BytesIO(out)) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 22050))
            self.assertAlmostEqual(w.getnframes(), 400, delta=2)
        self.assertEqual(out[36:40], b"data")  # plain 44-byte header

    def test_linear_fallback_close_to_expected_length(self):
        pcm = struct.pack("<h", 500) * 100
        out = t._resample_linear(pcm, 11025, 22050)
        self.assertEqual(len(out), 400)

    def test_append_wav(self):
        sfx = make_sfx(22050, 4)
        new, number = t.append_wav_to_sfx(sfx, make_wav(22050))
        self.assertEqual(number, 4)
        self.assertEqual(len(t.find_wavs(new)), 5)
        with self.assertRaises(t.ToolError):
            t.append_wav_to_sfx(sfx + b"junk", make_wav(22050))


class InstallRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        g = self.game = self.tmp.name
        for d in ("2/DATA", "2/SFX", "3/DATA", "3/DATA/LA", "3/SFX"):
            os.makedirs(os.path.join(g, d))
        # TR2: one level that maps ID 62 -> SoundDetails #1 -> SampleIndices[1] (= 10 + 1 = wav #11)
        tr2 = make_level([5, t.SOUND_ID, 70])
        open(os.path.join(g, "2", "DATA", "BOAT.TR2"), "wb").write(tr2)
        open(os.path.join(g, "2", "SFX", "MAIN.SFX"), "wb").write(make_sfx(11025, 14))
        # SoundDetails entries in make_level use sample = index, so ID 62 (index 1) -> SampleIndices[1] -> 11
        for name in ("A.TR2", "B.TR2"):
            open(os.path.join(g, "3", "DATA", name), "wb").write(make_level([1, 2, 3]))
        open(os.path.join(g, "3", "DATA", "LA", "GOLD.TR2"), "wb").write(make_level([1, 2, 3, 4]))
        open(os.path.join(g, "3", "SFX", "MAIN.SFX"), "wb").write(make_sfx(22050, 6))
        self.orig = {n: open(os.path.join(g, "3", s, n), "rb").read()
                     for s, n in (("DATA", "A.TR2"), ("DATA", "B.TR2"), ("DATA/LA", "GOLD.TR2"), ("SFX", "MAIN.SFX"))}

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        return t.main(list(argv) + ["--game-dir", self.game])

    def read3(self, sub, name):
        return open(os.path.join(self.game, "3", *sub.split("/"), name), "rb").read()

    def test_install_status_restore(self):
        self.assertEqual(self.run_cmd("install"), 0)
        for sub, name in (("DATA", "A.TR2"), ("DATA", "B.TR2"), ("DATA/LA", "GOLD.TR2")):
            sec = t.parse_sound_section(self.read3(sub, name))
            self.assertNotEqual(sec["smap"][t.SOUND_ID], -1)
        sfx = self.read3("SFX", "MAIN.SFX")
        wavs = t.find_wavs(sfx)
        self.assertEqual(len(wavs), 7)
        self.assertEqual(t.wav_rate(sfx, wavs[-1][0]), 22050)
        # Gold levels reach the new wav (#6) through a free slot of the sample table; main levels directly
        lut, orig_lut = t.read_lut(sfx), t.read_lut(self.orig["MAIN.SFX"])
        changed = [i for i in range(370) if lut[i] != orig_lut[i]]
        self.assertEqual(len(changed), 1)
        slot = changed[0]
        self.assertEqual((orig_lut[slot], lut[slot]), (-1, 6))
        self.assertEqual(self.last_sample("DATA", "A.TR2"), 6)
        self.assertEqual(self.last_sample("DATA/LA", "GOLD.TR2"), slot)
        # second run is a no-op in effect (idempotent)
        before = {n: self.read3("DATA", n) for n in ("A.TR2", "B.TR2")}
        self.assertEqual(self.run_cmd("install"), 0)
        self.assertEqual(before, {n: self.read3("DATA", n) for n in before})
        self.assertEqual(self.run_cmd("status"), 0)
        # restore gives back the exact originals
        self.assertEqual(self.run_cmd("restore"), 0)
        self.assertEqual(self.read3("DATA", "A.TR2"), self.orig["A.TR2"])
        self.assertEqual(self.read3("DATA", "B.TR2"), self.orig["B.TR2"])
        self.assertEqual(self.read3("DATA/LA", "GOLD.TR2"), self.orig["GOLD.TR2"])
        self.assertEqual(self.read3("SFX", "MAIN.SFX"), self.orig["MAIN.SFX"])

    def last_sample(self, sub, name):
        d = self.read3(sub, name)
        sec = t.parse_sound_section(d)
        return struct.unpack_from("<I", d, sec["p_si"] + 4 + 4 * (sec["n_si"] - 1))[0]

    def test_no_gold_leaves_gold_levels_alone(self):
        self.assertEqual(self.run_cmd("install", "--no-gold"), 0)
        # without Gold the sample table is left untouched
        self.assertEqual(self.read3("SFX", "MAIN.SFX")[:740], self.orig["MAIN.SFX"][:740])
        self.assertEqual(self.read3("DATA/LA", "GOLD.TR2"), self.orig["GOLD.TR2"])
        self.assertFalse(os.path.exists(os.path.join(self.game, "3", t.BACKUP_NAME, "LA")))
        self.assertNotEqual(self.read3("DATA", "A.TR2"), self.orig["A.TR2"])
        # a later full install then picks up the Gold levels too
        self.assertEqual(self.run_cmd("install"), 0)
        self.assertNotEqual(self.read3("DATA/LA", "GOLD.TR2"), self.orig["GOLD.TR2"])
        self.assertEqual(self.run_cmd("restore"), 0)
        self.assertEqual(self.read3("DATA/LA", "GOLD.TR2"), self.orig["GOLD.TR2"])

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_cmd("install", "--dry-run"), 0)
        self.assertFalse(os.path.exists(os.path.join(self.game, "3", t.BACKUP_NAME)))
        self.assertEqual(self.read3("DATA", "A.TR2"), self.orig["A.TR2"])

    def test_changed_file_requires_force(self):
        self.assertEqual(self.run_cmd("install"), 0)
        path = os.path.join(self.game, "3", "DATA", "A.TR2")
        open(path, "wb").write(make_level([1, 2, 3, 4]))  # e.g. a game update
        self.assertEqual(self.run_cmd("install"), 1)
        self.assertEqual(self.run_cmd("install", "--force"), 0)

    def test_missing_game_dir(self):
        self.assertEqual(t.main(["status", "--game-dir", os.path.join(self.game, "nope")]), 1)


if __name__ == "__main__":
    unittest.main()
