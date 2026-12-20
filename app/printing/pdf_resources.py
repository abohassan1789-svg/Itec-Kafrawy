"""Share identical resources in the PDF assembled from our own ReportLab pages."""
from concurrent.futures import CancelledError
import re

# Only indirect references in the inline Resources dictionaries made by ReportLab.
# Page text, embedded files and stream data are never rewritten.
_RESOURCE = re.compile(r"(/(?:Font|FormXob\.[\w.-]+) )(\d+) 0 R(?=[/> ])")


def compact_resources(doc, cancelled):
    """Intern resources bottom-up, including font maps, embedded bytes and image masks."""
    canonical = {}
    visited = {}

    def substitute(match):
        return f"{match[1]} {intern(int(match[2]))} 0 R"

    def resources(xref):
        kind, original = doc.xref_get_key(xref, "Resources")
        if kind == "dict" and "(" not in original:
            updated = _RESOURCE.sub(substitute, original)
            if updated != original:
                doc.xref_set_key(xref, "Resources", updated)

    def intern(xref):
        if xref in visited:
            return visited[xref]
        visited[xref] = xref
        for key in doc.xref_get_keys(xref):
            if key == "Resources":
                resources(xref)
                continue
            if not key.startswith("F") and key not in ("ToUnicode", "SMask"):
                continue
            kind, value = doc.xref_get_key(xref, key)
            if kind == "xref":
                child = int(value.split()[0])
                ref = intern(child)
                if ref != child:
                    doc.xref_set_key(xref, key, f"{ref} 0 R")
        signature = (doc.xref_object(xref, compressed=True), doc.xref_stream_raw(xref))
        visited[xref] = canonical.setdefault(signature, xref)
        return visited[xref]

    for page in doc:
        if cancelled():
            raise CancelledError
        resources(page.xref)
