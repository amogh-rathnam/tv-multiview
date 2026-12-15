#!/usr/bin/env python3
"""Fetch and verify the project-local build tools; does not change system installations."""
import hashlib
import os
from pathlib import Path
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent / 'tools'
PACKAGES = [
    ('build-tools.zip', 'https://dl.google.com/android/repository/build-tools_r35_macosx.zip', 'sha1', '93ab8ce91230e067b5add4bfa79919c52b27f072'),
    ('platform.zip', 'https://dl.google.com/android/repository/platform-34-ext12_r01.zip', 'sha1', 'ba80ccbcc29b29f25ac926a08c0b2777f0bce842'),
    ('jdk.tar.gz', 'https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13%2B9/OpenJDK21U-jdk_aarch64_mac_hotspot_21.0.13_9.tar.gz', 'sha256', 'bf036b35b071bfb2f54f2c0af8ee8d88afa95ee6eb3dce02c0f94cfc2524d04a'),
]

def main():
    ROOT.mkdir(exist_ok=True)
    for name, url, algorithm, expected in PACKAGES:
        archive = ROOT / name
        if not archive.exists():
            print('Downloading', name, flush=True)
            with urllib.request.urlopen(url, timeout=60) as source, archive.open('wb') as dest:
                while chunk := source.read(1024 * 1024):
                    dest.write(chunk)
        if hashlib.new(algorithm, archive.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f'Checksum mismatch: {archive}. Remove it and retry.')
        print('Verified', name, flush=True)
        if name.endswith('.zip'):
            with zipfile.ZipFile(archive) as files:
                # Only extract into this tool directory.
                for item in files.infolist():
                    if not (ROOT / item.filename).resolve().is_relative_to(ROOT.resolve()):
                        raise RuntimeError('Unsafe archive path')
                files.extractall(ROOT)
                for item in files.infolist():
                    mode = item.external_attr >> 16
                    if mode:
                        os.chmod(ROOT / item.filename, mode)
        else:
            with tarfile.open(archive) as files:
                files.extractall(ROOT, filter='data')
    print('Ready. Run: bash build.sh')

if __name__ == '__main__':
    main()
