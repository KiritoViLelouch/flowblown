"""Create the optional data-only pack separately from a local, compatible Whisper model."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs import VOICE, digest, model_notice, verified, zip_file, zip_info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    pack = VOICE["pack_manifest"]()
    if args.model.stat().st_size != pack["bytes"]:
        raise ValueError("Unexpected model length")
    model = verified(args.model, pack["sha256"])
    license_path = model_notice(args.cache)
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / ("FlowBlown-Voice-" + pack["id"] + ".zip")
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        artifact = Path(tmp) / target.name
        with zipfile.ZipFile(artifact, "x") as bundle:
            zip_file(bundle, VOICE["PACK_LICENSE"], license_path)
            bundle.writestr(zip_info(VOICE["PACK_MANIFEST"]),
                            (json.dumps(pack, indent=2, sort_keys=True) + "\n").encode("utf8"))
            zip_file(bundle, VOICE["PACK_MODEL"], model)
        with zipfile.ZipFile(artifact) as bundle, bundle.open(VOICE["PACK_MODEL"]) as stream:
            if (hashlib.file_digest(stream, "sha256").hexdigest() != pack["sha256"]
                    or json.loads(bundle.read(VOICE["PACK_MANIFEST"])) != pack
                    or bundle.read(VOICE["PACK_LICENSE"]) != license_path.read_bytes()):
                raise ValueError("Incomplete voice pack")
        artifact.rename(target)
    print(digest(target), " ", target.name, sep="")


if __name__ == "__main__":
    main()
