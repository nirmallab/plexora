#!/bin/bash
# scenes.html from its parts
cd "$(dirname "$0")" && cat _head.html _intro.js _mean.js _pairs.js _design.js _claim.js _end.html > scenes.html
