#!/bin/sh
# Run all tests. They need Python 3.9 or later and Node.js 20 or later, and no packages.
cd "$(dirname "$0")" || exit 1
python3 -m unittest && node --test model.test.js panel.test.js setup.test.js
