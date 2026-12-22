"""Scene assets for the Quality Control video, from the filmed data.

    python make_assets.py <work>/src <out dir> <logo.svg>

Writes into <out>:
  tissue.jpg  Sample_01 (Orion CRC crop C39) at 1400 px: Hoechst in the takes' blue at
              their window (ui.js HOECHST), as the viewer draws it
  logo.svg    copied
"""
import shutil
import sys
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

src, out, logo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
img = tifffile.imread(src / "Sample_01" / "Sample_01.ome.tif")
colour, (lo, hi) = (0x3A, 0x6F, 0xD8), (3800, 16000)      # ui.js HOECHST
v = np.clip((img[0].astype(np.float32) - lo) / (hi - lo), 0, 1)
rgb = v[..., None] * (np.array(colour, np.float32) / 255)
Image.fromarray((rgb * 255).astype(np.uint8)).resize((1400, 1400), Image.LANCZOS).save(out / "tissue.jpg", quality=92)
shutil.copy(logo, out / "logo.svg")
print("assets ->", out, img.shape)
