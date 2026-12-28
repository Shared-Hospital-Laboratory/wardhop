"""wardhop -- patient movement timelines for IPAC outbreak investigations.

Typical use::

    from wardhop import ContactConfig, find_contacts, load_stays, stay_timeline

    stays = load_stays("line_list.xlsx")
    contacts = find_contacts(stays, ContactConfig(buffer="12h"))
    stay_timeline(stays, contacts).write_html("timeline.html")
"""

from __future__ import annotations

from .contacts import (
    DIRECT,
    INDIRECT,
    ContactConfig,
    assign_clusters,
    contact_windows_long,
    find_contacts,
    summarise_contacts,
)
from .data import SchemaError, load_stays, normalise_stays, read_table, sample_events
from .plotting import contact_timeline, palette, stay_timeline, write_html

__version__ = "0.1.0"

__all__ = [
    "ContactConfig",
    "DIRECT",
    "INDIRECT",
    "SchemaError",
    "assign_clusters",
    "contact_timeline",
    "contact_windows_long",
    "find_contacts",
    "load_stays",
    "normalise_stays",
    "palette",
    "read_table",
    "sample_events",
    "stay_timeline",
    "summarise_contacts",
    "write_html",
    "__version__",
]
