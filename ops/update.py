#!/usr/bin/env python3
"""Poll public GitHub main, build an immutable release, probe, switch and rollback."""
import argparse
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen
import uuid


def request(url):
    return urlopen(Request(url, headers={'User-Agent': 'OpenMPRA-deployer', 'Accept': 'application/vnd.github+json'}), timeout=45)


def extract_source(archive, destination):
    """Only regular files/directories within a single GitHub archive prefix."""
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        if not members or sum(m.size for m in members) > 250 * 1024 * 1024:
            raise ValueError('Empty or unexpectedly large source archive')
        prefix = PurePosixPath(members[0].name).parts[0]
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or '\\' in member.name or path.parts[0] != prefix:
                raise ValueError('Unsafe source archive path')
            if not (member.isdir() or member.isfile()):
                raise ValueError('Source archive contains a link or special file')
        for member in members:
            parts = PurePosixPath(member.name).parts[1:]
            if not parts:
                continue
            target = destination.joinpath(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as source, target.open('wb') as output:
                    shutil.copyfileobj(source, output)
                target.chmod(member.mode & 0o755)


def switch_link(root, release, name='current'):
    link = root / f'.{name}-{uuid.uuid4().hex}'
    link.symlink_to(release)
    os.replace(link, root / name)


def ready(port, sha, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(f'http://127.0.0.1:{port}/api/health', timeout=5) as response:
                data = json.load(response)
            if data.get('status') == 'ok' and data.get('release') == sha and data.get('studies', 0) > 0:
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError(f'Release {sha} did not become healthy on localhost:{port}')


def probe(root, release, config, env, sha):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    # The candidate index is isolated: never let two app processes write the live catalog.
    with tempfile.TemporaryDirectory(prefix='probe-', dir=root / 'work') as probe_dir:
        index = Path(probe_dir) / 'catalog.json'
        live_index = root / 'data/catalog.json'
        if live_index.exists():
            shutil.copyfile(live_index, index)
        probe_env = env | {
            'NODE_ENV': 'production', 'HOST': '127.0.0.1', 'NITRO_HOST': '127.0.0.1',
            'PORT': str(port), 'NITRO_PORT': str(port), 'OPENMPRA_RELEASE': sha,
            'NUXT_DATABASE_URL': config['database_url'], 'NUXT_CATALOG_PATH': str(index),
        }
        with (root / 'work/probe.log').open('w') as log:
            process = subprocess.Popen([str(root / 'runtime/node/bin/node'), '.output/server/index.mjs'], cwd=release, env=probe_env, stdout=log, stderr=subprocess.STDOUT)
            try:
                ready(port, sha, 300)
                for path in ['/', '/api/v1/studies?limit=1', '/api-docs']:
                    with urlopen(f'http://127.0.0.1:{port}{path}', timeout=30) as response:
                        if response.status != 200:
                            raise RuntimeError(f'Candidate failed route check: {path}')
                        response.read()
                if not live_index.exists():
                    temporary = root / 'data/catalog.bootstrap.json'
                    shutil.copyfile(index, temporary)
                    os.replace(temporary, live_index)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def deploy(root):
    config = json.loads((root / 'deploy.json').read_text())
    repository = config['repository']
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid GitHub repository')
    with request(f'https://api.github.com/repos/{repository}/commits/main') as response:
        sha = json.load(response)['sha']
    if not re.fullmatch(r'[a-f0-9]{40}', sha):
        raise ValueError('Invalid commit SHA')
    previous = (root / 'current').resolve() if (root / 'current').is_symlink() else None
    if previous and (previous / '.release-sha').read_text().strip() == sha:
        print(f'Already running main at {sha}', flush=True)
        return
    failed = root / 'work/last-failure.json'
    if failed.exists():
        failure = json.loads(failed.read_text())
        if failure['sha'] == sha and time.time() - failure['time'] < 900:
            print(f'Cooling down after failed build of {sha}; will retry in 15 minutes', flush=True)
            return
    env = os.environ.copy()
    env['PATH'] = f'{root}/runtime/node/bin:/usr/local/bin:/usr/bin:/bin'
    env['npm_config_cache'] = str(root / 'npm-cache')
    release = root / 'releases' / sha
    try:
        if not release.exists():
            with tempfile.TemporaryDirectory(prefix=f'build-{sha[:8]}-', dir=root / 'work') as stage:
                archive = Path(stage) / 'source.tar.gz'
                print(f'Downloading main commit {sha}', flush=True)
                with request(f'https://codeload.github.com/{repository}/tar.gz/{sha}') as response, archive.open('wb') as output:
                    total = 0
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > 50 * 1024 * 1024:
                            raise ValueError('Source archive exceeds 50 MiB')
                        output.write(chunk)
                source = Path(stage) / 'source'
                source.mkdir()
                extract_source(archive, source)
                for command in [['npm', 'ci', '--no-audit', '--no-fund'], ['npm', 'test'], ['npm', 'run', 'typecheck'], ['npm', 'run', 'build'], ['python3', '-m', 'unittest', 'discover', '-s', 'ops/tests']]:
                    print('Running ' + ' '.join(command), flush=True)
                    subprocess.run(command, cwd=source, env=env, check=True, timeout=900)
                (source / '.release-sha').write_text(sha + '\n')
                # Nitro output is standalone; keep releases small while retaining all source files.
                shutil.rmtree(source / 'node_modules')
                if (source / '.nuxt').exists():
                    shutil.rmtree(source / '.nuxt')
                os.rename(source, release)
        probe(root, release, config, env, sha)
        switch_link(root, release)
        try:
            subprocess.run(['systemctl', '--user', 'restart', 'openmpra-web.service'], check=True, timeout=60)
            ready(config['port'], sha)
        except Exception:
            if previous:
                print('New release failed after activation; restoring previous release', flush=True)
                switch_link(root, previous)
                subprocess.run(['systemctl', '--user', 'restart', 'openmpra-web.service'], check=True, timeout=60)
                ready(config['port'], (previous / '.release-sha').read_text().strip())
            else:
                subprocess.run(['systemctl', '--user', 'stop', 'openmpra-web.service'], check=True, timeout=60)
                (root / 'current').unlink(missing_ok=True)
            raise
        if previous:
            switch_link(root, previous, 'previous')
        failed.unlink(missing_ok=True)
        print(f'Deployed {sha} on 127.0.0.1:{config["port"]}', flush=True)
    except Exception:
        failed.write_text(json.dumps({'sha': sha, 'time': time.time()}))
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    for directory in ['data', 'work', 'releases', 'npm-cache']:
        (root / directory).mkdir(exist_ok=True)
    with (root / 'work/update.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Another update is already running', flush=True)
            return
        deploy(root)


if __name__ == '__main__':
    main()
