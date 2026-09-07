#!/usr/bin/env python3
"""Exec the standalone Nuxt server with a fixed loopback binding."""
import argparse
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True, type=Path)
args = parser.parse_args()
root = args.root.resolve()
config = json.loads((root / 'deploy.json').read_text())
release = (root / 'current').resolve(strict=True)
env = os.environ.copy()
env.update({
    'NODE_ENV': 'production', 'HOST': '127.0.0.1', 'NITRO_HOST': '127.0.0.1',
    'PORT': str(config['port']), 'NITRO_PORT': str(config['port']),
    'NUXT_DATABASE_URL': config['database_url'],
    'NUXT_CATALOG_PATH': str(root / 'data/catalog.json'),
    'NUXT_CATALOG_REFRESH_SECONDS': str(config.get('catalog_refresh_seconds', 900)),
    'OPENMPRA_RELEASE': (release / '.release-sha').read_text().strip(),
})
node = root / 'runtime/node/bin/node'
os.chdir(release)
os.execve(node, [str(node), str(release / '.output/server/index.mjs')], env)
