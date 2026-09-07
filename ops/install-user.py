"""Install OpenMPRA without sudo or changes to the system Node runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tarfile
import urllib.request

NODE = 'node-v24.20.0-linux-x64'
SHA256 = '2f2c0da162318f0de47665410c7c8c2ed3d36c8f3105de4bbc61176c70a7cbf2'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--database-url', required=True)
    args = parser.parse_args()
    if os.uname().machine != 'x86_64':
        raise SystemExit('This installer currently supports Linux x86_64 only.')
    root = Path.home() / 'openmpra/OpenMPRA'
    root.mkdir(parents=True, exist_ok=True)
    if (root / 'deploy.json').exists():
        raise SystemExit('Deployment configuration already exists; use the updater instead.')
    runtime = root / 'runtime'
    runtime.mkdir(exist_ok=True)
    archive = runtime / (NODE + '.tar.xz')
    print('Downloading private Node runtime', flush=True)
    urllib.request.urlretrieve(f'https://nodejs.org/dist/v24.20.0/{NODE}.tar.xz', archive)
    if hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest() != SHA256:
        raise SystemExit('Node archive checksum mismatch')
    with tarfile.open(archive) as bundle:
        bundle.extractall(runtime, filter='data')
    (runtime / 'node').symlink_to(runtime / NODE, target_is_directory=True)
    archive.unlink()
    while True:
        port = 10000 + secrets.randbelow(50000)
        with socket.socket() as listener:
            try:
                listener.bind(('127.0.0.1', port))
                break
            except OSError:
                continue
    config = {'repository': 'jsomeara/OpenMPRA', 'port': port,
              'database_url': args.database_url, 'catalog_refresh_seconds': 900}
    (root / 'deploy.json').write_text(json.dumps(config, indent=2) + '\n')
    (root / 'deploy.json').chmod(0o600)
    units = Path.home() / '.config/systemd/user'
    units.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent
    for name in ['openmpra-web.service', 'openmpra-web-update.service', 'openmpra-web-update.timer']:
        if (units / name).exists():
            raise SystemExit(f'Refusing to overwrite existing service unit: {units / name}')
        shutil.copy2(source / name, units / name)
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
    subprocess.run(['python3', str(source / 'update.py'), '--root', str(root)], check=True)
    subprocess.run(['systemctl', '--user', 'enable', '--now', 'openmpra-web.service', 'openmpra-web-update.timer'], check=True)
    print(f'OpenMPRA is running at http://127.0.0.1:{port}', flush=True)


if __name__ == '__main__':
    main()
