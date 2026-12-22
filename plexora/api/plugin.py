"""What a plugin declares about itself.

A plugin package exposes a module-level `PLUGIN = Plugin(...)`. Plexora finds
it either through the `plexora.plugins` entry point group (how a third-party
distribution ships) or by scanning the bundled plugins directory (how
first-party ones ship). Both paths produce this same descriptor, so a bundled
plugin gets no privileges an installed one lacks.

The descriptor is data, not behaviour. Everything the host needs in order to
render a tool -- its label, its panels, its assets, what data it needs -- is
declared here, so core never has to name a specific plugin.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, ClassVar, Iterable, Mapping

from plexora.server.models import manifest
from plexora.server.models.project import ROLE_LABELS, ROLE_NAMES, Project

#: Plugin names become URL segments and SQL identifiers, so they are
#: restricted rather than escaped. Matches plexora.api.store's rule.
_SAFE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class Requirement:
    """One thing a plugin needs that the project does not have yet.

    Data rather than a message, because core renders it: the requirements modal
    turns a list of these into a form without knowing which plugin asked or
    what it wants them for. `kind` picks the input widget; `key` is what the
    answer is posted back under.
    """

    #: What the answer is posted back under.
    key: str
    #: 'data' | 'segmentation' | 'classification' | 'features' | 'role'
    #: | 'coordinates' -- selects which input widget the requirements modal
    #: shows.
    kind: str
    #: Shown to the user next to the input widget.
    label: str
    #: Offered but not blocking -- the tool opens whether or not it is given.
    optional: bool = False

    @property
    def role(self) -> str | None:
        """The column role this asks for, for kind == 'role'."""
        return self.key.split(":", 1)[1] if self.key.startswith("role:") else None

    def describe(self) -> dict:
        # `role` is sent, not left for the client to parse back out of `key`.
        # Omitting it is not cosmetic: the requirements modal keys its answers
        # by `requirement.role`, so an absent field made every role select post
        # under the literal key "undefined" -- each field clobbering the last,
        # and the whole lot dropped server-side by with_role_answers' `role in
        # ROLE_NAMES` filter, while `confirm` (which reads `key`, and so worked)
        # marked the questions answered so they were never asked again. The
        # visible symptom was a project silently keeping the adapter's
        # positional row number as its cell id, which puts every segmentation
        # outline on the wrong cell.
        return {"key": self.key, "kind": self.kind, "label": self.label,
                "optional": self.optional, "role": self.role}


#: The acquirable inputs a plugin may name, and how each is described to the
#: user. Roles are generated from ROLE_NAMES so the vocabulary cannot drift
#: from what the project record can actually store.
_INPUT_LABELS = {
    "table": ("data", "Single-cell data"),
    "segmentation": ("segmentation", "Segmentation mask"),
    "markers": ("classification", "Marker and metadata columns"),
    "features": ("features", "Expression values"),
    # Stands in for the x/y role pair wherever the table is built from a read
    # spec -- see `_coordinate_keys`. Never named by a plugin directly: a
    # plugin declares the roles it reads, and core decides which question
    # actually answers them for this project's format.
    "coordinates": ("coordinates", "Cell coordinates"),
}

#: The roles the coordinate question answers, and the key it answers them with.
_COORDINATE_ROLES = ("x", "y")
COORDINATES_KEY = "coordinates"


def _coordinate_keys(project, roles) -> list[str]:
    """How this project's x/y roles are asked for.

    For a CSV they are two ordinary column roles -- the table is the file, and
    a role just names a column in it. For AnnData and SpatialData the table
    does not exist until the adapter builds it, and the coordinates may come
    from a single `obsm` array holding both axes, which no pair of
    single-column selects can express. There the two roles collapse into one
    `coordinates` question.
    """
    wanted = [role for role in _COORDINATE_ROLES if role in roles]
    if not wanted:
        return []
    if project.columns_are_structural:
        return [COORDINATES_KEY]
    return [f"role:{role}" for role in wanted] + _depth_keys(project, wanted)


def _depth_keys(project, wanted) -> list[str]:
    """`["role:z"]` where X and Y are asked for as columns of a z-stack's
    table: there a cell's plane is a coordinate too, and is asked for with
    them. "The cells have no Z" is an answer (DataSpec.flat_cells), so a 2-D
    table over a stack is not stuck. Nothing for a flat image, and nothing for
    AnnData or SpatialData, whose coordinates are one question about two axes.
    """
    if set(wanted) != set(_COORDINATE_ROLES) or project.columns_are_structural:
        return []
    return ["role:z"] if int(getattr(project.image, "depth", 1) or 1) > 1 else []


def _asked_as(project, keys) -> list[str]:
    """`keys` with any `role:x`/`role:y` in it put the way this project can
    answer them -- `_coordinate_keys`, at the place the first one stood.

    For keys a plugin names outside `roles`: its optional inputs, and the ones
    its panel asks for mid-session. Left literal, those were two column selects
    over `obs` on an AnnData project, which cannot point at an `obsm` array --
    the X and Y a user could not give were the ones their file already had.
    """
    wanted = [role for role in _COORDINATE_ROLES if f"role:{role}" in keys]
    asked = []
    for key in keys:
        if key in (f"role:{role}" for role in _COORDINATE_ROLES):
            fresh = _coordinate_keys(project, wanted)
            wanted = []
        else:
            fresh = [key]
        asked.extend(one for one in fresh if one not in asked)
    return asked


def _layer_matches(layer, wanted: str) -> bool:
    """Whether one layer answers a `Requires.layers` entry.

    `kind:<kind>` matches the renderer, anything else matches the modality.
    Two vocabularies in one field because both questions are real: a tool that
    draws over any points layer wants the kind, and one that interprets
    transcripts wants the modality.

    `a|b` is either: one section that draws either of two layers -- the
    Visium panel over HD bins or over standard spots -- is still one entry,
    so `first_layer` can name the card it belongs to.
    """
    if "|" in wanted:
        return any(_layer_matches(layer, one) for one in wanted.split("|") if one)
    if wanted.startswith("kind:"):
        return layer.kind == wanted.split(":", 1)[1]
    return layer.modality == wanted


def _find_layer(project, wanted: str):
    return next((layer for layer in project.all_layers
                 if _layer_matches(layer, wanted)), None)


def _has_layer(project, wanted: str) -> bool:
    return _find_layer(project, wanted) is not None


def layer_requirement(wanted: str, layer=None) -> Requirement:
    """Build a requirement descriptor for a spatial layer.

    Used for the entries in `Requires.layers` and `Requires.optional_layers`:
    `kind="layer"` so the requirements modal renders an "Add layer..." row
    rather than a file field, since a layer is not a path to type but a thing
    to import.

    Args:
        wanted (str): A modality (`"transcripts"`), a kind (`"kind:points"`),
            or several joined with `|` (`"visium_spots|kind:points"`), the
            same vocabulary as `Requires.layers`.
        layer (optional): The project's matching layer, if it already has
            one. Used to say whether it failed to prepare or is still being
            prepared.

    Returns:
        Requirement: The descriptor, labelled from `wanted` (and from
        `layer`'s state, when given).
    """
    if layer is not None and "|" in wanted:
        wanted = layer.modality or wanted
    label = " or ".join(one.split(":", 1)[-1].replace("_", " ").title()
                        for one in wanted.split("|") if one)
    if layer is not None and layer.failed:
        label = f"{label} (failed to prepare)"
    elif layer is not None and layer.pending:
        label = f"{label} (still being prepared)"
    return Requirement(key=f"layer:{wanted}", kind="layer", label=label)


def requirement(key: str, optional: bool = False) -> Requirement:
    """Build one requirement descriptor from its key alone.

    Used to ask for an input no plugin declared up front -- the Cells
    control's "Add Data" button, or code that names a key directly rather
    than going through `Requires`. The wording of the resulting question is
    always core's; this only says which input is being asked for.

    Args:
        key (str): Which input to ask for: `"table"`, `"segmentation"`,
            `"markers"`, `"features"`, `"coordinates"`, or `"role:<name>"`
            for a column role.
        optional (bool, optional): Whether the tool can open without this
            input. Defaults to False.

    Returns:
        Requirement: The descriptor, ready to show in the requirements modal.

    Raises:
        KeyError: If `key` does not name a recognized input.
    """
    if key.startswith("role:"):
        role = key.split(":", 1)[1]
        return Requirement(key=key, kind="role",
                           label=ROLE_LABELS.get(role, role), optional=optional)
    kind, label = _INPUT_LABELS[key]
    return Requirement(key=key, kind=kind, label=label, optional=optional)


#: What a plugin's own code reads: `(C, Y, X)` planes and `[x, y]` tables
#: ("2d"), or volumes and `[x, y, z]` tables ("3d").
DIMS = ("2d", "3d")
#: The 2-D pictures of a volume a plugin's 2-D code may run on AND claim results
#: for (plexora/server/volume/viewspec.py): one plane, a slab projection, an
#: orthogonal section.
REPRESENTATIONS = ("plane", "slab", "section")
#: Calibrations a plugin cannot run without (`z` for a physical 3-D measurement).
SPACING_AXES = ("xy", "z", "t")
#: `frame`: works on one time point at a time. `series`: reads across time.
TIME_MODES = ("frame", "series")


@dataclass(frozen=True)
class Requires:
    """What a datasource must offer before this plugin's tool can open.

    Passed as `Plugin.requires`. Two different questions are kept apart:

    - Could this plugin ever work here? A flat RGB image has no channels, and
      no amount of uploading changes that, so a tool that needs channels is
      hidden entirely on such a project.
    - Can it work right now? A project merely missing its feature table is a
      recoverable state: the tool stays listed, and opening it asks the user
      for whatever is missing.

    Collapsing the two would hide a tool from a project that could use it
    after one upload -- which also hides the upload path itself.

    Image data is never listed here, because every plugin gets it; that is
    the floor of the contract.

    Example:
        ```python
        from plexora.api.plugin import Requires

        requires = Requires(
            table=True,
            roles=("cell_id", "x", "y"),
            optional=("segmentation",),
        )
        ```
    """

    #: Needs a feature table (CSV/AnnData/SpatialData). Acquirable.
    table: bool = False
    #: Needs a segmentation mask. Acquirable.
    segmentation: bool = False
    #: Needs the marker/metadata split to have been established, so it can
    #: offer the user a marker list that is not a guess.
    markers: bool = False
    # A file can hold raw counts in `X` and a log-transformed copy in a layer,
    # and nothing about the values says which is which. Declaring this is what
    # puts that choice, and the log switch beside it, in front of the user
    # once -- never asked for a CSV, which has only one table of numbers.
    #: Reads the marker intensities themselves (raw or log-transformed),
    #: rather than just the table's other columns.
    features: bool = False
    # Declaring a role is what lets core ask for the columns a project never
    # recorded, instead of the plugin growing its own "type the column name"
    # box.
    #: Column roles this plugin reads from the cell table -- the same roles
    #: `ProjectData.schema` reports (`cell_id`, `x`, `y`, `celltype`,
    #: `image_id`, or a role added later).
    roles: tuple[str, ...] = ()
    #: Inputs to offer but never block on, named the same way (`"segmentation"`,
    #: `"role:image_id"`). The tool opens without them; it just does less.
    optional: tuple[str, ...] = ()
    #: Image kinds this plugin cannot handle. 'rgb' is the flat quick-view
    #: path: no channels, so marker tools are meaningless there. Permanent.
    excluded_image_kinds: tuple[str, ...] = ("rgb",)
    # Declaring the modality is what lets core hide a tool that needs a layer
    # no sample has, and report one that is present but still building as
    # "being prepared" rather than as missing. Empty for every plugin that
    # predates this, so nothing changes by default.
    #: Spatial layers this plugin needs, by modality (`"transcripts"`,
    #: `"cell_boundaries"`, `"visium_spots"`) or by kind (`"kind:points"`).
    #: The one requirement that is about the scene rather than the table.
    layers: tuple[str, ...] = ()
    #: Layers to use when present and do without otherwise. Same vocabulary.
    optional_layers: tuple[str, ...] = ()
    # The dimension contract. Every plugin written before volumes reads 2-D
    # planes and 2-D tables, which is exactly what the defaults say -- so on a
    # z-stack such a plugin is offered THROUGH ONE PLANE (the one on screen),
    # every result tagged with it, and refused a projection rather than let a
    # maximum projection pass for a plane (plexora/api/representation.py).
    #: What the plugin's own code reads; see DIMS. `("3d",)` alone hides it on
    #: a planar image, where it could never work.
    dims: tuple[str, ...] = ("2d",)
    #: Which 2-D pictures of a volume its 2-D code may run on; see
    #: REPRESENTATIONS. A plugin listing only `plane` is refused a slab.
    representations: tuple[str, ...] = ("plane",)
    #: Calibrations it cannot run without; see SPACING_AXES.
    spacing: tuple[str, ...] = ()
    #: See TIME_MODES. Nothing shipped reads across time yet.
    time: str = "frame"

    def __post_init__(self):
        unknown = [r for r in self.roles if r not in ROLE_NAMES]
        if unknown:
            raise ValueError(
                f"unknown column role(s) {unknown!r}: expected any of {list(ROLE_NAMES)}"
            )
        for key in self.optional:
            if key not in _INPUT_LABELS and key.split(":", 1)[0] != "role":
                raise ValueError(f"unknown optional requirement {key!r}")
            if key.startswith("role:") and key.split(":", 1)[1] not in ROLE_NAMES:
                raise ValueError(f"unknown column role in optional requirement {key!r}")
        for name, values, vocabulary in (
                ("dims", self.dims, DIMS),
                ("representations", self.representations, REPRESENTATIONS),
                ("spacing", self.spacing, SPACING_AXES)):
            unknown = [value for value in values if value not in vocabulary]
            if unknown:
                raise ValueError(f"unknown {name} {unknown!r}: expected any of {list(vocabulary)}")
        if not self.dims:
            raise ValueError("dims names at least one of " + ", ".join(DIMS))
        if self.time not in TIME_MODES:
            raise ValueError(f"unknown time mode {self.time!r}: expected one of {list(TIME_MODES)}")

    def applies_to(self, project) -> bool:
        """Whether this plugin is compatible with the datasource at all.

        Two permanent facts, not one: the image kind (a flat picture has no
        channels, and nothing the user does will give it any) and the
        modalities present. A required layer that is merely still BUILDING
        does not fail this -- it is present, it is not ready, and that is
        `missing_from`'s answer, which keeps the tool listed and says what it
        is waiting for.
        """
        project = _as_project(project)
        if project.image.kind in self.excluded_image_kinds:
            return False
        if "2d" not in self.dims and not getattr(project.image, "is_volumetric", False):
            # A volume-only tool on a flat image: no upload gives it planes.
            return False
        return all(_has_layer(project, wanted) for wanted in self.layers)

    def first_layer(self, project):
        """The project layer this plugin's first `layers` entry names, or None.

        WHICH LAYER a layer-section plugin is a section FOR. The panel is not a
        free-floating section any more: it is the body of that layer's card in
        the Layers list, so core has to be able to name the layer before the
        plugin's own JavaScript has run -- the card is built from `/config`,
        and the plugin's controller attaches into it afterwards.

        The first entry rather than all of them because a section is one card.
        A plugin that drew two layers would need two sections, which is a
        question to answer when one does.
        """
        project = _as_project(project)
        if not self.layers:
            return None
        return _find_layer(project, self.layers[0])

    def missing_from(self, project) -> list[Requirement]:
        """Which acquirable inputs this datasource still lacks, in the order
        they should be asked for: the file first, then what it contains.

        Roles and markers are reported only once there is a table -- asking
        which column holds the cell id before any columns exist is a question
        with no answers, and the table requirement already covers it.
        """
        project = _as_project(project)
        missing = []
        if self.table and not project.has_table:
            missing.append(requirement("table"))
        if self.segmentation and not project.segmentation.requested:
            missing.append(requirement("segmentation"))
        if project.has_table:
            if self.markers and not project.columns.classified:
                missing.append(requirement("markers"))
            for key in self._column_keys(project):
                if not _answered(project, key):
                    missing.append(requirement(key))
        # Declared layers that are present but not usable yet: still building,
        # failed, or carrying an unanswered question of their own. Reported
        # last because they are the ones the user can do least about -- what
        # they mostly need is to be told, and the card in the Layers panel is
        # where the Retry lives.
        for wanted in self.layers:
            found = _find_layer(project, wanted)
            if found is not None and not (found.available and not found.unresolved):
                missing.append(layer_requirement(wanted, found))
        return missing

    def _column_keys(self, project) -> list[str]:
        """Every question about this project's columns that this plugin's roles
        imply, in ask order -- with x/y already translated into whichever form
        this project's format can actually answer (see `_coordinate_keys`)."""
        keys = [f"role:{role}" for role in self.roles
                if role not in _COORDINATE_ROLES]
        return keys + [key for key in _coordinate_keys(project, self.roles)
                       if key not in keys]

    def _optional_keys(self, project) -> tuple[str, ...]:
        """`optional`, with an optional X and Y asked the way a required pair
        is (`_asked_as`): one `coordinates` question on AnnData and
        SpatialData, Z beside them on a z-stack's table. What that adds is
        dropped where the plugin already requires it."""
        required = self._column_keys(project)
        return tuple(key for key in _asked_as(project, self.optional)
                     if key in self.optional or key not in required)

    def declared_keys(self, project) -> list[str]:
        """Every input this plugin names, required and optional, in ask order.

        Used to work out what has never been put in front of the user -- which
        is not the same question as what is absent, and needs the whole list
        rather than just the unmet part of it.
        """
        project = _as_project(project)
        keys = []
        if self.table:
            keys.append("table")
        if self.segmentation:
            keys.append("segmentation")
        # Ahead of the column questions because it is the consequential one:
        # which numbers are being read decides what every answer below it means.
        if self.features:
            keys.append("features")
        if self.markers:
            keys.append("markers")
        keys.extend(self._column_keys(project))
        keys.extend(f"layer:{wanted}" for wanted in self.layers)
        keys.extend(key for key in self._optional_keys(project) if key not in keys)
        return keys

    def unconfirmed_from(self, project) -> list[Requirement]:
        """Inputs this project has an answer for that the user never gave.

        The column predictor fills in most of a conventionally-named table, and
        a guess that happens to be right is still a guess -- so the first time a
        tool opens, what it depends on is shown once for confirmation, prefilled.
        After that the answer is recorded and never asked for again.

        Absent inputs are deliberately not here: those are `missing_from`'s and
        `optional_missing_from`'s, and listing an input twice would render the
        same field twice in one form.
        """
        project = _as_project(project)
        optional = self._optional_keys(project)
        return [
            requirement(key, optional=key in optional)
            for key in project.unconfirmed(self.declared_keys(project))
            if not _never_confirmed(project, key) and _answered(project, key)
        ]

    def optional_missing_from(self, project) -> list[Requirement]:
        """The non-blocking inputs this datasource lacks, so the modal can
        offer them alongside the required ones.

        Offered once. A user who was shown an optional field and left it blank
        has answered it -- there may be no such column in their data -- and
        re-offering it every time a tool opens is worse than not offering it.
        A plugin that genuinely cannot proceed without one asks for it directly
        through `requested_from`.
        """
        project = _as_project(project)
        missing = []
        for key in project.unconfirmed(self._optional_keys(project)):
            if key == "table" and project.has_table:
                continue
            if key == "segmentation" and project.segmentation.requested:
                continue
            if key == "markers" and project.columns.classified:
                continue
            if key.startswith("role:") or key == COORDINATES_KEY:
                # Through `_answered` rather than reading the role directly, so
                # the states that are answers without being a named column --
                # "one image", a recorded coordinate source -- count here the
                # same way they do for a blocking requirement.
                if not project.has_table or _answered(project, key):
                    continue
            missing.append(requirement(key, optional=True))
        return missing

    def requested_from(self, project, keys: Iterable[str]) -> list[Requirement]:
        """Descriptors for named inputs this project still cannot answer.

        For a plugin demanding something mid-session, after its panel is
        already open -- gating needs an image-id column only when the user
        chooses to write gates back to the source file, which may be an hour
        into a session or never.

        Ignores `confirmed` on purpose: the user may have been offered this as
        an optional field and skipped it, which is a fine answer right up until
        they ask for the one action that cannot proceed without it. Restricted
        to keys the plugin declared, so this cannot become a back door for
        asking about something it never said it used.
        """
        project = _as_project(project)
        declared = set(self.declared_keys(project))
        optional = self._optional_keys(project)
        return [requirement(key, optional=key in optional)
                for key in _asked_as(project, list(keys))
                if key in declared and not _answered(project, key)]

    def satisfied_by(self, project) -> bool:
        """Whether the plugin can be opened as things stand."""
        project = _as_project(project)
        return self.applies_to(project) and not self.missing_from(project)


#: Inputs that are a path the user typed or browsed to, never something the
#: user worked out. Re-exported from the manifest, which owns the rule now --
#: `tests/test_plugins.py` names it and so does the odd plugin test.
_GIVEN_KEYS = manifest.GIVEN_KEYS - {"image"}


def _never_confirmed(project: Project, key: str) -> bool:
    """Whether this input is one the user is never shown for confirmation.

    See `manifest.never_confirmed`, which is the one copy of the rule.
    """
    return manifest.never_confirmed(project, key)


def _answered(project: Project, key: str) -> bool:
    """Whether the project currently holds a value for this input.

    One line, and deliberately: this used to be forty lines of rules that the
    edit page reimplemented slightly differently next door. `manifest` is the
    one reader now, and every surface -- this contract, the edit page, the
    project card, the CLI -- asks it the same question.

    Says nothing about who supplied the value; the predictor's guess counts as
    an answer here, which is why `unconfirmed_from` needs this AND the
    `confirmed` list to tell a guess from a decision.
    """
    return manifest.answered(_as_project(project), key)


def _as_project(project) -> Project:
    """Accept a Project or a raw config entry.

    Callers inside core hold a Project. Tests and a few older call sites hold
    the entry dict, and rejecting those would make this contract annoying to
    exercise without buying any safety.
    """
    if isinstance(project, Project):
        return project
    return Project.from_entry("", project or {})


#: Core menus a plugin may add an entry to. Named here so a typo is a startup
#: error rather than an entry that renders nowhere and cannot be found.
#:
#: 'file'          the File dropdown, on every page.
#: 'open_project'  the tab strip on the Open Project page.
#: 'help'          the Help dropdown, on every page: a plugin's own manual or
#:                 changelog, after core's rows.
#: 'tools'         the Tools dropdown on a page with no project open (home,
#:                 Open Project, Samples, Settings): a tool that starts without
#:                 an image. With a project open, Tools lists the tools that
#:                 apply to it instead (`Plugin.page`, `available_tools`).
NAV_MENUS = ("file", "open_project", "help", "tools")

#: Modifier tokens a shortcut spec may carry, in the order they are printed.
#:
#: `mod` is Cmd on a Mac and Ctrl everywhere else, and it stays unresolved here
#: on purpose: one descriptor is served to every client, and the server has no
#: idea what the reader is typing on. keyboardShortcuts.js resolves and prints
#: it, which is also the only place that knows whether to draw "⌘E" or "Ctrl+E".
SHORTCUT_MODIFIERS = ("mod", "shift", "alt")

#: Keys the browser keeps for itself even when the page calls preventDefault().
#: Declaring one of these buys a shortcut that opens a tab instead of the tool,
#: which is worse than having no shortcut at all -- so it is a startup error
#: here rather than a mystery for whoever presses it.
#:
#: `h` and `m` are the Mac half of the list (Hide and Minimise belong to the
#: window manager, not the page) and are rejected everywhere, because a shortcut
#: that works on one platform and silently does something else on another is
#: exactly the sort of thing a shared descriptor must not express.
UNRELEASED_KEYS = frozenset({"t", "n", "w", "q", "h", "m"})

#: The same question for `mod+shift+<key>`, which is a smaller list but not the
#: empty one it looks like: shift does not hand these back, it just moves them
#: to a different browser command. Reopen-closed-tab, new-incognito-window and
#: close-window are as unreachable from a page as their unshifted originals.
UNRELEASED_SHIFT_KEYS = frozenset({"t", "n", "w"})

#: Punctuation a shortcut may name, spelled as the character `KeyboardEvent.key`
#: reports. Chosen rather than open, so a spec cannot name something no keyboard
#: can produce, and so the printed form stays one glyph wide.
_PUNCTUATION_KEYS = frozenset({",", ".", "/", "\\", "[", "]", "'", ";", "`", "-", "="})


def normalize_shortcut(spec: str, owner: str = "") -> str:
    """Validate a shortcut spec and return it in canonical order.

    The spec is written `"mod+shift+e"`: modifiers from `SHORTCUT_MODIFIERS`
    in any order, then exactly one key. It comes back with the modifiers
    sorted into `SHORTCUT_MODIFIERS` order and lowercased, so two specs that
    mean the same chord compare equal.

    `Plugin.shortcut` and `NavItem.shortcut` already call this; call it
    directly only when building a shortcut spec some other way.

    At least one modifier is required -- a bare letter would be a global
    shortcut competing with the ones plugins already bind against the canvas
    while their own panel is open, and the tool that opens on a keystroke
    must never depend on which panel happens to be listening.

    Args:
        spec (str): The shortcut, e.g. `"mod+e"` or `"mod+shift+e"`.
        owner (str, optional): A name for `spec`, used only in error
            messages -- typically the plugin or nav item it belongs to.

    Returns:
        str: `spec`, with its modifiers sorted and lowercased.

    Raises:
        ValueError: If `spec` has no modifier, an unknown modifier, a
            repeated modifier, an invalid key, or a key that the modifier
            combination reserves for the browser (such as `"mod+t"`).
    """
    where = f" for {owner}" if owner else ""
    parts = [part.strip().lower() for part in str(spec).split("+")]
    if len(parts) < 2 or not all(parts):
        raise ValueError(
            f"invalid shortcut {spec!r}{where}: expected at least one modifier "
            f"and a key, e.g. 'mod+e'"
        )
    *modifiers, key = parts
    unknown = [m for m in modifiers if m not in SHORTCUT_MODIFIERS]
    if unknown:
        raise ValueError(
            f"unknown shortcut modifier(s) {unknown!r}{where}: expected any of "
            f"{list(SHORTCUT_MODIFIERS)}"
        )
    if len(set(modifiers)) != len(modifiers):
        raise ValueError(f"repeated modifier in shortcut {spec!r}{where}")
    # `isascii` as well as `isalnum`: "é".isalnum() is True in Python, and a
    # chord only reachable on some keyboard layouts is not one a descriptor
    # shipped to every user should be able to name.
    if not (len(key) == 1
            and ((key.isalnum() and key.isascii()) or key in _PUNCTUATION_KEYS)):
        raise ValueError(
            f"invalid shortcut key {key!r}{where}: expected one letter, digit or "
            f"one of {sorted(_PUNCTUATION_KEYS)}"
        )
    # Both mod-based forms are checked, against different lists. Adding alt
    # takes the chord out of the browser's menu space entirely, so `mod+alt+t`
    # is fine where neither `mod+t` nor `mod+shift+t` is.
    held = set(modifiers)
    reserved = (UNRELEASED_KEYS if held == {"mod"}
                else UNRELEASED_SHIFT_KEYS if held == {"mod", "shift"}
                else frozenset())
    if key in reserved:
        raise ValueError(
            f"shortcut {spec!r}{where} is reserved by the browser and cannot be "
            f"intercepted by a page; pick another key, or add 'alt'"
        )
    ordered = [m for m in SHORTCUT_MODIFIERS if m in modifiers]
    return "+".join([*ordered, key])


# A plugin whose home is a page of its own -- a library that is not about any
# one datasource, say, and so cannot be a tool panel -- still needs a way in.
# The alternatives were both worse: core naming the plugin in a template, or
# core JavaScript probing a plugin route to decide whether to unhide a hidden
# link, which tests/test_datalayer_requests.py rules out because core must not
# know a plugin's addresses.
@dataclass(frozen=True)
class NavItem:
    """One entry a plugin contributes to a core menu.

    Data, not markup: core renders each entry as a plain link with its own
    classes, so a plugin cannot style, script or restructure a core menu by
    contributing to it. Passed as one of `Plugin.nav_items`.

    Example:
        ```python
        from plexora.api.plugin import NavItem

        nav_items = (
            NavItem(menu="file", label="Open My Plugin…", path="/library"),
        )
        ```
    """

    #: Which core menu this entry appears in: one of `NAV_MENUS` ("file",
    #: "open_project", "help", "tools").
    menu: str
    #: Text shown for this entry.
    label: str
    #: Appended to this plugin's own url_prefix. A plugin can only ever link
    #: into its own namespace, which is what stops a nav entry becoming a way
    #: to point a core menu at an arbitrary URL.
    path: str = ""
    #: Sort key within the menu. Ties break on label, so the order is stable
    #: whatever sequence plugins were discovered in.
    order: int = 0
    #: A Font Awesome name without the `fa-` prefix, e.g. "images". Core renders
    #: it into the menu's icon gutter; a plugin still cannot supply markup, only
    #: name a glyph, so this stays as much data as `label` is.
    icon: str = ""
    #: Keystroke that follows this link, written as in `normalize_shortcut`.
    #: Optional -- an entry with no shortcut simply prints none, and the gutter
    #: stays aligned either way.
    shortcut: str = ""
    #: `open_project` only: the Samples page draws this tab in place, inside
    #: the page, rather than following `path`. The plugin's scripts and styles
    #: are loaded the first time the tab opens, and one of its scripts must
    #: register `window.PlexoraSamplesTabs[panel] = {mount(host) -> cleanup?}`;
    #: core hands it an empty element and nothing else (it never calls the
    #: plugin's routes). `path` stays the link for a page without scripts.
    panel: str = ""

    def __post_init__(self):
        if self.panel and self.menu != "open_project":
            raise ValueError(f"nav item {self.label!r}: only an open_project tab can have a panel")
        if self.panel and not re.fullmatch(r"[a-z][a-z0-9_]*", self.panel):
            raise ValueError(f"nav item {self.label!r}: panel {self.panel!r} must be a lowercase identifier")
        if self.menu not in NAV_MENUS:
            raise ValueError(
                f"unknown nav menu {self.menu!r}: expected any of {list(NAV_MENUS)}"
            )
        # object.__setattr__ because the dataclass is frozen: normalising in
        # __post_init__ is what lets every consumer downstream -- the duplicate
        # check, the client's lookup table -- compare specs as plain strings.
        if self.shortcut:
            object.__setattr__(self, "shortcut",
                               normalize_shortcut(self.shortcut, self.label))


#: The sidebar slot that makes a plugin a LAYER rather than a tool.
#:
#: A tool is something the user opens, works in and closes: it lives in the
#: Tools menu, it takes over the panel, and closing it puts the sidebar back
#: the way it was. A layer is not any of those things. It is part of what the
#: viewer IS for this sample -- it is on from the moment the page loads, it
#: has a visibility checkbox rather than a close button, and there is no state
#: of the app in which it makes sense to "close" it and leave the sample open.
#:
#: Image Channels is the benchmark: a section of the sidebar with real
#: controls over what is drawn. A plugin that declares this slot gets the same
#: standing, under the same rules -- mounted whenever `requires.applies_to`
#: holds, never offered in the Tools menu, never stood down when a tool opens.
LAYER_SECTION_SLOT = "layer_section_slot"


@dataclass(frozen=True)
class Plugin:
    """A plugin's self-description.

    A plugin package exposes exactly one of these, as a module-level
    `PLUGIN = Plugin(...)`. Plexora reads it to mount the plugin's Flask
    blueprint, serve its scripts and styles, add its entry to the Tools menu
    (or another core menu, through `nav_items`), and decide -- through
    `requires` -- whether the current project has what the tool needs before
    it is offered.

    Every field has a default except `name` and `label`, so a first
    descriptor can be as small as a name, a label and a `blueprint_factory`.

    Example:
        ```python
        from plexora.api.plugin import Plugin, Requires


        def _blueprint():
            from my_plugin.server.routes import my_plugin_bp

            return my_plugin_bp


        PLUGIN = Plugin(
            name="my_plugin",
            label="My Plugin",
            version="1",
            blueprint_factory=_blueprint,
            panels={"tool_panel_slot": "my_plugin/panel.html"},
            scripts=("myPluginController.js",),
            styles=("myPlugin.css",),
            requires=Requires(table=True, roles=("cell_id",)),
            icon="chart-simple",
            shortcut="mod+j",
        )
        ```
    """

    #: The layer slot's id, reachable as `Plugin.LAYER_SECTION_SLOT` so a
    #: plugin declaring one never has to import a loose constant.
    LAYER_SECTION_SLOT: ClassVar[str] = LAYER_SECTION_SLOT

    #: Lowercase identifier: letters, digits and underscores, starting with a
    #: letter. Becomes a URL segment (`/plugins/<name>/`) and a SQL
    #: identifier, so it is validated rather than escaped.
    name: str
    #: Shown wherever this plugin is presented to the user, such as the
    #: Tools menu.
    label: str
    #: This plugin's own version string, used only to cache-bust `scripts`
    #: and `styles` (as `?v=<version>`) when they change.
    version: str = "0"

    #: Zero-argument callable returning this plugin's Flask Blueprint, mounted
    #: under /plugins/<name>/ so a plugin can never shadow a core route or
    #: another plugin's, whatever it names its endpoints.
    #:
    #: A factory rather than the Blueprint itself so that importing the
    #: descriptor stays cheap. The descriptor module is what discovery reads;
    #: if it had to build a Blueprint, importing it would drag in the plugin's
    #: whole dependency tree, and a core-only build would pay for addons it
    #: never installs.
    blueprint_factory: Any = None

    #: DOM slot id -> template path, rendered into the page for this tool.
    panels: Mapping[str, str] = field(default_factory=dict)

    # Cache-busted with `version` rather than a hand-typed string kept in sync
    # in two places, which is how the two copies previously drifted apart.
    #: This plugin's client-side script filenames, within its own static/
    #: directory. Core resolves them to full URLs, so a plugin never writes a
    #: path that assumes where the app is mounted.
    scripts: tuple[str, ...] = ()
    #: This plugin's stylesheet filenames, resolved the same way as `scripts`.
    styles: tuple[str, ...] = ()
    #: Scripts loaded on EVERY viewer page this plugin applies to, its tool
    #: open or not -- for a store or a bridge core's own UI talks to (Figure
    #: Builder's captures behind core's bookmarks tray), never for UI of the
    #: plugin's own, which waits for the tool to open. Resolved as `scripts`
    #: are; one also in `scripts` is loaded once (the same URL).
    viewer_scripts: tuple[str, ...] = ()
    #: Scripts loaded on the Settings page, for a card of the plugin's own
    #: there (a product's licence, drawn into #settings_license_products).
    #: Core's Settings never calls a plugin's routes; the plugin's script does,
    #: and draws nothing when they do not answer. Resolved as `scripts` are.
    settings_scripts: tuple[str, ...] = ()

    #: What this plugin needs from the project before its tool can open.
    requires: Requires = field(default_factory=Requires)

    #: One sentence shown in the requirements modal when nothing is blocking:
    #: what these inputs would buy the user, in the plugin's own words.
    #:
    #: Core owns the wording for the blocking case -- "this tool needs a little
    #: more about this project" is true of every plugin. It is the non-blocking
    #: case that cannot be written generically: a form made entirely of optional
    #: fields has to say why anyone would fill it in, and only the plugin knows.
    #: Carried on the descriptor rather than looked up by name, so core still
    #: renders a form without knowing which plugin asked.
    intro: str = ""

    #: Entries this plugin adds to core menus. See NavItem: a plugin whose home
    #: is a page rather than a tool panel has no other way in.
    nav_items: tuple[NavItem, ...] = ()

    #: Whether this plugin colours cells in the viewer. At most one plugin may
    #: do so at a time -- the shader holds a single range table -- so the
    #: client treats this as a claim, not a guarantee.
    owns_cell_layer: bool = False

    #: A Font Awesome name without the `fa-` prefix, drawn in the Tools menu's
    #: icon gutter beside this tool's label. See NavItem.icon.
    icon: str = ""

    #: Keystroke that opens this tool, written as in `normalize_shortcut`.
    #:
    #: Opening is all it can be bound to. A plugin binding its own keys against
    #: the canvas is a separate business it already handles for itself (ROI's
    #: keyDown, Figure Builder's dock), and those fire only while the plugin is
    #: on screen; this one has to work from anywhere in the app, which is
    #: precisely why it is declared to core rather than taken by the plugin.
    shortcut: str = ""

    #: Zero-argument callable returning this plugin's agent capabilities -- a
    #: list of `plexora.agent.registry.Capability` (see plexora/agent). What an
    #: external agent (Claude Code, Codex, Cursor over MCP) may ask this plugin
    #: to do. A factory for the same reason `blueprint_factory` is one: reading
    #: the descriptor must not import the plugin's dependencies, and an agent
    #: that was not asked to use this plugin never pays for it.
    capabilities_factory: Any = None

    #: Zero-argument callable returning what this plugin adds to Plexora's MCP
    #: server beside its capabilities: `{"resources": fn(server, runtime),
    #: "prompts": {skill name: builder}}` -- resources under the plugin's own
    #: URIs, and the builders of the prompts its skills name in the manifest.
    #: A factory for the same reason `capabilities_factory` is one.
    mcp_factory: Any = None

    #: Zero-argument callable returning `provider(ds, mode) -> ExclusionRecord
    #: | None`: the cells this plugin says must be left out of estimation
    #: (plexora/agent/cell_exclusions.py). How a QC layer tells a consumer --
    #: automatic gating's fits, samples and fields -- which cells failed,
    #: without the consumer importing it. A factory for the same reason
    #: `capabilities_factory` is one.
    cell_exclusions_factory: Any = None

    #: Zero-argument callable returning `provider(ds) -> {name: annotation}`:
    #: per-cell values this plugin derives -- QC's status and category, say --
    #: that core and other plugins may read without the plugin's own files or
    #: a write into the user's table (plexora/agent/cell_exclusions.py
    #: `annotations`, `ProjectData.annotations`). An annotation is `{kind:
    #: "category", values (one per loaded table row; None for none),
    #: categories, colors, label, provider, fingerprint}`. Data only: nothing
    #: here is drawn or routed. A factory for the same reason
    #: `capabilities_factory` is one.
    cell_annotations_factory: Any = None

    #: Zero-argument callable returning `colours(ds, state) -> dict | None`:
    #: the colour this plugin's cell layer gives each cell, rebuilt from the
    #: `state` it recorded into a figure scene (`plexora:figure-capture-state`)
    #: against `ds`, a `ProjectData` whose table reads must not go through
    #: `data_model`. Answer `{ids: uint32 (N,), rgba: uint8 (N, 4), notes:
    #: [str]}` -- alpha 0 is "not drawn" -- or None for nothing to draw; raise
    #: when the cells cannot be coloured. How Figure Builder draws a coloured
    #: cell layer into an export at print resolution without importing the
    #: plugin that coloured it (`cell_colours_for`). Core draws the cells;
    #: this answers only their colours. A factory for the same reason
    #: `capabilities_factory` is one.
    cell_colours_factory: Any = None

    #: Zero-argument callable returning `hook(project, before, after) -> dict
    #: | None`: told when a project's expression matrix or its log1p switch
    #: changed (`plexora.api.features`), after the record is written and
    #: before the viewer re-reads the table. `before` and `after` are
    #: `{features_layer, features_log}`. For a plugin that keeps numbers on
    #: the table's scale -- gating's thresholds -- and must move them with it.
    #: What it returns is logged; an exception is logged and never undoes the
    #: change. A factory for the same reason `capabilities_factory` is one.
    expression_change_factory: Any = None

    #: Zero-argument callable returning `hook(project, renames) -> dict | None`:
    #: told when the markers of a project's cell table were renamed in the
    #: file (`plexora.server.models.marker_names`), after the write and before
    #: the viewer re-reads the table. `renames` is `{old name: new name}`. For
    #: a plugin that keeps anything by marker name -- gating's gates -- and
    #: must move it with the rename. What it returns is logged; an exception
    #: is logged and never undoes the rename. A factory for the same reason
    #: `capabilities_factory` is one.
    markers_renamed_factory: Any = None

    #: Zero-argument callable returning `hook(project) -> dict | None`: told
    #: when a project was deleted (`plexora.api.records.delete_project`),
    #: after its record and Plexora's folder for it are gone. For a plugin
    #: that wrote files of its own for the project somewhere else -- Segment &
    #: Quantify's masks and tables, beside the image -- and must remove them.
    #: Answer `{removed: [paths], kept: [{path, why}]}`; an exception is
    #: logged and never stops the delete. A factory for the same reason
    #: `capabilities_factory` is one.
    project_deleted_factory: Any = None

    #: Zero-argument callable returning `rows(limit) -> list[dict]`: this plugin's
    #: own entries for the home page's Recent list, newest first (a notebook, say),
    #: each `{title, meta, href, opened, tone?, icon?}` -- `href` relative to the
    #: app's base URL, `opened` an ISO-8601 time. Core mixes them with the projects
    #: by `opened`. An exception leaves this plugin's rows out. A factory for the
    #: same reason `capabilities_factory` is one.
    recent_factory: Any = None

    #: Which navbar menu lists this tool: "tools" (the default) or "view".
    #: Read server-side when the page splits its tool rows between the two
    #: menus, so it stays out of `describe()` -- the client never needs it.
    #: Core's own Rotate and Flip are the "view" ones (server/core_tools.py):
    #: they change how the image is shown rather than analyse it.
    menu: str = "tools"

    #: Where this tool's row sits in its menu, lowest first. Ties keep
    #: discovery order (bundled plugins by package name, then entry points),
    #: so a plugin that does not set it lands after every one that does.
    order: int = 100

    #: Offer a button for this tool in the viewer's top-right launcher dock,
    #: beside the dataset navigation -- one click from the image, for a tool
    #: whose whole point is the image (Video Studio). Data only: core renders
    #: the button from `icon`, `label` and `shortcut` and wires its click to
    #: the same `toggleTool` a Tools-menu row uses, so the launcher can never
    #: open a tool the menu would not (a locked tool is in neither).
    launcher: bool = False

    #: A path under the plugin's blueprint that its Tools-menu row opens
    #: instead of a sidebar panel, for a tool that is a page of its own (the
    #: SCIMAP notebook). The row, its shortcut and `/<project>/tools/<name>`
    #: all go to `/plugins/<name><page>?project=<project>`: one destination
    #: whichever way the tool is asked for. Empty, the default, keeps the panel.
    page: str = ""

    #: The licence entitlement this WHOLE plugin needs (plexora/licensing/
    #: manifest.py) -- `plugin:<name>` for a plugin licensed as a whole. A
    #: first-party one is listed in the manifest and is part of Pro; a
    #: third-party one is not, and its maker licenses it. None, the default
    #: and what every basic plugin declares, is Free: a third-party plugin
    #: never has to know licensing exists.
    #:
    #: When set and the licence does not unlock it, the plugin is still
    #: installed but not shown: no Tools-menu row, launcher, layer section or
    #: scripts (plugins.unlocked). Its `/panel` answers `locked` instead of the
    #: panel, its blueprint's routes
    #: answer 403 (its static assets excepted), and its capabilities default
    #: to it -- a capability that names its own entitlement, or "free", keeps
    #: that instead: the capability-level answer wins.
    entitlement: str | None = None

    #: For a MIXED plugin -- Free as a whole, with a few Pro actions: bare
    #: blueprint endpoint name -> the entitlement that endpoint needs. The
    #: plugin's other routes, and its manual workflow, stay Free.
    endpoint_entitlements: Mapping[str, str] = field(default_factory=dict)

    # Guided Tutorials (plexora/server/tutorials.py): a plugin's walkthroughs
    # ship with it, so core never names one. Each file is a tutorial whose id
    # starts with `<plugin>.`; its steps point at `data-guide="<plugin>.<name>"`
    # attributes in the plugin's own markup and wait for its own `plexora:*`
    # events. Help > Guided Tutorials lists them, and the first time the tool
    # opens its tutorial is offered (never started).
    #: Directories of tutorial YAML, usually `(str(Path(__file__).parent / "tutorials"),)`.
    tutorials: tuple[str, ...] = ()

    def __post_init__(self):
        # Only a plugin that names an entitlement pays for checking one: a
        # Free plugin's descriptor imports nothing from licensing.
        if self.entitlement is not None or self.endpoint_entitlements:
            from biocognia.entitlements import valid as _valid_entitlement

            if self.entitlement is not None and not _valid_entitlement(self.entitlement):
                raise ValueError(f"plugin {self.name!r}: malformed entitlement "
                                 f"{self.entitlement!r}")
            for endpoint, needed in (self.endpoint_entitlements or {}).items():
                if not _valid_entitlement(needed):
                    raise ValueError(f"plugin {self.name!r}: endpoint {endpoint!r} names a "
                                     f"malformed entitlement {needed!r}")
        if not _SAFE_NAME.match(self.name or ""):
            raise ValueError(
                f"invalid plugin name {self.name!r}: expected lowercase letters, "
                "digits and underscores, starting with a letter"
            )
        if self.shortcut:
            object.__setattr__(self, "shortcut",
                               normalize_shortcut(self.shortcut, self.name))
        if self.page and (not self.page.startswith("/") or "?" in self.page or ".." in self.page):
            raise ValueError(f"plugin {self.name!r}: page {self.page!r} must be a path "
                             "under the plugin's blueprint, starting with '/'")

    @property
    def is_layer_section(self) -> bool:
        """Whether this plugin is a viewer LAYER rather than a tool.

        Read off the slot it declares rather than carried as a flag, because
        the slot is the thing that has to be true: a plugin claiming to be a
        layer with no panel for the layer slot would be listed nowhere and
        rendered nowhere. See LAYER_SECTION_SLOT.
        """
        return LAYER_SECTION_SLOT in (self.panels or {})

    @property
    def url_prefix(self) -> str:
        return f"/plugins/{self.name}"

    def load_blueprint(self):
        """Build the Blueprint. Called once, at install time, only for plugins
        this process actually activates."""
        return self.blueprint_factory() if self.blueprint_factory is not None else None

    def load_capabilities(self) -> list:
        """This plugin's agent capabilities; [] when it declares none."""
        if self.capabilities_factory is None:
            return []
        return list(self.capabilities_factory() or [])

    def asset_urls(self, kind: str, base_url: str = "") -> list[str]:
        """Cache-busted, base-URL-safe URLs for this plugin's assets.

        `base_url` is prepended so plugin assets resolve under a mounted
        deployment (Jupyter's proxy sets PLEXORA_BASE_URL). Core's own template
        tags are built the same way, for the same reason: they used to be
        written relative to the page (`../client/...`), which resolves against
        whatever URL the page was served at and so broke on any page that was
        not exactly one segment deep -- see tests/test_page_assets.py.
        """
        assets = {"scripts": self.scripts, "viewer_scripts": self.viewer_scripts,
                  "settings_scripts": self.settings_scripts}.get(kind, self.styles)
        return [f"{base_url}{self.url_prefix}/static/{name}?v={self.version}" for name in assets]

    def describe(self) -> dict:
        """The shape core hands the client for the Tools menu.

        `entitlement` only for a plugin that needs a licence; a Free plugin's
        shape is unchanged from before licensing existed. A plugin the licence
        does not unlock is never described to a page (plugins.unlocked).
        """
        out = {"name": self.name, "label": self.label,
               "icon": self.icon, "shortcut": self.shortcut}
        if self.launcher:
            out["launcher"] = True
        if self.page:
            out["page"] = f"/plugins/{self.name}{self.page}"
        if self.entitlement:
            out["entitlement"] = self.entitlement
        return out

    def describe_nav(self, base_url: str = "") -> list[dict]:
        """This plugin's menu entries, with hrefs already resolved.

        `id` is stamped from the plugin name and the path so the element can be
        found by a test or a stylesheet without core having to invent a naming
        scheme per plugin. Built here, next to `asset_urls`, for the same
        reason: a URL a plugin writes itself is a URL that assumes where the app
        is mounted.
        """
        return [
            {
                "menu": item.menu,
                "label": item.label,
                "href": f"{base_url}{self.url_prefix}{item.path}",
                "id": f"nav_{self.name}{item.path.replace('/', '_').rstrip('_')}",
                "order": item.order,
                "plugin": self.name,
                "icon": item.icon,
                "shortcut": item.shortcut,
                # A Samples-page tab drawn in place: the panel id its script
                # registers, and the plugin's assets to load first.
                "panel": item.panel,
                "assets": ({"scripts": self.asset_urls("scripts", base_url),
                            "styles": self.asset_urls("styles", base_url)} if item.panel else None),
            }
            for item in self.nav_items
        ]


#: The old private spelling. Kept because it reads better at the call sites
#: inside this module and because plugin tests reference it.
_requirement = requirement


def cell_colours_for(name: str):
    """`colours(ds, state)` from the plugin called `name`
    (`Plugin.cell_colours_factory`), or None when that plugin is not active in
    this build, declares none, or fails to load one.

    By name, so a caller -- Figure Builder's export, drawing the cell layer a
    panel was captured with -- reaches the plugin that owns the layer without
    importing it, and a build without that plugin answers None rather than
    failing.
    """
    from plexora.server import plugins as plugin_registry

    if not name or not _SAFE_NAME.match(str(name)):
        return None
    wanted = plugin_registry.requested()
    if wanted is not None and name not in wanted:
        return None
    if name not in plugin_registry.available_names():
        return None
    plugin = plugin_registry.load(name)
    factory = getattr(plugin, "cell_colours_factory", None) if plugin else None
    if factory is None:
        return None
    try:
        return factory()
    except Exception:  # pragma: no cover - a broken third-party plugin
        return None
