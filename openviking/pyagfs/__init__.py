"""AGFS Python SDK - Client library for AGFS Server API"""

__version__ = "0.1.7"

import glob
import importlib.util
import logging
import os
import sys
import sysconfig
from pathlib import Path

from .async_client import AsyncAGFSClient
from .client import AGFSClient, FileHandle
from .exceptions import (
    AGFSAlreadyExistsError,
    AGFSClientError,
    AGFSConfigError,
    AGFSConnectionError,
    AGFSDirectoryNotEmptyError,
    AGFSFileExistsError,
    AGFSHTTPError,
    AGFSInternalError,
    AGFSInvalidOperationError,
    AGFSInvalidPathError,
    AGFSIoError,
    AGFSIsADirectoryError,
    AGFSMountPointExistsError,
    AGFSMountPointNotFoundError,
    AGFSNetworkError,
    AGFSNotADirectoryError,
    AGFSNotFoundError,
    AGFSNotSupportedError,
    AGFSPermissionDeniedError,
    AGFSPluginError,
    AGFSSerializationError,
    AGFSTimeoutError,
)
from .helpers import cp, download, upload

_logger = logging.getLogger(__name__)

# Directory that ships pre-built native libraries (Rust .so/.dylib).
_LIB_DIR = Path(__file__).resolve().parent.parent / "lib"


def _is_compatible_ragfs_extension(path: str, ext_suffix: str) -> bool:
    """Return whether a vendored ragfs_python extension can be loaded here."""
    name = Path(path).name
    if not name.startswith("ragfs_python"):
        return False

    # CPython-specific extensions are only safe for the exact running
    # interpreter ABI tag. Reject both Unix-style `.cpython-312-...` and
    # Windows-style `.cp312-...` artifacts unless they exactly match
    # the active EXT_SUFFIX.
    if name.startswith("ragfs_python.cp") and not name.startswith("ragfs_python.abi3."):
        return name == f"ragfs_python{ext_suffix}"

    # Stable ABI artifacts are intentionally interpreter-independent.
    if name.startswith("ragfs_python.abi3."):
        return True

    # Keep accepting generic platform extensions when projects ship them.
    return name.endswith((".so", ".dylib", ".pyd"))


def _ragfs_candidate_paths():
    patterns = (
        "ragfs_python.cpython-*",
        "ragfs_python.cp*",
        "ragfs_python.abi3.*",
        "ragfs_python.*",
    )
    candidates = []
    for pattern in patterns:
        candidates.extend(glob.glob(str(_LIB_DIR / pattern)))
    return sorted(set(candidates))


def _format_ragfs_load_error(errors):
    ext_suffix = sysconfig.get_config_var("EXT_SUFFIX") or "<unknown>"
    candidates = _ragfs_candidate_paths()
    candidate_text = ", ".join(candidates) if candidates else "<none>"
    detail_text = "; ".join(errors) if errors else "no compatible vendored artifact found"
    return (
        "Rust binding not available. "
        f"python={sys.executable}, "
        f"version={sys.version.split()[0]}, "
        f"ext_suffix={ext_suffix}, "
        f"lib_dir={_LIB_DIR}, "
        f"candidates={candidate_text}, "
        f"details={detail_text}. "
        "Run `pip install -e .` from the OpenViking checkout to rebuild the vendored "
        "ragfs_python binding for this environment."
    )


def _find_ragfs_so():
    """Locate the ragfs_python native extension inside openviking/lib/.

    Returns the path to the ``.so`` / ``.dylib`` / ``.pyd`` file, or *None*.
    """
    ext_suffix = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    # Exact match first: ragfs_python.cpython-312-darwin.so or ragfs_python.abi3.so
    exact = _LIB_DIR / f"ragfs_python{ext_suffix}"
    if exact.exists():
        return str(exact)
    # Try abi3 suffix explicitly first (stable ABI)
    abi3_suffix = ".abi3.so"
    if sys.platform == "win32":
        abi3_suffix = ".abi3.pyd"
    abi3_exact = _LIB_DIR / f"ragfs_python{abi3_suffix}"
    if abi3_exact.exists():
        return str(abi3_exact)
    # Glob fallback: keep stable/generic artifacts, but never load a
    # CPython-version-specific binary whose tag differs from EXT_SUFFIX.
    for pattern in (
        "ragfs_python.cpython-*",
        "ragfs_python.cp*",
        "ragfs_python.abi3.*",
        "ragfs_python.*",
    ):
        for match in sorted(glob.glob(str(_LIB_DIR / pattern))):
            if _is_compatible_ragfs_extension(match, ext_suffix):
                return match
    return None


def _load_rust_binding():
    """Attempt to load the Rust (PyO3) binding client.

    Searches openviking/lib/ for the pre-built native extension first,
    then falls back to a pip-installed ``ragfs_python`` package.
    """
    errors = []
    so_path = _find_ragfs_so()
    if so_path:
        try:
            spec = importlib.util.spec_from_file_location("ragfs_python", so_path)
            if spec is None or spec.loader is None:
                raise ImportError(f"invalid import spec for {so_path}")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.RAGFSBindingClient, None
        except Exception as exc:
            errors.append(f"vendored {so_path}: {type(exc).__name__}: {exc}")
    else:
        errors.append("no compatible vendored ragfs_python artifact found")

    try:
        # Fallback: maybe ragfs_python was pip-installed (dev environment).
        from ragfs_python import RAGFSBindingClient as _Rust

        return _Rust, None
    except Exception as exc:
        errors.append(f"import ragfs_python: {type(exc).__name__}: {exc}")

    raise ImportError(_format_ragfs_load_error(errors))


def get_binding_client():
    """Get the RAGFS binding client class.

    Returns:
        ``(RAGFSBindingClient_class, BindingFileHandle_class)``
    """
    try:
        client, fh = _load_rust_binding()
        _logger.info("Loaded RAGFS Rust binding")
        return client, fh
    except ImportError as exc:
        raise ImportError("ragfs_python native library is not available: " + str(exc)) from exc


# Module-level defaults
# Ensure module import never fails, even if bindings are unavailable
try:
    RAGFSBindingClient, BindingFileHandle = get_binding_client()
    # Backward compatibility alias
    AGFSBindingClient = RAGFSBindingClient
except Exception as exc:
    _logger.warning(
        "Failed to initialize RAGFSBindingClient during module import: %s. "
        "RAGFSBindingClient will be None. Use get_binding_client() for explicit handling.",
        exc,
    )
    RAGFSBindingClient = None
    AGFSBindingClient = None
    BindingFileHandle = None

__all__ = [
    "AGFSClient",
    "AsyncAGFSClient",
    "AGFSBindingClient",
    "RAGFSBindingClient",
    "FileHandle",
    "BindingFileHandle",
    "get_binding_client",
    "AGFSClientError",
    "AGFSConnectionError",
    "AGFSTimeoutError",
    "AGFSHTTPError",
    "AGFSNotSupportedError",
    "AGFSNotFoundError",
    "AGFSAlreadyExistsError",
    "AGFSFileExistsError",
    "AGFSPermissionDeniedError",
    "AGFSInvalidPathError",
    "AGFSNotADirectoryError",
    "AGFSIsADirectoryError",
    "AGFSDirectoryNotEmptyError",
    "AGFSInvalidOperationError",
    "AGFSIoError",
    "AGFSConfigError",
    "AGFSMountPointNotFoundError",
    "AGFSMountPointExistsError",
    "AGFSSerializationError",
    "AGFSNetworkError",
    "AGFSInternalError",
    "AGFSPluginError",
    "cp",
    "upload",
    "download",
]
