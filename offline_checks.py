"""Run the offline tests with synthetic C/D readings in a disposable directory."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "BoBoard"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    # Only the temporary test installation contains these fabricated inputs.
    interview = "".join(f"Fixture line {n}\n" for n in range(190, 283))
    fixtures = {
        "archive-readme.md": "Synthetic archive introduction.\n",
        "what-makes-bo-bo.txt": "Header\n" * 189 + interview + "End of mock record.\n",
        "field-notes.txt": "Synthetic interview excerpt.\n" + interview,
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for path in SOURCE.glob("*.py"):
            shutil.copyfile(path, root / path.name)
        (root / "materials").mkdir()
        for name in ("constitution.md", "session.txt", "session-wait.txt", "task.txt"):
            shutil.copyfile(SOURCE / "materials" / name, root / "materials" / name)
        manifest = json.loads((SOURCE / "sources.json").read_bytes())
        for name, content in fixtures.items():
            data = content.encode()
            (root / "materials" / name).write_bytes(data)
            manifest["sha256"][name] = digest(data)
        manifest["note"] = "Synthetic offline tests only."
        manifest["omitted_inputs"] = []
        metadata = json.dumps(manifest).encode()
        (root / "sources.json").write_bytes(metadata)
        suite = root / "suite.py"
        code = suite.read_bytes()
        original = b"cd0ead3cf77ba642d3c4fcf642276312f9465f951e493bbca225de6b04ab0a07"
        if code.count(original) != 1:
            raise ValueError("Unexpected source manifest reference")
        suite.write_bytes(code.replace(original, digest(metadata).encode()))
        python = [sys.executable, "-B", "-X", "utf8"]
        print("Using artificial C and D readings and scripted responses.", flush=True)
        subprocess.run([*python, "checks.py"], cwd=root, check=True, stdout=subprocess.DEVNULL)
        print("Offline board checks passed.", flush=True)
        subprocess.run([*python, "-m", "unittest", "discover", "-p", "*checks.py"],
                       cwd=root, check=True)


if __name__ == "__main__":
    main()
