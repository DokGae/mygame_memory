"""Build only the replaceable memory folder, keeping the deployed EXE intact."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app_version import VERSION
from memory.tools.package_memory import package


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-dir', type=Path, default=ROOT/'dist/memory')
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if not output.is_relative_to(ROOT) or output == ROOT:
        parser.error('출력은 프로젝트 안의 별도 memory 폴더로 지정하세요.')
    subprocess.run([sys.executable, str(ROOT/'memory/tools/update_memory_source_index.py')], check=True)
    subprocess.run(['cargo', 'build', '--release', '--manifest-path', str(ROOT/'engine/Cargo.toml')], check=True)
    subprocess.run(['cargo', 'build', '--release', '--manifest-path', str(ROOT/'engine/cube_tpm/Cargo.toml')], check=True)
    package(ROOT/'engine/target/release/_monitor_engine.dll', output, program_version=VERSION, cube_native=ROOT/'engine/cube_tpm/target/release/_cube_tpm.dll')
    print('메모리 폴더 준비 완료:', output)
    print('모니터를 종료한 뒤 memory 폴더 전체를 전달하세요. EXE 변경이나 서버 게시는 실행하지 않았습니다.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
