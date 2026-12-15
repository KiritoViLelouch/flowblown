"""Write a checksum manifest for the selected main ZIP and its optional data pack."""
import argparse
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs import digest, VOICE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", type=Path, required=True)
    args = parser.parse_args()
    app = args.main
    with zipfile.ZipFile(app) as bundle:
        index = json.loads(bundle.read("HANDOFF.json"))
    pack = index["voice_pack"]
    if (pack != VOICE["pack_manifest"]()
            or app.name != 'FlowBlown-1.0-windows-x64-' + index["commit"][:10] + '.zip'):
        raise ValueError("Unexpected main application or pack")
    files = [app]
    data = app.with_name("FlowBlown-Voice-" + pack["id"] + ".zip")
    if data.exists():
        with zipfile.ZipFile(data) as bundle:
            if (sorted(bundle.namelist()) != sorted([VOICE["PACK_LICENSE"], VOICE["PACK_MANIFEST"], VOICE["PACK_MODEL"]])
                    or json.loads(bundle.read(VOICE["PACK_MANIFEST"])) != pack):
                raise ValueError("Incompatible voice pack")
        files.append(data)
    text = "".join(f"{digest(file)}  {file.name}\n" for file in files)
    target = app.with_name("SHA256SUMS.txt")
    if target.exists() and target.read_bytes() != text.encode("ascii"):
        raise FileExistsError(f"Choose a new output folder to preserve {target.name}")
    if not target.exists():
        target.write_bytes(text.encode("ascii"))
    print(text, end="")


if __name__ == "__main__":
    main()
