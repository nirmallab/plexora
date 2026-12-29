"""Which columns are markers, and which are metadata.

This used to be answered in five places that disagreed: three hardcoded
denylists (`import_routes.listNotMarkers`, `datasource._default_marker_columns`,
`channelMatch.js markers_notToTransform`) and two independent "numeric column
that produced a histogram" derivations (`api/dataset.TableHandle.markers`,
`datasetContext.js`). Adding a morphology column meant remembering all of them.

It is one question about the imported data, so it gets one answer, computed
once at import and stored on the project (`DataSpec.columns`). Everything
downstream reads the stored answer rather than re-deriving it.

The prediction is a starting point, not a verdict -- for CSV the user confirms
it on the classification screen and drags anything we got wrong. Being roughly
right matters much more than being subtly clever, so the rules are blunt and
name-based, and deliberately biased towards calling a column metadata: a
metadata column wrongly offered as a marker shows up as a nonsense histogram in
every plugin, while a marker wrongly filed as metadata is one drag away.

Stdlib only, on purpose. `anndata_adapter` imports the name heuristics from
here rather than the other way round, so nothing that merely wants to classify
column names pays for numpy/polars/anndata. The image-identifier rule is
`spatialbridge.grouping.match`'s (also stdlib only), shared with SCIMAP Pro.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from spatialbridge.tables.cells import CELL_ID_NAMES, cell_id_column, is_cell_id_name
from spatialbridge.grouping.match import (  # noqa: F401
    _IDENTIFIER_SUFFIXES,
    IMAGE_ID_COLUMN_WORDS as _LIKELY_IMAGE_IDENTIFIER_NAMES,
    _name_tokens,
    is_likely_image_identifier_name,
    normalize_column_name,
)

# Non-marker columns a quantification table conventionally carries. Matched
# against the normalized name, so "X_centroid", "x centroid" and "XCentroid"
# are one entry. Grouped by what they are, because that is how they get
# extended.
_METADATA_NAMES = {
    # identity
    "id", "cellid", "cellindex", "objectid", "object", "label", "index",
    # position
    "x", "y", "xcentroid", "ycentroid", "centroidx", "centroidy",
    "xposition", "yposition", "xcoordinate", "ycoordinate",
    "columncentroid", "rowcentroid", "column", "row", "globalx", "globaly",
    # position in depth and time: a z-stack's object table (server/volume)
    "z", "zcentroid", "centroidz", "zposition", "zcoordinate", "globalz",
    "zplane", "zslice", "zindex", "plane",
    "t", "frame", "xum", "yum", "zum",
    # morphology
    "area", "convexarea", "filledarea", "bboxarea", "perimeter",
    "majoraxislength", "minoraxislength", "axismajorlength", "axisminorlength",
    "eccentricity", "solidity", "extent", "orientation", "circularity",
    "equivalentdiameter", "feretdiametermax", "eulernumber", "formfactor",
    "elongation", "compactness", "roundness", "aspectratio",
    # morphology in 3-D (server/volume/measure.py's columns among them)
    "volume", "volumevox", "volumeum3", "surfacearea", "surfaceareaum2",
    "sphericity", "nplanes", "toucheszbounds", "touchesxybounds",
    # annotation
    "phenotype", "celltype", "cluster", "leiden", "louvain", "condition",
    "treatment", "patient", "donor", "batch", "replicate", "timepoint",
} | _LIKELY_IMAGE_IDENTIFIER_NAMES

# Suffixes that mark a column as a derived measurement of something rather
# than an intensity: "CD3_area", "DNA1_orientation". Checked after the exact
# names above so a marker literally called "Area" still resolves.
_METADATA_SUFFIXES = (
    "centroid", "area", "perimeter", "eccentricity", "solidity", "extent",
    "orientation", "axislength", "diameter", "circularity",
)

# Prefixes of the same kind: a bounding box's corners ("bbox_z0"), an object's
# contact with the image edge ("touches_z_bounds").
_METADATA_PREFIXES = ("bbox", "touches")

# The units a quantification tool writes after a measurement's name: QuPath's
# "Centroid X µm", HALO's "Cell Area (pixels)". Taken off before the names
# above are looked up, so a unit never turns a position into a marker.
_UNIT_SUFFIXES = ("µm2", "µm²", "um2", "µm", "um", "microns", "micron", "pixels", "pixel", "px")

# Positions and boxes written by other tools: HALO's "XMin", a pipeline's
# "pos_x". Normalized, as above; the role patterns below add the rest.
_OTHER_POSITION_NAMES = {"xmin", "xmax", "ymin", "ymax", "minx", "maxx", "miny", "maxy"}

# Numeric columns that number things rather than measure a stain: a patient,
# a cluster, a pandas index written out ("Unnamed: 0"). By their words, so
# "patient_id", "cluster_id" and "leiden_res1" are metadata however they are
# typed.
_NUMBERING_WORDS = ("cluster", "leiden", "louvain", "patient", "donor", "subject",
                    "unnamed", "replicate", "batch")
_ID_TAIL = re.compile(r"(?:^|[\s_\-.])(id|idx|index|number|label)$", re.IGNORECASE)


def _without_unit(normalized: str) -> str:
    """A normalized name with a trailing unit taken off ("centroidxµm" -> "centroidx")."""
    for unit in _UNIT_SUFFIXES:
        if normalized.endswith(unit) and len(normalized) > len(unit):
            return normalized[: -len(unit)]
    return normalized


def _role_name(name) -> str:
    """A column name as the role patterns read it: normalized, the brackets
    of "Cell Area (pixels)" and the colons of "Nucleus: Area" removed, and a
    trailing unit taken off."""
    return _without_unit(normalize_column_name(re.sub(r"[():\[\]]", " ", str(name))))

#: How Plexora names a derived per-channel value: "<channel>__<statistic>"
#: ("CD8__integrated", "CD8__p90"). The channel's own column is its mean and
#: the marker; these sit beside it and are never a second marker.
DERIVED_SEPARATOR = "__"

#: Role -> ordered patterns, most specific first. The first column matching the
#: earliest pattern wins, so "X_centroid" beats a bare "X" for the x role but a
#: table with only "X" still resolves.
_ROLE_PATTERNS = {
    "cell_id": tuple(rf"^{name}$" for name in CELL_ID_NAMES),
    # Then other tools' spellings: QuPath's "Centroid X µm" (its unit taken
    # off by `_role_name`), HALO's "Cell X Position", a pipeline's "pos_x".
    "x": (r"^xcentroid$", r"^centroidx$", r"^xposition$", r"^xcoordinate$",
          r"^columncentroid$", r"^globalx$", r"^x$",
          r"^cellxposition$", r"^cellcentroidx$", r"^nucleusxposition$", r"^nucleuscentroidx$",
          r"^posx$", r"^xpos$", r"^centerx$", r"^xcenter$", r"^xcoord$", r"^coordx$"),
    "y": (r"^ycentroid$", r"^centroidy$", r"^yposition$", r"^ycoordinate$",
          r"^rowcentroid$", r"^globaly$", r"^y$",
          r"^cellyposition$", r"^cellcentroidy$", r"^nucleusyposition$", r"^nucleuscentroidy$",
          r"^posy$", r"^ypos$", r"^centery$", r"^ycenter$", r"^ycoord$", r"^coordy$"),
    "z": (r"^zcentroid$", r"^centroidz$", r"^zposition$", r"^zcoordinate$",
          r"^globalz$", r"^z$", r"^zplane$", r"^zslice$", r"^zindex$", r"^plane$"),
    "celltype": (r"^phenotype$", r"^celltype$", r"^cluster$", r"^leiden$"),
    # The image's own name first, and the microscope's fields inside one image last: alphabetical order read a CosMx
    # table's `fov` as its images.
    "image_id": tuple(rf"^{re.escape(name)}$" for name in sorted(
        _LIKELY_IMAGE_IDENTIFIER_NAMES, key=lambda n: (n != "imageid", n == "fov", n))),
}



def _matcher(pattern):
    """A role pattern as the name it matches exactly (`^cellid$`), or compiled when it is more than a name:
    classifying a table of thousands of columns tried every pattern on every name (2026-12-17)."""
    plain = re.fullmatch(r"\^((?:[^\\.^$*+?{}\[\]|()]|\\.)*)\$", pattern)
    if plain:
        return re.sub(r"\\(.)", r"\1", plain.group(1))
    return re.compile(pattern)


_ROLE_MATCHERS = {role: tuple(_matcher(p) for p in patterns) for role, patterns in _ROLE_PATTERNS.items()}
#: Every position name matched exactly, and the position patterns that are more than a name.
_POSITION_EXACT = frozenset(m for role in ("x", "y", "z") for m in _ROLE_MATCHERS[role] if isinstance(m, str))
_POSITION_PATTERNS = tuple(m for role in ("x", "y", "z") for m in _ROLE_MATCHERS[role] if not isinstance(m, str))

_NUMERIC_DTYPE = re.compile(r"int|float|double|number", re.IGNORECASE)


def is_numeric_dtype(dtype: Any) -> bool:
    """Whether a reported dtype string is numeric.

    Takes the string rather than the dtype object so this works for polars,
    numpy and pandas alike, and so a caller with only a JSON payload (the
    client sends dtypes as strings) gets the same answer.
    """
    return bool(_NUMERIC_DTYPE.search(str(dtype or "")))


def looks_like_metadata(name: Any, dtype: Any = None) -> bool:
    """Whether one column should start life in the metadata box."""
    normalized = normalize_column_name(name)
    if not normalized:
        return True
    if dtype is not None and not is_numeric_dtype(dtype):
        # A marker is an intensity. Anything non-numeric is an annotation,
        # whatever it is called.
        return True
    if normalized in _METADATA_NAMES:
        return True
    if DERIVED_SEPARATOR in str(name).strip(DERIVED_SEPARATOR[0]):
        return True
    if any(normalized.startswith(prefix) for prefix in _METADATA_PREFIXES):
        return True
    if any(normalized.endswith(suffix) for suffix in _METADATA_SUFFIXES):
        return True
    # Another tool's spelling of a position or a measurement, with its unit:
    # "Centroid X µm", "Cell X Position", "Cell Area (pixels)", "pos_x", "XMin".
    bare = _role_name(name)
    if bare != normalized and (bare in _METADATA_NAMES
                               or any(bare.endswith(s) for s in _METADATA_SUFFIXES)):
        return True
    if bare in _OTHER_POSITION_NAMES or bare in _POSITION_EXACT or any(p.match(bare) for p in _POSITION_PATTERNS):
        return True
    # Something numbered rather than measured: "patient_id", "cluster_id",
    # "leiden_res1", "Unnamed: 0", "cell_label".
    if any(word in normalized for word in _NUMBERING_WORDS):
        return True
    return bool(_ID_TAIL.search(str(name).strip()))


def guess_roles(columns: Iterable[Any]) -> dict:
    """Best guess at which column fills each role.

    Returns only the roles it is confident about; an unresolved role is simply
    absent, which the project record stores as None and something may later ask
    the user to fill in.

    A column literally called "id" is never offered. Plexora numbers the rows
    under that name, so the table adapters set the file's own "id" aside and
    refuse a role naming it (CsvAdapter._without_own_id): guessed, it was a
    cell id that stopped the table loading. "ID" and the like are other
    columns and still resolve.
    """
    names = [str(c) for c in columns if str(c) != "id"]
    by_normalized = {}
    for name in names:
        by_normalized.setdefault(normalize_column_name(name), name)
    for name in names:
        # "Centroid X µm" is looked up as "centroidx" too (after every exact name).
        by_normalized.setdefault(_role_name(name), name)

    roles = {}
    taken = set()
    for role, patterns in _ROLE_MATCHERS.items():
        for pattern in patterns:
            if isinstance(pattern, str):
                match = by_normalized.get(pattern)
                match = None if match in taken else match
            else:
                match = next(
                    (original for normalized, original in by_normalized.items()
                     if original not in taken and pattern.match(normalized)),
                    None,
                )
            if match is not None:
                roles[role] = match
                taken.add(match)
                break
    if "cell_id" not in roles:
        # By its words, likewise: "segmentation_mask_id", "Cell no.".
        found = next((n for n in names if n not in taken and is_cell_id_name(n)), None)
        if found is not None:
            roles["cell_id"] = found
            taken.add(found)
    if "image_id" not in roles:
        # By its words when no column is named exactly so: "core_name",
        # "tma_core", "acquisition_id" (spatialbridge's rule, shared with SCIMAP Pro).
        found = next((n for n in names if n not in taken and is_likely_image_identifier_name(n)), None)
        if found is not None:
            roles["image_id"] = found
    return roles


def classify_columns(columns: Iterable[Mapping[str, Any] | str]) -> dict:
    """Split columns into markers and metadata, and guess the column roles.

    `columns` is either bare names or `{"name": ..., "dtype": ...}` mappings;
    supplying dtypes makes the split markedly better, since every non-numeric
    column is metadata regardless of its name.

    Returns `{"markers": [...], "metadata": [...], "roles": {...}}` with the
    input order preserved inside each group -- a table's own column order is
    usually meaningful to whoever produced it, and reordering makes the
    classification screen harder to check.
    """
    names, dtypes = [], {}
    for column in columns or ():
        if isinstance(column, Mapping):
            name = column.get("name")
            if name is None:
                continue
            names.append(str(name))
            dtypes[str(name)] = column.get("dtype")
        else:
            names.append(str(column))
            dtypes[str(column)] = None

    metadata = [n for n in names if looks_like_metadata(n, dtypes.get(n))]
    metadata_set = set(metadata)
    markers = [n for n in names if n not in metadata_set]
    return {"markers": markers, "metadata": metadata, "roles": guess_roles(names)}


def with_cell_id(split: Mapping[str, Any], rows: Mapping[str, Any]) -> dict:
    """`classify_columns`' answer with the cell id read off the first `rows`
    (`{column: values}`) as well as the names: a "label" of cell types is
    passed over, and labels under a name nobody would guess are found."""
    roles = dict(split["roles"])
    named = roles.pop("cell_id", None)
    # Plexora numbers the rows under "id" itself, so a role never names it (`guess_roles`).
    names = [n for n in [*split["markers"], *split["metadata"]] if n != "id"]
    skip = {column for role, column in roles.items() if role != "image_id"}
    skip |= {n for n in names if not is_cell_id_name(n) and (
        normalize_column_name(n) in _METADATA_NAMES or any(w in normalize_column_name(n) for w in _NUMBERING_WORDS))}
    found = cell_id_column(names, rows, image=roles.get("image_id"), skip=skip)
    if found is None and named is not None and all(isinstance(v, (int, float)) for v in rows.get(named, ())):
        found = named  # numbers under the right name, some of them twice: the user is asked, as before
    if found is not None:
        roles["cell_id"] = found
    return {"markers": [n for n in split["markers"] if n != found],
            "metadata": [n for n in rows if n == found or n in split["metadata"]], "roles": roles}


def classify_from_inspection(inspection: Mapping[str, Any]) -> dict:
    """The split for an AnnData or SpatialData table, taken from its structure.

    `var_names` are markers and `obs` columns are metadata by construction --
    the file already draws the line this screen exists to draw for CSV, so the
    user is never asked to confirm it. Roles are still guessed from the obs
    names, since which obs column holds the cell id is not structural.
    """
    obs_columns = inspection.get("obs_columns") or []
    obs_names = [c.get("name") for c in obs_columns if isinstance(c, Mapping) and c.get("name")]
    roles = guess_roles(obs_names)
    # A SpatialData table's region key ("region") names the element it annotates: with one value ("cells") it
    # says nothing about images, and the image is named after the store, as a flat table after its file.
    region = inspection.get("region_key")
    if region and roles.get("image_id") == region:
        column = next((c for c in obs_columns if isinstance(c, Mapping) and c.get("name") == region), {})
        if len(column.get("values") or ()) <= 1:
            roles.pop("image_id")
    return {
        "markers": [str(v) for v in (inspection.get("var_names") or ())],
        "metadata": [str(n) for n in obs_names],
        "roles": roles,
    }
