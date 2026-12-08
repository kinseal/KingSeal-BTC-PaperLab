#!/usr/bin/env python3
"""Safe, GitHub Releases based self-updater for KingSeal BTC PaperLab.

Only a fixed allow-list of application files can be replaced. The simulator's
local account/config directory is outside the installation directory and is
never part of an update archive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

APP_ASSET_NAME = "KingSeal_BTC_PaperLab.zip"
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 5 * 1024 * 1024
UPDATABLE_FILES = {
    "main.py", "updater.py", "run.sh", "install_desktop.sh", "README.md", "VERSION", "release.sh", "kingseal-btc-paperlab.png",
}
REQUIRED_FILES = {"main.py", "updater.py", "run.sh", "install_desktop.sh", "README.md", "VERSION"}
USER_AGENT = "KingSeal-Crypto-PaperLab-Updater/1.5.0"


def validate_repo(repo: str) -> tuple[str, str]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
        raise ValueError("Repository must be in owner/name format.")
    owner, name = repo.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("Invalid repository name.")
    return owner, name


def version_parts(value: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(value).strip())
    if not match:
        raise ValueError(f"Unsupported version format: {value!r}; expected vMAJOR.MINOR.PATCH.")
    return tuple(int(part) for part in match.groups())


def is_newer_version(latest: str, current: str) -> bool:
    return version_parts(latest) > version_parts(current)


def _get_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(req, timeout=15) as response:
        final_host = urllib.parse.urlsplit(response.geturl()).hostname or ""
        if final_host != "api.github.com":
            raise RuntimeError("Unexpected host while checking update metadata.")
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise RuntimeError("GitHub release metadata is unexpectedly large.")
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise RuntimeError("Invalid GitHub release metadata.")
    return parsed


def fetch_latest_release(repo: str) -> dict[str, Any]:
    owner, name = validate_repo(repo)
    endpoint = f"https://api.github.com/repos/{owner}/{name}/releases/latest"
    try:
        release = _get_json(endpoint)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("No public stable release exists in that repository yet.") from exc
        if exc.code == 403:
            raise RuntimeError("GitHub rate limit or access restriction; try again later.") from exc
        raise RuntimeError(f"GitHub returned HTTP {exc.code} while checking releases.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach GitHub: {exc}") from exc

    if release.get("draft") or release.get("prerelease"):
        raise RuntimeError("GitHub did not return a stable published release.")
    tag = str(release.get("tag_name", ""))
    version_parts(tag)
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise RuntimeError("The latest release does not contain a valid asset list.")
    asset = next((item for item in assets if isinstance(item, dict) and item.get("name") == APP_ASSET_NAME), None)
    if not asset:
        raise RuntimeError(f"Release asset {APP_ASSET_NAME!r} is missing.")
    digest = str(asset.get("digest", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise RuntimeError("Release asset has no valid GitHub SHA-256 digest; refusing an unverified update.")
    size = int(asset.get("size", 0))
    if size <= 0 or size > MAX_DOWNLOAD_BYTES:
        raise RuntimeError(f"Update archive size is invalid or exceeds {MAX_DOWNLOAD_BYTES // (1024*1024)} MB.")
    download_url = str(asset.get("browser_download_url", ""))
    parsed_url = urllib.parse.urlsplit(download_url)
    if parsed_url.scheme != "https" or parsed_url.hostname != "github.com":
        raise RuntimeError("Release asset URL is not an allowed GitHub HTTPS URL.")
    return {
        "version": tag.lstrip("v"), "tag": tag, "download_url": download_url,
        "digest": digest, "size": size, "html_url": str(release.get("html_url", "")),
        "notes": str(release.get("body", ""))[:5000],
    }


def _download_verified(url: str, expected_digest: str, destination: Path) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise RuntimeError("Refusing download from an untrusted host.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
    digest = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(req, timeout=45) as response, destination.open("wb") as output:
        final_host = urllib.parse.urlsplit(response.geturl()).hostname or ""
        if final_host not in {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com", "github-cloud.s3.amazonaws.com"}:
            raise RuntimeError(f"Unexpected download host: {final_host}")
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                raise RuntimeError("Update archive exceeded the maximum allowed size.")
            digest.update(chunk)
            output.write(chunk)
    if total == 0:
        raise RuntimeError("Downloaded update archive is empty.")
    expected = expected_digest.removeprefix("sha256:").lower()
    if digest.hexdigest() != expected:
        raise RuntimeError("Update SHA-256 verification failed. No files were changed.")


def _extract_allowlisted(archive: Path, staging: Path, expected_version: str) -> set[str]:
    written: set[str] = set()
    total_size = 0
    with zipfile.ZipFile(archive, "r") as bundle:
        for info in bundle.infolist():
            raw_name = info.filename
            if "\\" in raw_name:
                raise RuntimeError("Archive contains an unsafe path.")
            rel = PurePosixPath(raw_name)
            if rel.is_absolute() or len(rel.parts) != 1 or any(part in {"", ".", ".."} for part in rel.parts):
                raise RuntimeError(f"Archive contains an unsafe path: {raw_name!r}")
            if info.is_dir():
                raise RuntimeError("Release archives must contain flat files only, not directories.")
            name = rel.name
            if name not in UPDATABLE_FILES:
                raise RuntimeError(f"Archive contains an unexpected file: {name}")
            if name in written:
                raise RuntimeError(f"Archive contains duplicate file: {name}")
            mode = (info.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode)
            # Some ZIP writers store permission bits without a POSIX file-type field.
            # Accept that portable form, but explicitly reject symlinks and special files.
            if stat.S_ISLNK(mode) or file_type not in (0, stat.S_IFREG):
                raise RuntimeError(f"Archive contains a non-regular file: {name}")
            if info.file_size <= 0:
                raise RuntimeError(f"Archive contains an empty file: {name}")
            total_size += info.file_size
            if total_size > MAX_UNPACKED_BYTES:
                raise RuntimeError("Unpacked update is larger than the permitted size.")
            target = staging / name
            actual_size = 0
            # Stream with a hard actual-byte limit: never trust ZIP size metadata alone.
            with bundle.open(info, "r") as source, target.open("wb") as output:
                while True:
                    chunk = source.read(64 * 1024)
                    if not chunk:
                        break
                    actual_size += len(chunk)
                    if actual_size > info.file_size or actual_size > MAX_UNPACKED_BYTES:
                        raise RuntimeError(f"Archive member expanded beyond its declared size: {name}")
                    output.write(chunk)
            if actual_size != info.file_size:
                raise RuntimeError(f"Archive member size does not match its header: {name}")
            written.add(name)
    missing = REQUIRED_FILES - written
    if missing:
        raise RuntimeError("Update archive is incomplete; missing: " + ", ".join(sorted(missing)))
    version_text = (staging / "VERSION").read_text(encoding="utf-8").strip()
    if version_parts(version_text) != version_parts(expected_version):
        raise RuntimeError("The archive version does not match the release version.")
    source_text = (staging / "main.py").read_text(encoding="utf-8")
    version_match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', source_text, re.MULTILINE)
    if not version_match or version_parts(version_match.group(1)) != version_parts(expected_version):
        raise RuntimeError("The Python application's version does not match the release metadata.")
    return written


def _pid_is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        # A terminated process waiting to be reaped must not block installation.
        stat_path = Path(f"/proc/{pid}/stat")
        if stat_path.exists():
            fields = stat_path.read_text(encoding="ascii", errors="ignore").split()
            if len(fields) > 2 and fields[2] == "Z":
                return False
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_for_parent_exit(pid: int, timeout: int = 90) -> None:
    deadline = time.monotonic() + timeout
    while _pid_is_running(pid):
        if time.monotonic() >= deadline:
            raise RuntimeError("The app did not close in time. No update was applied.")
        time.sleep(0.25)


def apply_update(repo: str, version: str, url: str, digest: str, target_dir: Path, parent_pid: int) -> None:
    validate_repo(repo)
    version_parts(version)
    target_dir = target_dir.resolve(strict=True)
    if not (target_dir / "main.py").is_file() or not (target_dir / "run.sh").is_file():
        raise RuntimeError("The selected installation folder does not look like KingSeal BTC PaperLab.")
    if target_dir == Path.home() or target_dir == Path("/"):
        raise RuntimeError("Refusing to update an unsafe installation directory.")

    version_path = target_dir / "VERSION"
    if not version_path.is_file():
        raise RuntimeError("Installed version file is missing; reinstall the app from a complete package first.")
    current_version = version_path.read_text(encoding="utf-8").strip()
    if not is_newer_version(version, current_version):
        raise RuntimeError(f"Refusing a non-upgrade: installed v{current_version}, requested v{version}.")

    # Re-fetch latest release metadata after the GUI has exited. This binds the helper
    # to the selected public repository's current exact version, URL and SHA-256 digest.
    release = fetch_latest_release(repo)
    if (release["version"], release["download_url"], release["digest"]) != (version, url, digest):
        raise RuntimeError("Release metadata changed after the update check. Reopen the app and check again.")

    work = Path(tempfile.mkdtemp(prefix="kingseal-paperlab-update-"))
    archive = work / APP_ASSET_NAME
    staging = work / "staging"
    staging.mkdir()
    try:
        _wait_for_parent_exit(parent_pid)
        _download_verified(url, digest, archive)
        new_files = _extract_allowlisted(archive, staging, version)

        data_dir = Path.home() / ".local" / "share" / "kingseal-btc-paperlab"
        backup_root = data_dir / "update-backups"
        backup_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = backup_root / f"before-{version}-{stamp}"
        backup.mkdir()
        existing: set[str] = set()
        for name in UPDATABLE_FILES:
            current = target_dir / name
            if current.is_file():
                shutil.copy2(current, backup / name)
                existing.add(name)

        try:
            for name in sorted(new_files):
                staged_file = staging / name
                temp_target = target_dir / f".{name}.update-tmp"
                shutil.copy2(staged_file, temp_target)
                os.replace(temp_target, target_dir / name)
            (target_dir / "run.sh").chmod(0o755)
            (target_dir / "install_desktop.sh").chmod(0o755)
            if (target_dir / "release.sh").exists():
                (target_dir / "release.sh").chmod(0o755)
            version_file = target_dir / "VERSION"
            if version_file.read_text(encoding="utf-8").strip() != version:
                raise RuntimeError("Post-install version verification failed.")
            # Refresh the Linux app-menu entry and app icon after updating.
            subprocess.run(["bash", str(target_dir / "install_desktop.sh")],
                           cwd=str(target_dir), check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            for name in UPDATABLE_FILES:
                target = target_dir / name
                backup_file = backup / name
                if backup_file.exists():
                    shutil.copy2(backup_file, target)
                elif target.exists() and name not in existing:
                    target.unlink()
            raise

        log_file = data_dir / "last-update.json"
        log_file.write_text(json.dumps({
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "from_version": _read_old_version(backup), "to_version": version,
            "repository": repo, "backup_directory": str(backup),
            "sha256": digest,
        }, indent=2), encoding="utf-8")
        launcher = target_dir / "run.sh"
        subprocess.Popen([str(launcher)], cwd=str(target_dir), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _read_old_version(backup: Path) -> str:
    try:
        return (backup / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="KingSeal BTC PaperLab updater")
    parser.add_argument("--apply", nargs=6, metavar=("REPO", "VERSION", "URL", "SHA256", "TARGET_DIR", "PARENT_PID"))
    args = parser.parse_args()
    if not args.apply:
        parser.print_help()
        return 2
    repo, version, url, digest, target_dir, parent_pid = args.apply
    try:
        apply_update(repo, version, url, digest, Path(target_dir), int(parent_pid))
        return 0
    except Exception as exc:
        # Best-effort desktop notification. The last error is also written to the data folder.
        try:
            data_dir = Path.home() / ".local" / "share" / "kingseal-btc-paperlab"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "last-update-error.txt").write_text(str(exc), encoding="utf-8")
        except OSError:
            pass
        try:
            subprocess.Popen(["notify-send", "KingSeal BTC PaperLab update failed", str(exc)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
