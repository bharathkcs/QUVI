"""Write and read one model artifact directory with a SHA-256 manifest (W7, replaces pickle).

Layout of an artifact directory:
  model.json        the codec document (app/ml/codec.py)
  booster_<n>.txt   LightGBM boosters in LightGBM's text format, referenced from model.json
  manifest.json     {"format", "format_version", "files": {name: {"sha256", "bytes"}}}

`read_artifact` refuses to decode unless the manifest exists, every listed file is a plain name inside the
directory, and every file's SHA-256 matches; the decoder can only read files the manifest lists."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.ml import codec

FORMAT = "pdesk-model-artifact"
FORMAT_VERSION = 1
MODEL_FILE = "model.json"
MANIFEST = "manifest.json"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,127}$")


class ArtifactError(RuntimeError):
    """The artifact directory is missing, incomplete, tampered with or not decodable."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_artifact(directory: Path, obj: Any, extra_files: dict[str, str] | None = None) -> dict[str, Any]:
    """Encode `obj` into `directory` (created if needed) and return the manifest that was written."""
    doc, blobs = codec.encode(obj)
    files = {MODEL_FILE: json.dumps(doc, separators=(",", ":"), sort_keys=True), **blobs, **(extra_files or {})}
    for name in files:
        if not _SAFE_NAME.match(name) or name == MANIFEST:
            raise ArtifactError(f"invalid artifact file name {name!r}")
    directory.mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict[str, Any]] = {}
    for name, text in files.items():
        data = text.encode("utf-8")
        (directory / name).write_bytes(data)
        entries[name] = {"sha256": sha256_bytes(data), "bytes": len(data)}
    manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "files": entries}
    (directory / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


def read_manifest(directory: Path) -> dict[str, Any]:
    path = directory / MANIFEST
    if not path.is_file():
        raise ArtifactError(f"no manifest in {directory.name}: the artifact is incomplete or was not written by this version")
    try:
        manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ArtifactError(f"unreadable manifest in {directory.name}: {e}") from e
    if manifest.get("format") != FORMAT or manifest.get("format_version") != FORMAT_VERSION:
        raise ArtifactError(f"unsupported artifact format in {directory.name}")
    if not isinstance(manifest.get("files"), dict) or MODEL_FILE not in manifest["files"]:
        raise ArtifactError(f"manifest in {directory.name} does not list {MODEL_FILE}")
    return manifest


def verified_files(directory: Path) -> dict[str, bytes]:
    """Every file the manifest lists, after checking its name and SHA-256."""
    out: dict[str, bytes] = {}
    for name, meta in read_manifest(directory)["files"].items():
        if not isinstance(name, str) or not _SAFE_NAME.match(name):
            raise ArtifactError(f"manifest in {directory.name} lists an invalid file name {name!r}")
        path = directory / name
        if not path.is_file():
            raise ArtifactError(f"{directory.name}/{name} is listed in the manifest but missing")
        data = path.read_bytes()
        if sha256_bytes(data) != meta.get("sha256"):
            raise ArtifactError(f"{directory.name}/{name} does not match its SHA-256 in the manifest (modified or corrupted)")
        out[name] = data
    return out


def read_artifact(directory: Path) -> Any:
    """Decode a verified artifact directory; ArtifactError when it is missing, tampered with or invalid."""
    files = verified_files(directory)

    def read_blob(name: str) -> str:
        if name == MODEL_FILE or name not in files:
            raise ArtifactError(f"model.json refers to {name!r}, which the manifest does not list")
        return files[name].decode("utf-8")

    try:
        doc = json.loads(files[MODEL_FILE].decode("utf-8"))
        return codec.decode(doc, read_blob)
    except (codec.CodecError, ValueError, KeyError, TypeError) as e:
        raise ArtifactError(f"{directory.name}/{MODEL_FILE} is not a valid artifact: {e}") from e


def artifact_files(directory: Path) -> list[str]:
    """File names the directory's manifest lists (empty when there is no valid manifest)."""
    try:
        return list(read_manifest(directory)["files"])
    except ArtifactError:
        return []
