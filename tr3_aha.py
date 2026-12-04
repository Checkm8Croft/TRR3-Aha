#!/usr/bin/env python3
"""
tr3_aha.py - Enable Lara's pickup "aha" in Tomb Raider III Remastered.

TR3's pickup animation triggers sound ID 62 (like TR2), but no TR3 level maps
that ID and TR3's MAIN.SFX has no matching sample, so the game stays silent.
This tool:
  1. extracts the "aha" sample from YOUR OWN Tomb Raider II Remastered install
     (nothing from the game is shipped with this tool),
  2. converts it to the TR3 sample format and appends it to TR3's MAIN.SFX,
  3. enables sound ID 62 in every TR3 level (.TR2),
  4. for the Gold levels (The Lost Artifact, 3\\DATA\\LA), which reach samples through the
     370-entry lookup table at the start of MAIN.SFX, also claims one free table slot.

Commands: install | restore | status      (stdlib only, Python 3.8+)
Originals are backed up to <game>/3/_backup_aha/ and never overwritten.
"""
import argparse
import array
import hashlib
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import wave

SOUND_ID = 62
SOUNDMAP_ENTRIES = 370          # TR2 and TR3 level files
SD_SIZE = 8                     # SoundDetails entry size (TR2 and TR3)
# TR3 SoundDetails: Sample u16, Volume u8, Range u8, Chance u8, Pitch u8, Characteristics u16
NEW_VOLUME, NEW_RANGE, NEW_CHANCE, NEW_PITCH, NEW_CHARS = 204, 13, 0, 0, 0x0004
BACKUP_NAME = "_backup_aha"
MANIFEST_NAME = "manifest.json"
DEFAULT_GAME_DIRS = [
    r"C:\Program Files (x86)\Steam\steamapps\common\Tomb Raider I-III Remastered",
    r"C:\Program Files\Steam\steamapps\common\Tomb Raider I-III Remastered",
]


class ToolError(Exception):
    pass


# --------------------------------------------------------------------------- helpers

def md5_bytes(data):
    return hashlib.md5(data).hexdigest()


def md5_file(path):
    with open(path, "rb") as f:
        return md5_bytes(f.read())


def read_file(path):
    with open(path, "rb") as f:
        return f.read()


def write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_aha_")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def list_ext(directory, ext):
    return sorted(n for n in os.listdir(directory) if n.upper().endswith(ext.upper()))


def find_wavs(data):
    """Return [(offset, size)] for every RIFF/WAVE blob in a Remastered MAIN.SFX."""
    return [(m.start(), struct.unpack_from("<I", data, m.start() + 4)[0] + 8)
            for m in re.finditer(b"RIFF", data) if data[m.start() + 8:m.start() + 12] == b"WAVE"]


def parse_sound_section(d):
    """
    Locate the sound section at the end of a TR2/TR3 level file:
      SoundMap[370] (int16) | NumSoundDetails (u32) | SoundDetails[n] (8 bytes)
      | NumSampleIndices (u32) | SampleIndices[m] (u32)
    Walks back from EOF and validates (every map entry is -1 or a valid index, and the
    number of enabled entries equals NumSoundDetails).
    """
    size = len(d)
    for n_si in range(4000):
        p_si = size - 4 * n_si - 4
        if p_si < 0:
            break
        if struct.unpack_from("<I", d, p_si)[0] != n_si:
            continue
        for n_sd in range(4000):
            p_sd = p_si - SD_SIZE * n_sd - 4
            if p_sd < SOUNDMAP_ENTRIES * 2:
                break
            if struct.unpack_from("<I", d, p_sd)[0] != n_sd:
                continue
            p_map = p_sd - SOUNDMAP_ENTRIES * 2
            smap = list(struct.unpack_from("<%dh" % SOUNDMAP_ENTRIES, d, p_map))
            if all(v == -1 or 0 <= v < n_sd for v in smap) and sum(v != -1 for v in smap) == n_sd:
                return dict(p_map=p_map, smap=smap, n_sd=n_sd, p_sd=p_sd, n_si=n_si, p_si=p_si)
    raise ToolError("sound section not found (unexpected file layout)")


# --------------------------------------------------------------------------- audio

def _resample_linear(pcm, src_rate, dst_rate):
    samples = array.array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    n = len(samples)
    n_out = n * dst_rate // src_rate
    out = array.array("h")
    for i in range(n_out):
        pos = i * src_rate / dst_rate
        i0 = int(pos)
        frac = pos - i0
        s0 = samples[min(i0, n - 1)]
        s1 = samples[min(i0 + 1, n - 1)]
        out.append(int(round(s0 + (s1 - s0) * frac)))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def resample(pcm, src_rate, dst_rate):
    try:
        import audioop  # removed in Python 3.13
        return audioop.ratecv(pcm, 2, 1, src_rate, dst_rate, None)[0]
    except ImportError:
        return _resample_linear(pcm, src_rate, dst_rate)


def convert_wav(wav_bytes, target_rate):
    """Return a mono 16-bit PCM WAV at target_rate (standard 44-byte header)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        pcm = w.readframes(w.getnframes())
    if (ch, width) != (1, 2):
        raise ToolError("unexpected source sample format (channels=%d, bytes/sample=%d)" % (ch, width))
    if rate != target_rate:
        pcm = resample(pcm, rate, target_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(target_rate)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_rate(data, offset):
    return struct.unpack_from("<I", data, offset + 24)[0]


# --------------------------------------------------------------------------- extraction / patching

def extract_tr2_aha(tr2_dir):
    """Find the sample TR2 plays for sound ID 62 and return (wav_bytes, source_level, sample_number)."""
    data_dir = os.path.join(tr2_dir, "DATA")
    sfx_path = os.path.join(tr2_dir, "SFX", "MAIN.SFX")
    if not os.path.isdir(data_dir) or not os.path.isfile(sfx_path):
        raise ToolError("TR2 Remastered files not found in %s" % tr2_dir)
    for name in list_ext(data_dir, ".TR2"):
        d = read_file(os.path.join(data_dir, name))
        try:
            sec = parse_sound_section(d)
        except ToolError:
            continue
        v = sec["smap"][SOUND_ID]
        if v == -1:
            continue
        sample, _vol, _chance, chars = struct.unpack_from("<HHHH", d, sec["p_sd"] + 4 + SD_SIZE * v)
        if ((chars >> 2) & 0xF) < 1 or sample >= sec["n_si"]:
            continue
        number = struct.unpack_from("<I", d, sec["p_si"] + 4 + 4 * sample)[0]
        sfx = read_file(sfx_path)
        wavs = find_wavs(sfx)
        if number >= len(wavs):
            raise ToolError("TR2 sample number %d out of range" % number)
        off, size = wavs[number]
        return sfx[off:off + size], name, number
    raise ToolError("no TR2 level maps sound ID %d" % SOUND_ID)


def level_has_sound(d):
    """True if sound ID 62 is already mapped in this level (False if the layout is unreadable)."""
    try:
        return parse_sound_section(d)["smap"][SOUND_ID] != -1
    except ToolError:
        return False


def patch_level(d, new_sample_number):
    """Return patched level bytes, or None if ID 62 is already mapped."""
    sec = parse_sound_section(d)
    smap, n_sd, n_si = sec["smap"], sec["n_sd"], sec["n_si"]
    if smap[SOUND_ID] != -1:
        return None
    sd_block = d[sec["p_sd"] + 4:sec["p_sd"] + 4 + SD_SIZE * n_sd]
    si_block = d[sec["p_si"] + 4:sec["p_si"] + 4 + 4 * n_si]
    smap[SOUND_ID] = n_sd
    new_sd = struct.pack("<HBBBBH", n_si, NEW_VOLUME, NEW_RANGE, NEW_CHANCE, NEW_PITCH, NEW_CHARS)
    tail = (struct.pack("<%dh" % SOUNDMAP_ENTRIES, *smap)
            + struct.pack("<I", n_sd + 1) + sd_block + new_sd
            + struct.pack("<I", n_si + 1) + si_block + struct.pack("<I", new_sample_number))
    return d[:sec["p_map"]] + tail


def append_wav_to_sfx(sfx, wav):
    wavs = find_wavs(sfx)
    last_off, last_size = wavs[-1]
    if last_off + last_size != len(sfx):
        raise ToolError("MAIN.SFX has trailing data after the last sample; refusing to modify it")
    return sfx + wav, len(wavs)


LUT_BYTES = SOUNDMAP_ENTRIES * 2   # MAIN.SFX starts with 370 x int16


def read_lut(blob):
    """The 370-entry table at the start of MAIN.SFX / MISSINGSOUNDS.MSS (-1 = unused)."""
    return list(struct.unpack_from("<%dh" % SOUNDMAP_ENTRIES, blob, 0))


def referenced_samples(level_blobs):
    """All sample numbers listed in the SampleIndices of the given levels."""
    used = set()
    for d in level_blobs:
        sec = parse_sound_section(d)
        used.update(struct.unpack_from("<%dI" % sec["n_si"], d, sec["p_si"] + 4))
    return used


def choose_lut_slot(lut, used_by_gold, mss_lut=None):
    """
    Gold levels reach samples through the table at the start of MAIN.SFX: sample number n
    means wav number lut[n]. Pick the smallest unused slot (lut[n] == -1, not referenced by
    any Gold level); prefer one that is also unused in MISSINGSOUNDS.MSS when available.
    """
    free = [i for i in range(SOUNDMAP_ENTRIES) if lut[i] == -1 and i not in used_by_gold]
    if mss_lut is not None:
        free_both = [i for i in free if mss_lut[i] == -1]
        if free_both:
            return free_both[0]
    if not free:
        raise ToolError("no free slot in the MAIN.SFX sample table for the Gold levels")
    return free[0]


def set_lut_entry(sfx, slot, wav_number):
    head = bytearray(sfx[:LUT_BYTES])
    struct.pack_into("<h", head, slot * 2, wav_number)
    return bytes(head) + sfx[LUT_BYTES:]


# --------------------------------------------------------------------------- game layout

def resolve_game_dir(arg):
    candidates = [arg] if arg else ([os.environ["TRR_DIR"]] if os.environ.get("TRR_DIR") else DEFAULT_GAME_DIRS)
    for c in candidates:
        if c and os.path.isdir(os.path.join(c, "3", "DATA")) and os.path.isdir(os.path.join(c, "2", "DATA")):
            return c
    raise ToolError("game folder not found; pass --game-dir <Tomb Raider I-III Remastered folder> "
                    "(it must contain the '2' and '3' folders)")


def tr3_files(tr3, include_gold=True):
    """
    Return [(key, relpath)] for every file the tool may change. `key` is the name used in the
    backup folder and in the manifest: the plain file name, or 'LA/<name>' for Gold levels.
    """
    data = os.path.join(tr3, "DATA")
    files = [(n, os.path.join("DATA", n)) for n in list_ext(data, ".TR2")]
    la = os.path.join(data, "LA")
    if include_gold and os.path.isdir(la):
        files += [("LA/" + n, os.path.join("DATA", "LA", n)) for n in list_ext(la, ".TR2")]
    files.append(("MAIN.SFX", os.path.join("SFX", "MAIN.SFX")))
    return files


def key_to_rel(key):
    if key.upper() == "MAIN.SFX":
        return os.path.join("SFX", "MAIN.SFX")
    if key.startswith("LA/"):
        return os.path.join("DATA", "LA", key[3:])
    return os.path.join("DATA", key)


def backup_path(backup, key):
    return os.path.join(backup, *key.split("/"))


def load_manifest(backup):
    path = os.path.join(backup, MANIFEST_NAME)
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"version": 1, "sound_id": SOUND_ID, "files": {}}


def save_manifest(backup, manifest):
    write_atomic(os.path.join(backup, MANIFEST_NAME), json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))


# --------------------------------------------------------------------------- commands

def cmd_install(args):
    game = resolve_game_dir(args.game_dir)
    tr3, tr2 = os.path.join(game, "3"), os.path.join(game, "2")
    backup = os.path.join(tr3, BACKUP_NAME)
    manifest = load_manifest(backup)
    targets = tr3_files(tr3, include_gold=not args.no_gold)

    # 1) Make sure every original is backed up, and decide which bytes are "original".
    originals = {}
    for key, rel in targets:
        cur = os.path.join(tr3, rel)
        bak = backup_path(backup, key)
        known = manifest["files"].get(key)
        cur_md5 = md5_file(cur)
        if os.path.exists(bak):
            bak_md5 = md5_file(bak)
            if known and bak_md5 != known["original_md5"]:
                raise ToolError("backup of %s does not match the manifest; aborting" % key)
            if known and cur_md5 not in (known["original_md5"], known["patched_md5"]):
                if not args.force:
                    raise ToolError("%s changed since the last install (game update or another mod); "
                                    "re-run with --force to treat the current file as the new original" % key)
                if not args.dry_run:
                    shutil.copy2(cur, bak)
                originals[key] = read_file(cur)
            else:
                originals[key] = read_file(bak)
        else:
            data = read_file(cur)
            if key.upper().endswith(".TR2") and level_has_sound(data):
                raise ToolError("%s already has sound %d enabled and no backup exists; "
                                "restore the original file first (Steam: verify integrity)" % (key, SOUND_ID))
            if not args.dry_run:
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(cur, bak)
            originals[key] = data

    # 2) Sample: extract from TR2, convert to the TR3 sample format.
    sfx_orig = originals["MAIN.SFX"]
    wavs = find_wavs(sfx_orig)
    target_rate = wav_rate(sfx_orig, wavs[0][0])
    wav_raw, src_level, src_number = extract_tr2_aha(tr2)
    wav = convert_wav(wav_raw, target_rate)
    print("sample: TR2 sample #%d (via %s), converted to %d Hz, %d bytes" % (src_number, src_level, target_rate, len(wav)))
    new_sfx, new_number = append_wav_to_sfx(sfx_orig, wav)

    # Gold levels (3\\DATA\\LA) go through the lookup table at the start of MAIN.SFX, so they need a
    # table slot that points at the new wav; main-campaign levels use the wav number directly.
    gold_keys = [k for k, _ in targets if k.startswith("LA/")]
    gold_slot = None
    if gold_keys:
        mss_path = os.path.join(tr3, "DATA", "DLC", "MISSINGSOUNDS.MSS")
        mss_lut = None
        if os.path.isfile(mss_path) and os.path.getsize(mss_path) >= LUT_BYTES:
            mss_lut = read_lut(read_file(mss_path))
        gold_slot = choose_lut_slot(read_lut(sfx_orig), referenced_samples(originals[k] for k in gold_keys), mss_lut)
        new_sfx = set_lut_entry(new_sfx, gold_slot, new_number)
        print("gold: sample table slot %d -> wav #%d" % (gold_slot, new_number))

    # 3) Patch levels.
    files = {}
    for key, rel in targets:
        if key == "MAIN.SFX":
            continue
        orig = originals[key]
        try:
            patched = patch_level(orig, gold_slot if key.startswith("LA/") else new_number)
        except ToolError as e:
            print("  %-18s skipped (%s)" % (key, e))
            continue
        if patched is None:
            print("  %-18s skipped (sound %d already mapped in the original)" % (key, SOUND_ID))
            continue
        files[key] = (rel, md5_bytes(orig), patched)
        print("  %-18s ok (+%d bytes)" % (key, len(patched) - len(orig)))

    if args.dry_run:
        print("dry run: %d level(s) would be patched, MAIN.SFX %d -> %d samples" % (len(files), len(wavs), len(wavs) + 1))
        return

    for key, (rel, orig_md5, patched) in files.items():
        write_atomic(os.path.join(tr3, rel), patched)
        manifest["files"][key] = {"original_md5": orig_md5, "patched_md5": md5_bytes(patched)}
    write_atomic(os.path.join(tr3, key_to_rel("MAIN.SFX")), new_sfx)
    manifest["files"]["MAIN.SFX"] = {"original_md5": md5_bytes(sfx_orig), "patched_md5": md5_bytes(new_sfx)}
    save_manifest(backup, manifest)
    print("done: %d level(s) patched, MAIN.SFX now has %d samples. Backups in %s" % (len(files), len(wavs) + 1, backup))


def cmd_restore(args):
    game = resolve_game_dir(args.game_dir)
    tr3 = os.path.join(game, "3")
    backup = os.path.join(tr3, BACKUP_NAME)
    if not os.path.isdir(backup):
        raise ToolError("no backup folder found at %s" % backup)
    count = 0
    for root, _dirs, names in os.walk(backup):
        for name in sorted(names):
            full = os.path.join(root, name)
            key = os.path.relpath(full, backup).replace(os.sep, "/")
            if key == MANIFEST_NAME:
                continue
            dst = os.path.join(tr3, key_to_rel(key))
            data = read_file(full)
            if args.dry_run:
                print("  would restore %s" % key)
                continue
            write_atomic(dst, data)
            if md5_file(dst) != md5_bytes(data):
                raise ToolError("verification failed for %s" % key)
            count += 1
    if args.dry_run:
        return
    if args.remove_backup:
        shutil.rmtree(backup)
    print("restored %d file(s)%s" % (count, " and removed the backup folder" if args.remove_backup else ""))


def cmd_status(args):
    game = resolve_game_dir(args.game_dir)
    tr3 = os.path.join(game, "3")
    manifest = load_manifest(os.path.join(tr3, BACKUP_NAME))
    patched = 0
    levels = [(k, r) for k, r in tr3_files(tr3, include_gold=not args.no_gold) if k != "MAIN.SFX"]
    for key, rel in levels:
        d = read_file(os.path.join(tr3, rel))
        try:
            mapped = parse_sound_section(d)["smap"][SOUND_ID] != -1
        except ToolError:
            print("  %-18s unreadable" % key)
            continue
        patched += mapped
        print("  %-18s %s" % (key, "patched" if mapped else "original"))
    sfx = read_file(os.path.join(tr3, key_to_rel("MAIN.SFX")))
    known = manifest["files"].get("MAIN.SFX")
    state = "unknown (no manifest)" if not known else (
        "patched" if md5_bytes(sfx) == known["patched_md5"] else
        "original" if md5_bytes(sfx) == known["original_md5"] else "modified by something else")
    print("MAIN.SFX: %d samples, %s" % (len(find_wavs(sfx)), state))
    print("levels with sound %d enabled: %d / %d" % (SOUND_ID, patched, len(levels)))


def main(argv=None):
    p = argparse.ArgumentParser(description="Enable Lara's pickup 'aha' in Tomb Raider III Remastered.")
    p.add_argument("command", choices=["install", "restore", "status"])
    p.add_argument("--game-dir", help="'Tomb Raider I-III Remastered' folder (contains '2' and '3'); "
                                      "default: Steam location or $TRR_DIR")
    p.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    p.add_argument("--force", action="store_true", help="install: accept files changed since last install")
    p.add_argument("--no-gold", action="store_true", help="install/status: leave the Gold levels (3\\DATA\\LA) alone")
    p.add_argument("--remove-backup", action="store_true", help="restore: delete the backup folder afterwards")
    args = p.parse_args(argv)
    try:
        {"install": cmd_install, "restore": cmd_restore, "status": cmd_status}[args.command](args)
    except ToolError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
