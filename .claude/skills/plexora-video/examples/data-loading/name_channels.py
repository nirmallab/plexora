"""name_channels.py <image.ome.tif> <markers.csv>

Writes marker names into the OME-XML <Channel> elements of a copied image,
in place, so the image opened on its own (not as a folder) shows real channel
names. Only the copy under <work>/src is touched."""
import csv
import re
import sys

import tifffile

img, markers = sys.argv[1], sys.argv[2]
names = [r["marker_name"] for r in csv.DictReader(open(markers))]
xml = tifffile.tiffcomment(img)
chans = re.findall(r"<Channel [^>]*?/?>", xml)
if len(chans) != len(names):
    sys.exit(f"{len(chans)} channels in the image, {len(names)} names in {markers}")
for tag, name in zip(chans, names):
    new = re.sub(r'\sName="[^"]*"', "", tag).replace("<Channel ", f'<Channel Name="{name}" ', 1)
    xml = xml.replace(tag, new, 1)
tifffile.tiffcomment(img, xml.encode())
print(f"named {len(names)} channels in {img}")
