"""Distribuer le même contrat JWT dans les contextes Docker indépendants."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Vérifier sans modifier les fichiers."
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    source = (root / "users" / "auth.py").read_bytes()
    different = []
    for service in ("ui", "posts", "feed"):
        target = root / service / "auth.py"
        if not target.exists() or target.read_bytes() != source:
            different.append(service)
            if not args.check:
                target.write_bytes(source)
    if args.check and different:
        parser.exit(1, "Contrat JWT différent dans : " + ", ".join(different) + "\n")
    print("Contrat JWT identique dans Users, UI, Posts et Feed.")


if __name__ == "__main__":
    main()
