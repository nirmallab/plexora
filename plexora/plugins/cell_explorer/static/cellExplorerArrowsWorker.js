// Cell Explorer's arrow squares, binned off the page (cellExplorerAnnotationLayers.js `binner`).
//
// A classic Worker started beside cellExplorerAnnotationLayers.js with that file's query (its version), so the
// binning it runs is the page's own `binArrows`, never a copy. The page sends the points once (`load`), then asks
// for one level at a time (`bin`); each answer hands its buffer over.
/* global importScripts, self, CellExplorerAnnotationLayers */
importScripts("cellExplorerAnnotationLayers.js" + self.location.search);
CellExplorerAnnotationLayers.serve(self);
