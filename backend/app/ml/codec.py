"""Safe (pickle-free) encoding of every ML artifact the training code produces (W7).

An artifact becomes one JSON document plus LightGBM boosters in LightGBM's own text format. Decoding never
imports or calls anything named by the file: each node carries a `__model__` tag that must be one of the
explicit decoders below, and plain values are limited to JSON scalars, lists, dicts and numeric/str arrays.

Training-time scikit-learn / LightGBM objects are encoded into tags whose decoders rebuild either the same
scikit-learn class from its fitted arrays (TF-IDF, logistic regression) or an inference-only equivalent from
app/ml/inference.py (isotonic curve, LightGBM booster, gradient-boosted trees)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

FORMAT_VERSION = 1
MODEL_TAG = "__model__"
_ARRAY, _ITEMS = "__ndarray__", "__items__"
_ALLOWED_DTYPE_KINDS = "biufU"        # bool, int, uint, float, unicode; "O" only for lists of plain values
_MAX_ITEMSIZE = 4096                  # bytes per element (bounds a hostile '<U999999999' dtype)


class CodecError(ValueError):
    """The object cannot be written safely, or a document is not a valid artifact."""


@dataclass
class EncodeContext:
    blobs: dict[str, str] = field(default_factory=dict)

    def add_blob(self, text: str) -> str:
        name = f"booster_{len(self.blobs)}.txt"
        self.blobs[name] = text
        return name


ReadBlob = Callable[[str], str]


# ------------------------------------------------------------------------------------------- plain values
def encode_value(v: Any) -> Any:
    """JSON form of a plain value (numbers, strings, lists, dicts, numpy arrays/scalars)."""
    if v is None or isinstance(v, (bool, str, int, float)):
        return v
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, np.ndarray):
        return _encode_array(v)
    if isinstance(v, (list, tuple)):
        return [encode_value(x) for x in v]
    if isinstance(v, dict):
        if all(isinstance(k, str) and not k.startswith("__") for k in v):
            return {k: encode_value(x) for k, x in v.items()}
        return {_ITEMS: [[encode_value(k), encode_value(x)] for k, x in v.items()]}
    raise CodecError(f"cannot serialise value of type {type(v).__name__}")


def _encode_array(a: np.ndarray) -> dict[str, Any]:
    if a.dtype.kind == "O":
        return {_ARRAY: {"dtype": "object", "shape": list(a.shape), "data": [encode_value(x) for x in a.ravel().tolist()]}}
    if a.dtype.kind not in _ALLOWED_DTYPE_KINDS:
        raise CodecError(f"cannot serialise array of dtype {a.dtype}")
    return {_ARRAY: {"dtype": a.dtype.str, "shape": list(a.shape), "data": a.ravel().tolist()}}


def decode_value(v: Any) -> Any:
    if isinstance(v, list):
        return [decode_value(x) for x in v]
    if not isinstance(v, dict):
        return v
    if _ARRAY in v:
        return _decode_array(v[_ARRAY])
    if _ITEMS in v:
        return {_hashable(decode_value(k)): decode_value(x) for k, x in v[_ITEMS]}
    if MODEL_TAG in v:
        raise CodecError("a model node is not allowed where a plain value is expected")
    return {k: decode_value(x) for k, x in v.items()}


def _hashable(k: Any) -> Any:
    return tuple(k) if isinstance(k, list) else k


def _decode_array(spec: dict[str, Any]) -> np.ndarray:
    dtype, shape = str(spec["dtype"]), tuple(int(s) for s in spec["shape"])
    if dtype == "object":
        out = np.empty(len(spec["data"]), dtype=object)
        out[:] = [decode_value(x) for x in spec["data"]]
        return out.reshape(shape)
    dt = np.dtype(dtype)
    if dt.kind not in _ALLOWED_DTYPE_KINDS or dt.itemsize > _MAX_ITEMSIZE:
        raise CodecError(f"array dtype {dtype} is not allowed")
    return np.asarray(spec["data"], dtype=dt).reshape(shape)


# ------------------------------------------------------------------------------------------- documents
def encode(obj: Any) -> tuple[dict[str, Any], dict[str, str]]:
    """(JSON document, {blob file name: text}) for a supported artifact; CodecError otherwise."""
    from app.ml import codec_types
    ctx = EncodeContext()
    root = codec_types.encode_node(obj, ctx)
    return {"format_version": FORMAT_VERSION, "root": root}, ctx.blobs


def decode(doc: dict[str, Any], read_blob: ReadBlob) -> Any:
    from app.ml import codec_types
    if doc.get("format_version") != FORMAT_VERSION:
        raise CodecError(f"unsupported artifact format_version {doc.get('format_version')!r}")
    return codec_types.decode_node(doc.get("root"), read_blob)
