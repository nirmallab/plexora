"""The regions of this video, placed by hand: Tumor (T) and Stroma (S) outlines in image pixels -> rois.json, the body of
the notebook's own save (POST .../regions/save). make.py [out.json]"""
import json
import pathlib
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from regions import R  # noqa: E402

SAID = {"T": ("Tumor", "#ffd92f"), "S": ("Stroma", "#22d3ee")}
create = [{"image": image, "category": SAID[k][0], "color": SAID[k][1], "name": f"{SAID[k][0]} {i + 1}",
           "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in outline] + [list(outline[0])]]}}
          for image, kinds in R.items() for k in ("T", "S") for i, outline in enumerate(kinds[k])]
pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "rois.json").write_text(json.dumps({"create": create, "run": True}))
print(len(create), "regions on", len({c["image"] for c in create}), "images")
