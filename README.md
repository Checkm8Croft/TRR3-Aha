# TR3 Remastered – Lara's pickup "Aha!"

Gives Lara the "aha" she says when picking up an item in *Tomb Raider II*, in
*Tomb Raider III Remastered* (part of *Tomb Raider I-III Remastered*).

TR3's pickup animation already triggers sound ID 62, exactly like TR2, but no TR3 level
enables that sound and TR3's `MAIN.SFX` has no matching sample, so the game stays silent.
`tr3_aha.py` fixes both: it enables sound 62 in every TR3 level and adds the sample.

## What it does

1. Finds the sample TR2 plays for sound 62 and extracts it **from your own TR2 Remastered
   install** (no game audio is distributed with this tool).
2. Converts it to TR3's sample format (mono, 16-bit, 22050 Hz) and appends it to
   `3\SFX\MAIN.SFX`.
3. Adds a sound entry for ID 62 to the end of all 22 TR3 level files (`3\DATA\*.TR2`) and the
   6 Gold levels (*The Lost Artifact*, `3\DATA\LA\*.TR2`).

Gold levels reach samples through a lookup table at the start of `MAIN.SFX` (see
[docs/FORMAT_NOTES.md](docs/FORMAT_NOTES.md)), so for them the tool also claims one unused table slot.

Originals are saved to `3\_backup_aha\` first and are never overwritten.

## Requirements

- Tomb Raider I-III Remastered (Steam), with **both** TR2 and TR3 files installed
- Python 3.8+ (standard library only)

## Usage

Close the game first, then run from this folder:

```
py -3 tr3_aha.py status      # show what is currently patched
py -3 tr3_aha.py install     # back up originals and apply the patch
py -3 tr3_aha.py restore     # put the original files back
```

`install.bat` and `restore.bat` are double-click wrappers for the same commands.

The game folder is auto-detected for the default Steam location. Otherwise pass it
(or set `TRR_DIR`), pointing at the folder that contains the `2` and `3` directories:

```
py -3 tr3_aha.py install --game-dir "D:\Games\Tomb Raider I-III Remastered"
```

Other options: `--dry-run` (show changes without writing), `--no-gold` (leave the Gold levels
alone), `--force` (accept files that changed since the last install), `--remove-backup` (with
`restore`: delete the backup folder).

## Notes and limitations

- **Verified in game:** TR3 Remastered, level JUNGLE – the "aha" plays on pickups at normal
  speed – and the Gold levels (*The Lost Artifact*). The other main levels are patched with the
  identical procedure as JUNGLE but have not each been playtested.
- `MAIN.SFX` is replaced as a whole, so this conflicts with other mods that also replace
  TR3's `MAIN.SFX`. Install order matters; `restore` returns the vanilla file.
- A Steam update or "Verify integrity of game files" restores the originals. Run `install`
  again afterwards (`--force` if the tool reports changed files).
- Language folders (`3\SFX\DE`, `FR`, …) are not touched; behaviour with them is untested.
- TR1 and TR2 are not modified.
- On Python 3.13+ the standard `audioop` module is gone, so a built-in linear resampler is
  used. Its output differs from the `audioop` result by at most 1 LSB.

## Development

```
python3 -m unittest discover -s tests -v
```

The tests build synthetic level and SFX files, so no game assets are needed.
File-format findings are in [docs/FORMAT_NOTES.md](docs/FORMAT_NOTES.md).

## Credits and legal

Format documentation: TRosettaStone (OpenTomb). Related tools: Main.sfx Modder
(Nexus Mods, TRR), TR-Rando / TRLevelReader (LostArtefacts).

Not affiliated with or endorsed by Square Enix, Crystal Dynamics, Aspyr or Nightdive.
*Tomb Raider* and related assets are their property. This repository contains only code;
you need your own legitimate copy of the game. MIT licensed (see `LICENSE`).
