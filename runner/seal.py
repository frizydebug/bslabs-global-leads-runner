"""Encrypt one part's results for the private side (sealed box, X25519). Only the holder of the matching private key, the Google Cloud
job, can open it, so the public repo only ever carries unreadable blobs.  python3 -m runner.seal IN_DIR OUT_FILE"""
import base64, gzip, json, sys
from pathlib import Path
from nacl.public import PublicKey, SealedBox
CODE = Path(__file__).resolve().parent.parent

def seal(obj):
    pk = PublicKey(base64.b64decode((CODE / "config/results_pubkey.txt").read_text().strip()))
    return SealedBox(pk).encrypt(gzip.compress(json.dumps(obj, ensure_ascii=False).encode()))

if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    leads = [json.loads(l) for l in (src / "leads.jsonl").read_text().splitlines() if l.strip()] if (src / "leads.jsonl").exists() else []
    excl = json.loads((src / "excluded.json").read_text() or "[]") if (src / "excluded.json").exists() else []
    dst.parent.mkdir(parents=True, exist_ok=True); dst.write_bytes(seal({"leads": leads, "excluded": excl}))
    print(json.dumps({"sealed_leads": len(leads), "sealed_excluded": len(excl)}))
