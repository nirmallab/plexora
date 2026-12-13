// Cell polarization's mean-direction field, binned off the page (scimapPolar.js `binner`).
//
// A classic Worker started beside scimapPolar.js with that file's query (its version), so the binning it runs is
// the page's own `ScimapPolar.bin`, never a copy. The page sends the sources once (`load`), then asks for one level
// at a time (`bin`); each answer hands its buffers over.
/* global importScripts, self */
importScripts("scimapPolar.js" + self.location.search);
self.ScimapPolar.serve(self);
