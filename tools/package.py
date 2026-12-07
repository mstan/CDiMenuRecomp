# SPDX-License-Identifier: MIT
"""Package the Windows CD-i Menu preview and audit its dependencies."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from build import ENGINE, ROOT

sys.path.insert(0, str(ENGINE / "tools"))
from build_provenance import verify
from package_runtime_release import audit_build_graph, audit_runtime, runtime_dependencies, collect_assets, audit_archive


# Licence texts each bundled runtime library needs; a library missing here fails the package.
RUNTIME_LICENSES = {
    "sdl2.dll": (),
    "libgcc_s_seh-1.dll": ("GCC-RUNTIME.txt", "GCC-GPL3.txt"),
    "libstdc++-6.dll": ("GCC-RUNTIME.txt", "GCC-GPL3.txt"),
    "libwinpthread-1.dll": ("winpthread.txt",),
}


def runtime_licenses(libraries):
    result = {}
    for name in libraries:
        texts = RUNTIME_LICENSES.get(name.lower())
        if texts is None:
            raise ValueError(f"No licence text is recorded for bundled library {name}")
        for text in texts:
            result["licenses/" + text] = ROOT / "LICENSES" / text
    return result


def project_version():
    match = re.search(r"project\(CDiMenuRecomp VERSION (\d+\.\d+\.\d+)", (ROOT / "CMakeLists.txt").read_text(encoding="utf-8"))
    if not match:
        raise ValueError("CMakeLists.txt has no CDiMenuRecomp project version")
    return match.group(1)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", required=True, type=Path)
    parser.add_argument("--work-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--toolchain-bin", type=Path, default=Path("C:/msys64/mingw64/bin"))
    args = parser.parse_args()
    os.environ["PATH"] = str(args.toolchain_bin) + os.pathsep + os.environ["PATH"]
    menu = args.work_root.resolve() / "menu"
    runtime = menu / "CdiMenu.exe"
    expected_rom = digest(args.firmware)
    identity = args.work_root / "firmware/bios_identity.h"
    compiled_sha = "".join(re.findall(r"0x([a-f0-9]{2})", identity.read_text().lower()))
    if expected_rom != compiled_sha:
        raise ValueError("The selected ROM differs from the compiled BIOS identity")
    audit_build_graph(runtime, "CdiMenu")
    libraries = runtime_dependencies(runtime, args.toolchain_bin / "SDL2.dll", [args.toolchain_bin])
    audit_runtime(runtime, {name.lower() for name in libraries})
    verify(runtime)
    files = {"CdiMenu.exe": runtime, "README.md": ROOT / "SETUP.md",
             "LICENSE": ROOT / "LICENSE",
             "licenses/cdirecomp-LICENSE": ENGINE / "LICENSE",
             "licenses/cdirecomp-PERMISSIONS.md": ENGINE / "PERMISSIONS.md",
             "licenses/recomp-ui-LICENSE": ROOT / "recomp-ui/LICENSE",
             "licenses/imgui-LICENSE.txt": ROOT / "recomp-ui/src/third_party/imgui/LICENSE.txt",
             "licenses/launcher-fonts-NOTICE.md": ROOT / "recomp-ui/assets/common/fonts/NOTICE.md",
             "licenses/launcher-images-NOTICE.md": ROOT / "recomp-ui/assets/common/img/NOTICE.md",
             "licenses/SDL2-LICENSE.txt": args.toolchain_bin.parent / "share/licenses/SDL2/LICENSE.txt",
             "licenses/THIRD-PARTY-NOTICES.md": ENGINE / "THIRD-PARTY-NOTICES.md"}
    files.update(libraries)
    files.update(runtime_licenses(libraries))
    assets = menu / "assets"
    files.update(collect_assets(assets, menu / "launcher-assets.txt"))
    metadata = {
        "product": "CDiMenuRecomp", "version": project_version(), "platform": "windows-x64", "firmware_sha256": expected_rom,
        "source": subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip(),
        "cdirecomp": subprocess.check_output(["git", "-C", ENGINE, "rev-parse", "HEAD"], text=True).strip(),
        "recomp_ui": subprocess.check_output(["git", "-C", ROOT / "recomp-ui", "rev-parse", "HEAD"], text=True).strip(),
        "files": {name: digest(path) for name, path in files.items()},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.out, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, path in files.items():
            archive.write(path, name)
        archive.writestr("build.json", json.dumps(metadata, indent=2) + "\n")
    with zipfile.ZipFile(args.out) as archive:
        if archive.testzip() is not None:
            raise ValueError("Package integrity check failed")
    audit_archive(args.out, set(files) | {"build.json"}, "", "CdiMenu.exe")
    print(f"{digest(args.out)}  {args.out}")


if __name__ == "__main__":
    main()
