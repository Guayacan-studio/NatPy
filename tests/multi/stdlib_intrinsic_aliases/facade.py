# Re-exports stdlib intrinsics; importers must still resolve them by identity.
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict as as_dict
from array import array as make_array
