"""Sign the Android release with the private GitHub Actions secret."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
SDK = Path(os.environ.get("ANDROID_SDK_ROOT") or os.environ["ANDROID_HOME"])
TOOLS = SDK / "build-tools" / "35.0.0"
UNSIGNED = ROOT / "app/build/outputs/apk/release/app-release-unsigned.apk"
DEST = ROOT / "release"
APK = DEST / "BenedictShorts.apk"
EXPECTED_CERT = "4b8d154f898233109f269b067286d0e7c407e7e5e823135ee3a9ee5972cfa5d0"
RELEASE_ROOT = "https://github.com/benedict17061992/benedict-shorts/releases"

def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)

def main():
    bundle = json.loads(os.environ["BENEDICT_SIGNING_KEY"])
    password = bundle["password"]
    if not re.fullmatch(r"[a-f0-9]{48}", password):
        raise ValueError("Invalid signing secret")
    print("::add-mask::" + password, flush=True)
    DEST.mkdir(exist_ok=True)
    env = os.environ.copy()
    env["BENEDICT_KEY_PASSWORD"] = password
    env.pop("BENEDICT_SIGNING_KEY", None)
    with tempfile.TemporaryDirectory() as temp:
        key = Path(temp) / "signing.p12"
        key.write_bytes(base64.b64decode(bundle["keystore"], validate=True))
        key.chmod(0o600)
        aligned = Path(temp) / "aligned.apk"
        run(TOOLS / "zipalign", "-P", "16", "-f", "4", UNSIGNED, aligned)
        run(TOOLS / "apksigner", "sign", "--ks", key, "--ks-type", "PKCS12", "--ks-key-alias", "benedict", "--ks-pass", "env:BENEDICT_KEY_PASSWORD", "--key-pass", "env:BENEDICT_KEY_PASSWORD", "--out", APK, aligned, env=env)
        verified = run(TOOLS / "apksigner", "verify", "--verbose", "--print-certs", APK, capture_output=True, text=True, env=env).stdout
        digest = re.search(r"certificate SHA-256 digest:\s*([a-fA-F0-9:]+)", verified)
        if not digest or digest.group(1).replace(":", "").lower() != EXPECTED_CERT:
            APK.unlink(missing_ok=True)
            raise ValueError("Unexpected signing certificate")
        print("Verified permanent signing certificate.")
    badging = run(TOOLS / "aapt", "dump", "badging", APK, capture_output=True, text=True).stdout
    match = re.search(r"package: name='com\.benedict\.shorts' versionCode='(\d+)' versionName='([^']+)'", badging)
    if not match:
        raise ValueError("Unexpected package metadata")
    version = int(match.group(1))
    (DEST / "update.json").write_text(json.dumps({
        "versionCode": version,
        "versionName": match.group(2),
        "apkUrl": f"{RELEASE_ROOT}/download/android-v{version}/BenedictShorts.apk",
        "sha256": hashlib.sha256(APK.read_bytes()).hexdigest()
    }, indent=2) + "\n")
    print(f"Release version {version} is signed and verified.")

if __name__ == "__main__":
    main()
