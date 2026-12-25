#!/bin/bash
# scenes.html from its parts
cd "$(dirname "$0")" && cat _head.html _intro.js _time.js _claim.js _end.html > scenes.html
