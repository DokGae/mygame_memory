"""Commit only the current memory sources; never build or publish a Release."""
import argparse
from datetime import datetime
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[2]
REMOTE='https://github.com/DokGae/mygame_memory.git'
PREFIX='source/memory'


def git(directory,*arguments,check=True):
    return subprocess.run(['git',*arguments],cwd=directory,check=check,
                          capture_output=True,text=True,encoding='utf-8')


def source_files(root):
    root=Path(root).resolve()
    names=git(root,'ls-files','-z','--cached','--others','--exclude-standard','--','memory').stdout.split('\0')
    files={}
    for name in names:
        if not name:continue
        relative=Path(name)
        if relative.parts[:2]==('memory','release'):continue
        path=root/relative
        if not path.exists():continue # Deleted files are removed from the source mirror.
        if path.is_symlink() or not path.resolve().is_relative_to(root/'memory'):
            raise ValueError('Source path escapes memory: '+name)
        if path.suffix.lower() in {'.pem','.key','.pfx','.p12','.exe','.dll','.pyd','.pyc'} or path.name.startswith('.env'):
            raise ValueError('Private or compiled file cannot be committed: '+name)
        files[relative.relative_to('memory').as_posix()]=path
    if 'build_layouts.json' not in files or not any(name.startswith('source/') for name in files):
        raise ValueError('Original memory sources are missing.')
    return files


def synchronize(repository,files):
    repository=Path(repository).resolve()
    destination=repository/PREFIX
    if destination.is_symlink() or not destination.resolve().is_relative_to(repository):
        raise ValueError('Invalid source destination.')
    # Remove only tracked source files that were removed from the original.
    tracked=git(repository,'ls-files','-z','--',PREFIX).stdout.split('\0')
    for name in filter(None,tracked):
        relative=Path(name).relative_to(PREFIX).as_posix()
        target=repository/name
        if relative not in files and target.exists():
            if target.is_symlink() or not target.resolve().is_relative_to(destination.resolve()):
                raise ValueError('Invalid tracked source path: '+name)
            target.unlink()
    for name,source in files.items():
        target=destination/name
        if target.is_symlink() or not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Invalid source copy path: '+name)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true',help='Read-only preflight; no copy, commit or push')
    args=parser.parse_args()
    repository=(ROOT/'memory/release').resolve()
    if not (repository/'.git').is_dir():raise ValueError('Missing mygame_memory checkout: '+str(repository))
    remote=git(repository,'remote','get-url','origin').stdout.strip()
    if remote not in {REMOTE,'git@github.com:DokGae/mygame_memory.git'}:
        raise ValueError('Unexpected source publishing repository: '+remote)
    if git(repository,'branch','--show-current').stdout.strip()!='main':
        raise ValueError('The mygame_memory checkout must be on main.')
    files=source_files(ROOT)
    print('Original memory sources:',len(files))
    print('Destination: DokGae/mygame_memory / '+PREFIX)
    if args.check:
        print('Preflight passed. No build, copy, commit, push or Release publication was performed.')
        return 0
    synchronize(repository,files)
    git(repository,'add','-A','--',PREFIX)
    changed=git(repository,'diff','--cached','--quiet','--',PREFIX,check=False)
    if changed.returncode not in (0,1):changed.check_returncode()
    if changed.returncode==1:
        git(repository,'commit','--only','-m','Update memory sources '+datetime.now().strftime('%Y-%m-%d %H:%M:%S'),'--',PREFIX)
        print('Memory source commit created.')
    else:print('No source changes to commit.')
    # Also retries a previous successful commit whose push failed.
    git(repository,'-c','url.git@github.com:.insteadOf=https://github.com/',
        '-c','core.sshCommand=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes',
        'push','origin','HEAD:main')
    print('Memory sources pushed. No build or updater Release was created.')
    return 0


if __name__=='__main__':raise SystemExit(main())
