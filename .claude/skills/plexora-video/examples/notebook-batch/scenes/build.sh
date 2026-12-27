#!/bin/bash
# scenes.html from its parts
cd "$(dirname "$0")" && cat _head.html _intro.js _halves.js _strength.js _design.js _claim.js _end.html > scenes.html
