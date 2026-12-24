"""What core may call from the OKF extension (``extensions.service("okf")``), via :mod:`apo_engine.concepts`."""

from apo_engine.ext.okf.contract import get_contract, link_fields_fingerprint, link_fields_for, link_scopes_for
from apo_engine.ext.okf.stamp import process_concept
from apo_engine.ext.okf.type_profiles import class_for_fm, prepare_ops
from apo_engine.ext.okf.type_registry import registered_types

__all__ = [
    "class_for_fm",
    "get_contract",
    "link_fields_fingerprint",
    "link_fields_for",
    "link_scopes_for",
    "prepare_ops",
    "process_concept",
    "registered_types",
]
