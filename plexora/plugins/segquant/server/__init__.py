"""Server half of Segment & Quantify.

`runtime` finds the Python that runs SCIMAP Pro's sm.im and keeps one preview
worker alive; `jobs` runs a whole image in its own process; `project` reads
what the run needs from the project record (image path, pixel size, channel
names, where the outputs go); `outlines` draws a preview's labels as a PNG;
`routes` is the Flask surface. Nothing here imports torch or SCIMAP Pro:
those live in the worker's interpreter (`../worker.py`).
"""
