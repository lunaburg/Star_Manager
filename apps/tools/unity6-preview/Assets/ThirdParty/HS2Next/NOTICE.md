# HS2Next source reuse

Upstream: user-provided HS2Next, commit `d6db3c0b06dbe2ef904a0714ad1f215b876a21a3`.
HS2Next's own code is CC0-1.0; see LICENSE, CLEANROOM.md and THIRD_PARTY.md.
No game or mod assets, game assemblies, fonts, or upstream Unity packages were copied.

`upstream.json` records each retained file and its original SHA-256. MaterialCopies.cs and
the five receiving components are unchanged copies used by the Built-in preview.
The receiving components live outside an asmdef so their serialized identity stays Assembly-CSharp.

The preview renders the shaders supplied by the loaded resources. No upstream shaders or
shader mappings are bundled. The import script preserves original file bytes.
