"""Verify the shared Flutter plugin registrations from the repository root."""

import argparse
from pathlib import Path
import sys

PUBSPEC = Path("flutter_debug_control_plane/pubspec.yaml")
PLUGIN = "DebugControlPlaneFlutterPlugin"
APPLE = {"pluginClass": PLUGIN, "sharedDarwinSource": True}
EXPECTED = {
    "android": {"package": "com.pantas.debug.controlplane.flutter", "pluginClass": PLUGIN},
    "ios": APPLE,
    "macos": APPLE,
    "windows": {"pluginClass": PLUGIN + "CApi"},
    "linux": {"pluginClass": PLUGIN},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--shared", required=True, action="store_true")
    parser.parse_args()
    try:
        import yaml
    except ImportError as error:
        sys.exit(f"{PUBSPEC}: PyYAML required: {error}")

    try:
        platforms = yaml.safe_load(PUBSPEC.read_text())
        for field in ("flutter", "plugin", "platforms"):
            if not isinstance(platforms, dict) or field not in platforms:
                raise ValueError(f"expected mapping with {field!r}, got {platforms!r}")
            platforms = platforms[field]
        if not isinstance(platforms, dict) or platforms.keys() != EXPECTED.keys():
            raise ValueError(f"expected platforms {list(EXPECTED)}, got {platforms!r}")
        for name, registration in EXPECTED.items():
            actual = platforms[name]
            if actual != registration or (
                name in ("ios", "macos") and actual["sharedDarwinSource"] is not True
            ):
                raise ValueError(f"{name}: expected {registration!r}, got {actual!r}")
    except (OSError, ValueError, yaml.YAMLError) as error:
        sys.exit(f"{PUBSPEC}: {error}")
    print(f"{PUBSPEC}: verified {', '.join(EXPECTED)} registrations")


if __name__ == "__main__":
    main()
