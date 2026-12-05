#!/usr/bin/python3
"""Install the Meat Pilot launcher and menu entry for the current user."""

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
PACKAGES = ("python3-tk", "python3-uno", "libreoffice-calc", "openssl")


def install_dependencies():
    if not shutil.which("dpkg-query"):
        raise SystemExit("This installer supports Ubuntu and Debian.")
    missing = []
    for package in PACKAGES:
        query = subprocess.run(
            ["dpkg-query", "-W", "-f=${db:Status-Status}", package],
            capture_output=True, text=True
        )
        if query.returncode or query.stdout.strip() != "installed":
            missing.append(package)
    if missing:
        prefix = [] if os.geteuid() == 0 else ["sudo"]
        print("Installing " + ", ".join(missing), flush=True)
        subprocess.run([*prefix, "apt-get", "update"], check=True)
        subprocess.run([*prefix, "apt-get", "install", "-y", *missing], check=True)


def write_file(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(content.encode("utf-8"))
            output.flush()
            temporary.chmod(mode)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def desktop_value(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def desktop_executable(path):
    command = str(path).replace("%", "%%")
    for char in ('\\', '"', '`', '$'):
        command = command.replace(char, '\\' + char)
    return desktop_value('"' + command + '"')


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("Meat Pilot requires system Python 3.10 or newer.")
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        raise SystemExit("Run ./install.py as your normal user. It calls sudo for missing packages.")
    install_dependencies()
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data_home.is_absolute():
        data_home = home / ".local" / "share"

    launcher = home / ".local" / "bin" / "meat-pilot"
    entry = data_home / "applications" / "meat-pilot.desktop"
    main_script = shlex.quote(str(ROOT / "app" / "fitness.py"))
    write_file(launcher, f'#!/bin/sh\nexec /usr/bin/python3 {main_script} "$@"\n', 0o755)
    write_file(entry, f"""[Desktop Entry]
Type=Application
Name=Meat Pilot
Comment=Track fitness tests and explore your score
Exec={desktop_executable(launcher)} %f
Icon={desktop_value(ROOT / "app" / "fitness-index.png")}
Terminal=false
Categories=Education;Sports;
Keywords=fitness;training;exercise;
StartupWMClass=Meatpilot
""", 0o644)
    print(f"Installed Meat Pilot. Open it from the applications menu or run {shlex.quote(str(launcher))}.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Installation failed: {error}")
