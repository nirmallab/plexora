// SCIMAP's line icons: the approved design's own glyphs, 24-unit boxes drawn
// with a 1.8 stroke in currentColor, so a button's ink colours its icon.
//
// Inline SVG rather than Font Awesome because the design draws these shapes
// (a lasso, a hex cluster, a TV) that FA has no equivalent for, and one family
// of strokes reads as one family.
window.ScimapIcons = (function () {
    "use strict";

    const PATHS = {
        table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M9 9v11"/>',
        crosshair: '<circle cx="12" cy="12" r="6.5"/><path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4"/>',
        sliders: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
        tag: '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
        cluster: '<circle cx="7" cy="8" r="3"/><circle cx="17" cy="7" r="3"/><circle cx="12" cy="17" r="3"/>',
        scatter: '<path d="M3 3v18h18"/><circle cx="8" cy="15" r="1.4"/><circle cx="11" cy="10" r="1.4"/><circle cx="15" cy="14" r="1.4"/><circle cx="17" cy="7" r="1.4"/><circle cx="20" cy="11" r="1.4"/>',
        pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
        merge: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="12" r="2"/><path d="M6 8v8M8 6c5 0 8 2 8 6"/>',
        bars: '<rect x="4" y="4" width="6" height="16" rx="1"/><rect x="14" y="9" width="6" height="11" rx="1"/><path d="M4 11h6M14 14h6"/>',
        grid: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
        distance: '<circle cx="5" cy="19" r="2"/><circle cx="19" cy="5" r="2"/><path d="M7 17 17 7" stroke-dasharray="2 3"/>',
        network: '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="m8.7 10.6 6.6-3.2M8.7 13.4l6.6 3.2"/>',
        hexes: '<path d="M12 2.5l4 2.3v4.6L12 11.7 8 9.4V4.8z"/><path d="M7 12.3l4 2.3v4.6l-4 2.3-4-2.3v-4.6z"/><path d="M17 12.3l4 2.3v4.6l-4 2.3-4-2.3v-4.6z"/>',
        image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
        layers: '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
        cog: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
        history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
        database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
        folderPlus: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 11v5M9.5 13.5h5"/>',
        chip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
        key2: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 8.2-8.2M17 6l2 2M15 8l2 2"/>',
        book: '<path d="M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h10"/>',
        trayUp: '<path d="M12 15V4M7.5 8.5 12 4l4.5 4.5M4 14v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
        trayDown: '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M4 14v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
        notebook: '<rect x="5" y="3" width="15" height="18" rx="2"/><path d="M16 3v18M3 7h4M3 12h4M3 17h4"/>',
        shelf: '<path d="M4 4v16M8.5 7v13M13 4v16M17 5l3.5 15"/>',
        summary: '<path d="M4 6h16M4 12h16M4 18h9"/>',
        chevD: '<path d="m6 9 6 6 6-6"/>',
        chevR: '<path d="m9 6 6 6-6 6"/>',
        chevL: '<path d="m15 6-6 6 6 6"/>',
        enter: '<path d="M20 5v6a4 4 0 0 1-4 4H5"/><path d="m9 10-5 5 5 5"/>',
        check: '<path d="M20 6 9 17l-5-5"/>',
        search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
        panelClose: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M16 10l-2 2 2 2"/>',
        panelOpen: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M13 10l2 2-2 2"/>',
        download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
        play: '<path d="M7 5v14l11-7z" fill="currentColor" stroke="none"/>',
        playAll: '<path d="M5 5v14l8-7z M13 5v14l8-7z" fill="currentColor" stroke="none"/>',
        x: '<path d="M6 6l12 12M18 6 6 18"/>',
        eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
        eyeOff: '<path d="M10.6 5.1A10.4 10.4 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.6 3.4M6.6 6.6C3.7 8.5 2 12 2 12s3.6 7 10 7a9.8 9.8 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2M3 3l18 18"/>',
        // Magic select's modes (the draw bar's Add, Remove, Scribble).
        plusCircle: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
        minusCircle: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
        brush: '<path d="M9.1 14.9 19 5a2.1 2.1 0 0 1 3 3l-9.9 9.9"/><path d="M7 14c-2 0-3.5 1.5-3.5 3.5 0 1.2-.5 2-1.5 2.5 1 .7 2.3 1 3.5 1C8 21 10 19 10 17a3 3 0 0 0-3-3z"/>',
        lasso: '<path d="M7 18c-2.5-1-4-3-4-5.5C3 8 7 5 12 5s9 3 9 7.5S17 20 12 20c-1.2 0-2.3-.2-3.3-.5"/><circle cx="7" cy="19" r="1.6"/>',
        tv: '<rect x="2.5" y="7" width="19" height="13" rx="2"/><path d="m8 3 4 4 4-4"/><path d="M6 20.5h12" opacity="0"/>',
        external: '<path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
        warning: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
        info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
        // Distance gradients: lines stepping away from an edge, each fainter.
        steps: '<path d="M4 4c3 5 3 11 0 16"/><path d="M9 5c2.4 4.6 2.4 9.4 0 14" opacity=".75"/><path d="M14 6.5c1.8 3.6 1.8 7.4 0 11" opacity=".5"/><path d="M19 8c1.2 2.6 1.2 5.4 0 8" opacity=".3"/>',
        // The guide: a compass needle, for "show me the way through this".
        compass: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2.2 4.8-4.8 2.2 2.2-4.8z"/>',
        pin: '<path d="M9 4h6l-1 6 3 3v2H7v-2l3-3z"/><path d="M12 15v6"/>',
        branch: '<circle cx="6" cy="5" r="2.2"/><circle cx="6" cy="19" r="2.2"/><circle cx="18" cy="8" r="2.2"/><path d="M6 7.2v9.6M18 10.2c0 4-6 3-10.6 6.8"/>',
        help: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.4a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.2 1-1.2 1.9M12 16.8v.1"/>',
        pause: '<path d="M9 5v14M15 5v14"/>',
        flask: '<path d="M9 3h6M10 3v6L4.8 18.2A1.9 1.9 0 0 0 6.5 21h11a1.9 1.9 0 0 0 1.7-2.8L14 9V3M7.5 15h9"/>',
        lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
        file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
        folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
        plus: '<path d="M12 5v14M5 12h14"/>',
        minus: '<path d="M5 12h14"/>',
        fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
        sizes: '<circle cx="6" cy="16" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="13" r="2.4" fill="currentColor" stroke="none"/><circle cx="18.5" cy="9" r="3.4" fill="currentColor" stroke="none"/>',
        refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
        stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
        // The assistant's two ways of working (its Settings): it thinks about results, or it only runs.
        brain: '<path d="M12 5.5A2.5 2.5 0 0 0 7 5.6a3 3 0 0 0-2.4 3.6 3.2 3.2 0 0 0-.4 5.3A3 3 0 0 0 6.5 18 2.8 2.8 0 0 0 12 18z"/><path d="M12 5.5a2.5 2.5 0 0 1 5 .1 3 3 0 0 1 2.4 3.6 3.2 3.2 0 0 1 .4 5.3 3 3 0 0 1-2.3 3.5A2.8 2.8 0 0 1 12 18"/><path d="M12 5.5V18M8.5 11.5a2.5 2.5 0 0 0 3.5-1M15.5 11.5a2.5 2.5 0 0 1-3.5-1"/>',
        playCircle: '<circle cx="12" cy="12" r="9"/><path d="M10 8.3v7.4l5.8-3.7z"/>',
        figure: '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/><rect x="3" y="13" width="18" height="8" rx="1"/>',
        // The message box: who added a step, how much it does by itself, send, "/" and a question.
        assistant: '<path d="M12 3v5M12 16v5M3 12h5M16 12h5"/><circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none"/>',
        modes: '<rect x="4" y="4.5" width="16" height="6" rx="2"/><rect x="4" y="13.5" width="16" height="6" rx="2"/><path d="M8 7.5h.01M8 16.5h.01"/>',
        send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
        slash: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M14 8l-4 8"/>',
        question: '<circle cx="12" cy="5.5" r="2.3"/><circle cx="5.5" cy="18" r="2.3"/><circle cx="18.5" cy="18" r="2.3"/><path d="M11 7.6 6.6 16M13 7.6l4.4 8.4M8 18h8"/>',
        code: '<path d="m8 7-5 5 5 5M16 7l5 5-5 5"/>',
        dots: '<circle cx="5" cy="12" r="1.7" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.7" fill="currentColor" stroke="none"/>',
        // Two groups of samples side by side (Association with outcome): not `dots`, which is a "more" menu.
        strip: '<path d="M3 3v18h18"/><circle cx="9" cy="8" r="1.5" fill="currentColor" stroke="none"/><circle cx="8" cy="12.5" r="1.5" fill="currentColor" stroke="none"/><circle cx="10" cy="16" r="1.5" fill="currentColor" stroke="none"/><circle cx="16" cy="5.5" r="1.5" fill="currentColor" stroke="none"/><circle cx="17.5" cy="9.5" r="1.5" fill="currentColor" stroke="none"/><circle cx="15.5" cy="13" r="1.5" fill="currentColor" stroke="none"/>',
        copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
        trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
        scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
        rename: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
        up: '<path d="m6 15 6-6 6 6"/>',
        down: '<path d="m6 9 6 6 6-6"/>',
        collapse: '<path d="m7 15 5-5 5 5"/>',
        expand: '<path d="m7 9 5 5 5-5"/>',
        upload: '<path d="M12 20V9M7 14l5-5 5 5M5 4h14"/>',
        back: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
        key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M15 8l2 2"/>',
        undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
        redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>',
        wand: '<path d="m15 4 5 5L9 20l-5-5z"/><path d="m12 7 5 5"/><path d="M5 3v4M3 5h4M19 15v4M17 17h4"/>',
        swap: '<path d="M7 4 3 8l4 4"/><path d="M3 8h13"/><path d="m17 20 4-4-4-4"/><path d="M21 16H8"/>',
        violin: '<path d="M12 3c-1.6 3.4-4 5.6-4 9s2.4 5.6 4 9c1.6-3.4 4-5.6 4-9s-2.4-5.6-4-9z"/><path d="M9.5 12h5"/>',
        map: '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
        // An Image overlay: a picture with cells outlined on it.
        overlay: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2.4"/><circle cx="15" cy="14" r="2.4"/><path d="M3 17l5-4 4 3"/>',
        pie: '<path d="M11 4a8 8 0 1 0 9 9h-9z"/><path d="M14 3.2A8 8 0 0 1 20.8 10H14z"/>',
        density: '<circle cx="12" cy="12" r="2.5"/><circle cx="12" cy="12" r="6" opacity=".65"/><circle cx="12" cy="12" r="9.5" opacity=".35"/>',
        radii: '<circle cx="12" cy="12" r="1.6"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="9"/>',
        // Cell aggregates: a patch packed with one kind of cell.
        clump: '<circle cx="12" cy="12" r="9" stroke-dasharray="2.6 2.4"/><circle cx="9.6" cy="10" r="1.8"/><circle cx="14.4" cy="10" r="1.8"/><circle cx="12" cy="14.4" r="1.8"/>',
        // Outline regions: one structure inside a drawn line.
        outline: '<path d="M12 3.5c4.6 0 8.5 2.6 8.5 7.6 0 4.6-3 9.4-8 9.4-5.2 0-9-3.6-9-8.6 0-4.8 3.6-8.4 8.5-8.4z"/><circle cx="9.4" cy="10" r="1.5"/><circle cx="14.4" cy="9.6" r="1.5"/><circle cx="12" cy="14.6" r="1.5"/>',
        voronoi: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 11l6-2 3-6M9 9l3 7-9 1M12 16l5-4 4 1M17 12l-2-9M12 16l-1 5"/>',
        // Larger, and back to its size: the Subsets map.
        enlarge: '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
        shrink: '<path d="M20 10h-6V4M4 14h6v6M14 10l7-7M10 14l-7 7"/>',
        full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
        stacked: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="4" y="10" width="6" height="10" rx="1"/><rect x="14" y="7" width="6" height="6" rx="1"/><rect x="14" y="13" width="6" height="7" rx="1"/>',
        columns: '<path d="M3 20h18"/><rect x="5" y="11" width="3.2" height="9" rx=".6"/><rect x="10.4" y="5" width="3.2" height="15" rx=".6"/><rect x="15.8" y="14" width="3.2" height="6" rx=".6"/>',
        hbars: '<path d="M4 3v18"/><rect x="4" y="5" width="11" height="3.4" rx=".6"/><rect x="4" y="10.3" width="16" height="3.4" rx=".6"/><rect x="4" y="15.6" width="7" height="3.4" rx=".6"/>',
        grouped: '<path d="M3 20h18"/><rect x="4" y="9" width="3" height="11" rx=".5"/><rect x="7.6" y="13" width="3" height="7" rx=".5"/><rect x="13.4" y="6" width="3" height="14" rx=".5"/><rect x="17" y="11" width="3" height="9" rx=".5"/>',
        hist: '<path d="M3 20h18"/><path d="M5 20v-4h3v-7h3V4h3v8h3v4h2v4"/>',
        unfull: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
        list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1.2"/><circle cx="4.5" cy="12" r="1.2"/><circle cx="4.5" cy="18" r="1.2"/>',
        compare: '<path d="M12 3v18"/><rect x="3" y="9" width="6" height="11" rx=".8"/><rect x="15" y="5" width="6" height="15" rx=".8"/>',
        // Survival: two Kaplan-Meier steps falling over time.
        survival: '<path d="M3 3v18h18"/><path d="M6 6h4v4h4v3h5"/><path d="M6 9h3v6h5v3h5" opacity=".55"/>',
        shield: '<path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.3 7.5 9.5 4.3-1.2 7.5-4.9 7.5-9.5V6z"/><path d="m9 12 2 2 4-4"/>',
        forest: '<path d="M12 3v18"/><path d="M5 7h9M8 12h10M4 17h7"/><circle cx="9.5" cy="7" r="1.4"/><circle cx="13" cy="12" r="1.4"/><circle cx="7.5" cy="17" r="1.4"/>',
        filter: '<path d="M4 5h16l-6 7.5V19l-4 1.5v-8z"/>',
        save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><rect x="8" y="13" width="8" height="5" rx=".6"/>',
        // Prepare's setup: a drag handle, the move arrows, a nucleus, a table file.
        grip: '<circle cx="9" cy="6" r="1" fill="currentColor"/><circle cx="15" cy="6" r="1" fill="currentColor"/><circle cx="9" cy="12" r="1" fill="currentColor"/><circle cx="15" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="18" r="1" fill="currentColor"/><circle cx="15" cy="18" r="1" fill="currentColor"/>',
        arrowR: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
        arrowL: '<path d="M19 12H5"/><path d="m11 6-6 6 6 6"/>',
        nucleus: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/>',
        fileTable: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><path d="M8 13h8M8 17h8M12 13v4"/>',
        // The ROI map's drawing tools (the main viewer's draw bar: Select, Polygon, Rectangle; Freehand is `pen`).
        hand: '<path d="M18 11V6a2 2 0 0 0-4 0v5"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.9-6-2.4l-3.6-3.6a2 2 0 0 1 2.8-2.8L7 15"/>',
        polygon: '<path d="M12 3 21 9.5 17.5 20h-11L3 9.5z"/><circle cx="12" cy="3" r="1.3"/><circle cx="21" cy="9.5" r="1.3"/><circle cx="17.5" cy="20" r="1.3"/><circle cx="6.5" cy="20" r="1.3"/><circle cx="3" cy="9.5" r="1.3"/>',
        square: '<rect x="4" y="4" width="16" height="16" rx="1.5"/>',
        squarePlus: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M12 8.5v7M8.5 12h7"/>',
        pointer: '<path d="M6 3.5 18.5 12l-5.6 1.3 3.2 6.2-2.3 1.2-3.2-6.2L6.5 18z"/>',
        // The Advanced analysis library: a shelf of analyses, one of them picked.
        library: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><circle cx="17" cy="17" r="3.6"/>',
        // Cell polarization: a cell with its marker gathered at one side, and the way it points.
        polar: '<ellipse cx="10" cy="12" rx="7" ry="6.5"/><path d="M13.5 7.6a6.6 6.6 0 0 1 0 8.8"/><path d="M10 12h11M18 9l3 3-3 3"/>',
        // A rose: sectors of a circle, longer where more cells point.
        rose: '<circle cx="12" cy="12" r="9"/><path d="M12 12 18.4 5.6A9 9 0 0 1 21 12zM12 12 12 7.5a4.5 4.5 0 0 0-4.5 4.5z"/>',
        // Lines across distance bins.
        lines: '<path d="M3 21h18M3 3v18"/><path d="m6 9 4 3 4-1 5 5"/><path d="m6 15 4-2 4 2 5-6"/>',
        // Two cells that touch, the border they share drawn heavy (Cell polarization's At the contact).
        contact: '<circle cx="8" cy="12" r="6"/><circle cx="17" cy="12" r="5"/><path d="M13.6 8.2v7.6" stroke-width="3"/>',
        // A cell with its signal heavy on one stretch of its outline (Around the cell).
        around: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 7 4" stroke-width="3"/><circle cx="12" cy="12" r="1.5"/>',
    };

    function svg(name, extra) {
        const body = PATHS[name] || "";
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' +
            ((extra && extra.weight) || 1.8) +
            '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
            body + "</svg>";
    }

    // A <span class="sm-ic"> holding the glyph; `size` "sm" (14) or "xs" (12).
    function el(name, size) {
        const span = document.createElement("span");
        span.className = "sm-ic" + (size ? " sm-ic-" + size : "");
        span.innerHTML = svg(name);
        return span;
    }

    // SCIMAP Pro's logo (scimappro's website brand mark), served beside the
    // plugin's scripts.
    function mark() {
        return logo("scimapLogo.png", "sm-brand-mark", 20, 26);
    }

    // BioCognia's mark, in grey: what BioCognia Intelligence says or made.
    function intelligence() {
        return logo("biocogniaMark.png", "sm-bi-mark", 9, 12);
    }

    function logo(file, className, width, height) {
        const root = document.getElementById("sm_workspace");
        const img = document.createElement("img");
        img.className = className;
        img.src = ((root && root.dataset.base) || "/plugins/scimap") + "/static/" + file;
        img.alt = "";
        img.width = width;
        img.height = height;
        return img;
    }

    return { svg, el, mark, intelligence, names: Object.keys(PATHS) };
})();
