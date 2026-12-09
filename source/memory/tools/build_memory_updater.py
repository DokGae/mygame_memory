from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2]


def main():
    args=[sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed',
          '--name','MemoryUpdater','--distpath',str(ROOT/'dist'),'--workpath',str(ROOT/'build/memory-updater/work'),
          '--specpath',str(ROOT/'build/memory-updater'),'--paths',str(ROOT),
          '--add-data',str(ROOT/'memory/updater/trust.json')+';memory/updater',
          '--exclude-module','tkinter','--exclude-module','numpy',str(ROOT/'memory/updater/app.py')]
    (ROOT/'build/memory-updater').mkdir(parents=True,exist_ok=True)
    with (ROOT/'build/memory-updater/build.log').open('w',encoding='utf-8') as log:
        subprocess.run(args,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    print(ROOT/'dist/MemoryUpdater.exe')


if __name__=="__main__":main()
