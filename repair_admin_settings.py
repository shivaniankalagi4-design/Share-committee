"""Repair the administrator settings in app.py without importing the app."""

import ast
import shutil
from datetime import datetime
from pathlib import Path


PROJECT = Path(__file__).resolve().parent
APP_FILE = PROJECT / "app.py"

# Temporary known-good administrator settings.
# Change the password in app.py after confirming the application starts.
SETTINGS = {
    "ADMIN_NAME": "Shivani",
    "ADMIN_EMAIL": "shivani22@gmail.com",
    "ADMIN_PASSWORD": "Shi@#222",
}


def main():
    if not APP_FILE.is_file():
        raise SystemExit(
            "STOP: app.py was not found beside this repair script."
        )

    source = APP_FILE.read_text(encoding="utf-8-sig")

    try:
        tree = ast.parse(source, filename=str(APP_FILE))
    except SyntaxError as error:
        raise SystemExit(
            f"STOP: app.py has a syntax error: {error}"
        )

    # Locate the first direct assignment for each administrator setting.
    found = {}

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue

        if len(node.targets) != 1:
            continue

        target = node.targets[0]

        if not isinstance(target, ast.Name):
            continue

        name = target.id

        if name in SETTINGS and name not in found:
            found[name] = node

    missing = [
        name for name in SETTINGS
        if name not in found
    ]

    if missing:
        raise SystemExit(
            "STOP: Could not locate these settings in app.py: "
            + ", ".join(missing)
            + ". No changes were made."
        )

    # Replace only the settings, leaving validation and functions intact.
    lines = source.splitlines(keepends=True)

    replacements = []

    for name, node in found.items():
        replacements.append(
            (
                node.lineno - 1,
                node.end_lineno,
                f"{name} = {SETTINGS[name]!r}\n",
            )
        )

    for start, end, replacement in sorted(
        replacements,
        key=lambda item: item[0],
        reverse=True,
    ):
        lines[start:end] = [replacement]

    updated = "".join(lines)

    # Confirm the updated file is valid Python before saving.
    ast.parse(updated, filename=str(APP_FILE))

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup = PROJECT / f"app_before_admin_repair_{stamp}.py.bak"

    shutil.copy2(APP_FILE, backup)
    APP_FILE.write_text(updated, encoding="utf-8")

    print()
    print("REPAIR COMPLETE")
    print("Updated file:", APP_FILE)
    print("Backup file :", backup)
    print("Admin email :", SETTINGS["ADMIN_EMAIL"])
    print("Password length:", len(SETTINGS["ADMIN_PASSWORD"]))
    print()
    print("The database was not opened or changed by this script.")
    print("Next, run: python app.py")


if __name__ == "__main__":
    main()