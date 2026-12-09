"""Host-side launch only. The updater owns downloads and directory replacement."""
from pathlib import Path
import os
import subprocess
import sys


def launch(directory=None):
    directory = Path(directory or Path(sys.executable).resolve().parent).resolve()
    updater = directory/'MemoryUpdater.exe'
    if not updater.is_file():
        raise RuntimeError('MemoryUpdater.exe를 실행파일 옆에 함께 넣어 주세요.')
    return subprocess.Popen([str(updater), '--directory', str(directory), '--auto'], cwd=directory,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
