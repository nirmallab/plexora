"""How a figure explains itself.

Two outputs from one function, because they are the same facts for two readers:
`manifest()` is the machine-readable record that ships beside the export, and
`lines()` is the page appended to a PDF for the human holding the printout.

The thing worth getting right is what counts as provenance. Not "this figure was
made in Plexora" -- that explains nothing. What a reader needs in order to
believe, or to reproduce, a panel:

* which image, and which REGION of it, in the image's own coordinates;
* how big that region is in microns, or an explicit statement that the scale is
  unknown;
* which channels, with the display window and colour each was drawn with;
* which plugin drew which overlay, and at what version;
* what the export could NOT reproduce, named rather than omitted.

That last one is the point of this file existing rather than the export just
writing a title page. An export that silently leaves out the phenotype colouring
a figure was made to show is an export that misrepresents the figure, and the
only defence against that is to say so in writing, on the artefact itself.
"""

from __future__ import annotations

from datetime import datetime, timezone

from plexora.plugins.figure_builder.server import compose


def manifest(document, results, options):
    """The machine-readable record: `figure-provenance.json`.

    Deliberately holds the scene snapshots verbatim. A manifest that summarised
    them would be a second description of the same thing, and the summary is the
    one that goes stale.
    """
    return {
        "manifest_version": 1,
        "generated_at": _now(),
        "figure": {
            "figure_id": document["figure_id"],
            "title": document["title"],
            "revision": document["revision"],
            "created_at": document["created_at"],
            "updated_at": document["updated_at"],
        },
        "export": {
            "format": options.get("format"),
            "dpi": options.get("dpi"),
            "pages": [page["page_id"] for page in document["pages"]],
        },
        "sources": [
            {
                "source_id": source["source_id"],
                "kind": source["kind"],
                "datasource": source["datasource"],
                "image": source["image"],
                "pixel_size": source["pixel_size"],
                "fingerprint": source["fingerprint"],
            }
            for source in document["sources"].values()
        ],
        "panels": [
            {
                "panel_id": panel["panel_id"],
                "label": result.get("label"),
                "source_id": panel["source_id"],
                "placement": panel["placement"],
                "scene": panel["scene"],
                "derived_from": panel["derived_from"],
                "render": result,
            }
            for panel, result in results
        ],
    }


def lines(document, results, options):
    """The provenance page, as lines of text.

    Text rather than a layout because it is appended as a plain page: a table
    that has to fit is a table that eventually does not, and a figure's
    provenance must never be the thing that fails to export.
    """
    out = [
        document["title"],
        "",
        f"Exported {_now()} · revision {document['revision']} · "
        f"{options.get('format', 'pdf').upper()} at {options.get('dpi')} DPI",
        "",
        "SOURCES",
    ]
    for source in document["sources"].values():
        name = source["display_name"] or source["datasource"] or source["source_id"]
        size = source["image"]
        scale = (f"{source['pixel_size']['value']:g} {source['pixel_size']['unit']}/px "
                 f"({source['pixel_size']['source']})"
                 if source["pixel_size"] else "scale information unavailable")
        out.append(f"  {name} — {size['width']} × {size['height']} px — {scale}")
    if not document["sources"]:
        out.append("  (none)")

    out += ["", "PANELS"]
    for panel, result in results:
        out.extend(_panel_lines(document, panel, result))

    limitations = _limitations(results)
    if limitations:
        out += ["", "NOT REPRODUCED IN THIS EXPORT"]
        out += [f"  {line}" for line in limitations]
        out += [
            "",
            "  These are stated rather than omitted. Except for the panels",
            "  named here, the panels above were re-rendered from the source",
            "  image at the resolution requested, with the cell layers listed",
            "  under each; an overlay listed here was drawn by a tool that",
            "  cannot redraw it from what a figure stores, or its cell data",
            "  could not be read at export time, and appears only in the",
            "  on-screen preview.",
        ]
    return out


def _panel_lines(document, panel, result):
    source = document["sources"].get(panel["source_id"], {})
    viewport = panel["scene"]["viewport"]
    label = result.get("label") or panel["panel_id"]
    name = source.get("display_name") or source.get("datasource") or "unknown source"

    out = [f"  {label} — {name}",
           f"      region  x {viewport['x']:.1f}  y {viewport['y']:.1f}  "
           f"w {viewport['w']:.1f}  h {viewport['h']:.1f}  (full-resolution image pixels)"]
    orientation = viewport.get("orientation")
    if orientation:
        # How the field was seen, which is how it is drawn: without this line
        # the region above describes a picture nobody was shown.
        flips = [name for flag, name in ((orientation["flip_h"], "flipped horizontally"),
                                         (orientation["flip_v"], "flipped vertically")) if flag]
        turned = f"turned {orientation['degrees']:g}°" if orientation["degrees"] else ""
        out.append("      shown   " + ", ".join(part for part in [turned, *flips] if part)
                   + f"; frame {orientation['frame_w']:.1f} × {orientation['frame_h']:.1f} px")

    frame_w = (orientation or {}).get("frame_w") or viewport["w"]
    frame_h = (orientation or {}).get("frame_h") or viewport["h"]
    pixel_size = source.get("pixel_size")
    if pixel_size:
        across = frame_w * pixel_size["value"]
        down = frame_h * pixel_size["value"]
        out.append(f"      field   {compose.format_microns(across)} × "
                   f"{compose.format_microns(down)}")
    else:
        out.append("      field   scale information unavailable")

    if result.get("effective_dpi"):
        out.append(f"      source detail {result['effective_dpi']:g} DPI at this size"
                   + (f" (requested {result['requested_dpi']})"
                      if result.get("requested_dpi") else ""))

    for channel in panel["scene"]["channels"]:
        if not channel.get("visible", True):
            continue  # not drawn (`composite` skips it), so not listed as drawn
        colour = channel["color"]
        out.append(
            f"      channel {channel['fullname_at_capture'] or channel['key']}"
            f"  window {channel['window'][0]:g}–{channel['window'][1]:g}"
            f"  rgb({colour['r']},{colour['g']},{colour['b']})")

    for name, contribution in panel["scene"]["plugins"].items():
        if name == "volume":
            # Core's record of the z-stack view, not an overlay: say which.
            state = (contribution or {}).get("state") or {}
            view = state.get("cut") or state.get("mode") if isinstance(state, dict) else None
            if view:
                out.append(f"      view    {view}")
            continue
        out.append(f"      overlay {name} {contribution['version']}")
    for layer in result.get("overlays_drawn") or []:
        # Drawn from the source at this resolution, so stated as drawn.
        out.append(f"      cells   {layer['name']} drawn as {layer['mode']}, "
                   f"opacity {layer['opacity']:g}")
    return out


def _limitations(results):
    channels = set()
    overlays = set()
    for _, result in results:
        channels.update(result.get("missing_channels") or [])
        overlays.update(result.get("missing_overlays") or [])

    def labels(flag):
        return [result.get("label") or panel["panel_id"]
                for panel, result in results if result.get(flag)]

    out = []
    # The same caveats `export._warnings` raises, on the page that travels
    # with the PDF.
    if labels("missing_source"):
        out.append("panels whose source image is no longer available (exported black): "
                   + ", ".join(labels("missing_source")))
    if labels("stale_view"):
        out.append("panels whose image no longer has the plane they were captured on "
                   "(exported at the default plane): " + ", ".join(labels("stale_view")))
    if labels("client_rendered"):
        out.append("3-D panels exported from the picture the viewer's 3-D view drew, "
                   "not re-rendered: " + ", ".join(labels("client_rendered")))
    if channels:
        out.append("channels no longer present in the source: " + ", ".join(sorted(channels)))
    if overlays:
        out.append("overlays shown only in the on-screen preview: "
                   + ", ".join(sorted(overlays)))
    notes = sorted({note for _, result in results for note in result.get("overlay_notes") or []})
    out.extend(f"  {note}" for note in notes)
    return out


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
