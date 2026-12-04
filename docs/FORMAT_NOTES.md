# Format notes (TR2/TR3 Remastered)

Status labels: **verified** = checked on real game files or in game; **observed** = seen in
the data but not confirmed by other sources; **unknown** = not understood yet.

## Level files (`.TR2`)

- **Verified:** the sound section is at the very end of the file (22/22 TR3 levels, 3 TR2 levels):

  ```
  SoundMap[370]            int16 each, -1 = sound not available in this level
  NumSoundDetails          uint32
  SoundDetails[n]          8 bytes each
  NumSampleIndices         uint32
  SampleIndices[m]         uint32 each (sample number)
  ```
  The number of enabled `SoundMap` entries always equals `NumSoundDetails`. This is what the
  parser uses to validate its guess when walking back from EOF.
- **Verified:** `SoundDetails.Sample` indexes into `SampleIndices`; the value found there is
  the sample number used by the engine.
- TR2 `SoundDetails`: `Sample u16, Volume u16, Chance u16, Characteristics u16`.
  TR3 `SoundDetails`: `Sample u16, Volume u8, Range u8, Chance u8, Pitch u8, Characteristics u16`.
  Bits 2–5 of `Characteristics` hold the number of samples. (**observed**)
- Sound ID 62 in TR2 (BOAT, CATACOMB): volume 26213, chance 0, characteristics `0x0004`,
  one sample = sample number 72. In ASSAULT (no pickups) it is `-1`.
- **Verified:** in all 22 TR3 levels `SoundMap[62] == -1` before patching.
- TR3 values used by the patch: volume 204 (80% of 255, derived from TR2's 26213/32767),
  range 13, chance 0, pitch 0, characteristics `0x0004`.

## `MAIN.SFX`

- **Observed:** a 740-byte header (370 × int16) followed by `RIFF/WAVE` blobs back to back.
  TR2 has 412 blobs, TR3 has 414.
- **Verified:** level `SampleIndices` values refer to the blobs in file order
  (TR3 levels reference 0–413, i.e. all 414 samples).
- **Verified:** TR3 samples are mono, 16-bit, 22050 Hz with a plain 44-byte PCM header.
  The TR2 "aha" is 11025 Hz, 0.61 s, so it is resampled to 22050 Hz.
- **Verified in game:** appending a new blob at the end and pointing a new `SampleIndices`
  entry (sample number 414) at it works; the engine reads the sound map from the `.TR2`.
- **Verified:** the 740-byte header is the sample lookup table used by the **Gold** levels: a
  Gold level's sample number `n` means wav `header[n]` (`-1` = unused). Check: of 548 sound IDs
  that Gold levels share with JUNGLE, 525 resolve to exactly JUNGLE's wav through the table;
  all 254 sample numbers referenced by Gold levels have a valid entry.
- **Observed:** main-campaign levels use wav numbers directly (they reference 0–413, all 414
  wavs), so the table does not matter for them; leaving the table untouched worked for JUNGLE.
- TR3's samples contain no copy of the TR2 "aha" (no identical or same-size blob).

## Gold (The Lost Artifact, `3\DATA\LA`)

- **Verified:** 6 levels (CHUNNEL, SCOTLAND, SLINC, UNDERSEA, WILLSDEN, ZOO), same TR3 level
  format and sound-section layout; `SoundMap[62] == -1` in all of them.
- **Verified:** no separate Gold `MAIN.SFX`; Gold levels use `3\SFX\MAIN.SFX` but with their own
  sample numbering (e.g. sound ID 22 uses sample 27 in SCOTLAND and 28 in JUNGLE), translated by
  the table at the start of `MAIN.SFX` (see above).
- **Verified in game:** using the main-level approach (sample number 414) the Gold levels stay
  silent, because 414 is outside the 370-entry table. Pointing a free table slot at the new wav
  and using that slot number in the Gold levels' `SampleIndices` makes the "aha" play.
- Slot choice: the smallest entry that is `-1` in `MAIN.SFX`, not referenced by any Gold level
  and, when possible, also `-1` in `MISSINGSOUNDS.MSS` (slot 85 on the tested install).
- Backups of Gold levels go to `_backup_aha\LA\`; manifest keys are `LA/<name>`.

## Not investigated

- `3\DATA\DLC\MISSINGSOUNDS.MSS` (16,948 bytes). **Observed:** it starts with the same kind of
  370 × int16 table as `MAIN.SFX` (entry 62 is `-1`), has 328 used entries and no WAV data, and
  is followed by a table whose first count is 328. Purpose unknown; it is not needed for this patch.

- `.TRG`, `.PDP`, `.MAP`, `.TEX` companions (not needed for this change).
- Localised folders under `3\SFX\` (DE, ES, FR, IT, RU).
- `tomb3.dll` (present in the TR3 folder; game logic is presumably there, not analysed).
