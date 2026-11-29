#!/usr/bin/env bash
# Rebuild site/app.js and stamp index.html with content hashes (cache-busting for returning visitors).
set -euo pipefail
cd "$(dirname "$0")"
[[ -d node_modules ]] || npm install --no-audit --no-fund
npx esbuild src/app.js --bundle --minify --format=iife --target=es2020 --outfile=app.js
JS=$(sha1sum app.js | cut -c1-10); CSS=$(sha1sum style.css | cut -c1-10)
sed -i.bak -E "s#site/app\.js(\?v=[0-9a-f]+)?#site/app.js?v=${JS}#; s#site/style\.css(\?v=[0-9a-f]+)?#site/style.css?v=${CSS}#" ../index.html
rm -f ../index.html.bak
echo "built app.js (v=${JS}), style.css (v=${CSS})"
