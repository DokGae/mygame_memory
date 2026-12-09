"""Standalone updater; also supports a read-only check report for deployment verification."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
if not getattr(sys,'frozen',False):sys.path.insert(0,str(ROOT))
from memory.updater import core


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--directory',type=Path)
    parser.add_argument('--auto',action='store_true')
    parser.add_argument('--check-only',action='store_true')
    parser.add_argument('--report',type=Path)
    parser.add_argument('--smoke-report',type=Path)
    args=parser.parse_args()
    directory=(args.directory or (Path(sys.executable).parent if getattr(sys,'frozen',False) else ROOT/'dist')).resolve()
    resource=Path(getattr(sys,'_MEIPASS',ROOT))
    trust=json.loads((resource/'memory/updater/trust.json').read_text(encoding='utf-8'))
    if args.check_only:
        try:
            release=core.latest(trust)
            result={'ok':True,'latest':release['version'],'current':core.installed(directory),'repository':core.REPOSITORY,'signature_verified':True,'release_date':core.release_date(release)}
        except Exception as error:result={'ok':False,'error':str(error)}
        if args.report:args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        else:print(json.dumps(result,ensure_ascii=False))
        return 0 if result['ok'] else 1
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QTimer
    from memory.updater.window import UpdaterWindow
    app=QApplication(sys.argv[:1])
    window=UpdaterWindow(directory,trust,auto=args.auto)
    window.show()
    if args.smoke_report:
        def smoke():
            if window.busy:
                QTimer.singleShot(100,smoke);return
            args.smoke_report.write_text(json.dumps(dict(ok=window.release is not None,**window.state()),ensure_ascii=False,indent=2),encoding='utf-8')
            window.close()
        QTimer.singleShot(200,smoke)
    return app.exec()


if __name__=='__main__':raise SystemExit(main())
