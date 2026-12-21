"""unname_channels.py <image.ome.tif> <names.csv>

Takes the channel names out of a copied image's OME-XML, in place, so the
viewer shows "Channel 1, Channel 2, ..." (the case the tour's channel-names
step is about), and writes the names it removed to <names.csv>, one per line,
in channel order: the file the video then uploads. Only the copy under
<work>/src is touched."""
import re
import sys

import tifffile

img, out = sys.argv[1], sys.argv[2]
xml = tifffile.tiffcomment(img)
names = re.findall(r'<Channel [^>]*?\sName="([^"]*)"', xml)
if not names:
    sys.exit(f"no channel names in {img}")
xml = re.sub(r'(<Channel [^>]*?)\sName="[^"]*"', r"\1", xml)
tifffile.tiffcomment(img, xml.encode())
open(out, "w").write("\n".join(names) + "\n")
print(f"removed {len(names)} channel names from {img}; wrote {out}")
