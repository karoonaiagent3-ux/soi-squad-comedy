# soi-squad-kit — rules for agents and humans

1. **Read `spec.json` first.** It is the single source of truth: character keys,
   English display names, registered faces, accessory props and TTS voices.
2. **Characters are only ever drawn by this kit** (`soi_squad.render_character`).
   Never redraw a character from memory anywhere else. The QA gate checks every
   rendered sprite against `spec_version`.
3. **Never simplify a character for animation.** Canon details (see each
   character's `canon` list) must always be visible: Uncle Sonny's sweat drop,
   brow hairs, under-eye lines, red-striped towel on his LEFT shoulder and the
   grill holding the moo-ping tray; Kit's headset mic, keychain and plus-sign pin;
   Poppy's flower, star and bubble tea; Boss Benny's gold tooth, chain and cash fan.
4. **Adding a face, body or prop:**
   - draw it in `soi_squad/parts.py` (local units: 600 x 1000 box, feet at y=1000),
   - register it in `spec.json` (`faces` / `accessory`),
   - bump `spec_version` (minor for additions, major for redesigns) and add a
     `changelog` entry,
   - run `python soi-squad-kit/render.py --out before.png` on the old commit and
     `--out after.png` on the new one and compare the two contact sheets.
5. Every character needs at least 4 faces including `talk_open` and
   `talk_closed` (mouth flaps alternate between them from TTS loudness).
6. Reference art: `assets/reference/soi_squad_detailed.png` (kept out of git if
   media rules forbid it; the owner holds the master copy).
