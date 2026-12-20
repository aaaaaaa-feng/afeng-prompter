#!/bin/sh
set -eu
cd "$(dirname "$0")/../app/www"
"${ESBUILD:-esbuild}" app.js --target=es2017 --format=iife --minify --outfile=reader.bundle.js
