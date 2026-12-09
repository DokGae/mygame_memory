"""Updater presentation. Network and filesystem work run outside the GUI thread."""
from datetime import datetime
import json
import math
import os
from pathlib import Path
import threading
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow,
                            QProgressBar, QPushButton, QVBoxLayout, QWidget)
from . import core

_fonts_loaded=False

def configure_fonts():
    global _fonts_loaded
    if _fonts_loaded:return
    for name in ('malgun.ttf','malgunbd.ttf'):
        path=Path(os.environ.get('SystemRoot','C:/Windows'))/'Fonts'/name
        if path.is_file():QFontDatabase.addApplicationFont(str(path))
    _fonts_loaded=True


STAGES = [('check','버전 확인'),('download','다운로드'),('verify','파일 검사'),('apply','적용')]


def size_text(value):
    value=max(0,value or 0)
    return f'{value/1024/1024:.1f} MB' if value>=1024*1024 else f'{value/1024:.0f} KB'


def date_text(metadata):
    stamp=(metadata or {}).get('timestamp')
    if not stamp:return '배포 날짜 확인 불가'
    try:
        local=datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone()
        return local.strftime('%Y.%m.%d  %H:%M')
    except (ValueError,TypeError):return '배포 날짜 확인 불가'


class Worker(QThread):
    result=pyqtSignal(object)
    failed=pyqtSignal(str)
    progressReady=pyqtSignal(object)

    def __init__(self,directory,trust,*,release=None,checking=False,parent=None):
        super().__init__(parent);self.directory=directory;self.trust=trust
        self.release=release;self.checking=checking;self.cancel=threading.Event()

    def run(self):
        try:
            if self.checking:
                release=core.latest(self.trust)
                self.progressReady.emit({'stage':'check','percent':None,'detail':'최신 업데이트 날짜를 확인합니다.'})
                metadata=core.release_date(release)
                self.result.emit({'status':'checked','release':release,'date':metadata})
            else:
                result=core.update(self.directory,self.trust,cancel=self.cancel,release=self.release,events=self.progressReady.emit)
                self.result.emit(result)
        except InterruptedError:self.result.emit({'status':'cancelled'})
        except Exception as error:self.failed.emit(str(error))


class UpdaterWindow(QMainWindow):
    def __init__(self,directory,trust,*,auto=False,check_on_start=True):
        super().__init__();self.directory=Path(directory);self.trust=trust;self.auto=auto
        self.release=None;self.date=None;self.busy=False;self.active=None;self.workers=set();self.closing=False
        self.setWindowTitle('공용 메모리 업데이트');self.resize(760,650);self.setMinimumSize(690,620)
        configure_fonts()
        self.setFont(QFont('Malgun Gothic',10))
        self.setStyleSheet("""
            QMainWindow { background:#f3f6fa; }
            QLabel { color:#17243c; background:transparent; }
            QLabel#eyebrow { color:#64748b; font-size:11px; font-weight:600; letter-spacing:2px; }
            QLabel#title { font-size:25px; font-weight:700; }
            QLabel#muted { color:#738095; font-size:12px; }
            QLabel#subtitle { color:#64748b; font-size:13px; }
            QLabel#version { font-size:22px; font-weight:700; }
            QLabel#status { font-size:18px; font-weight:700; }
            QLabel#percent { font-size:35px; font-weight:700; color:#0c857b; }
            QLabel#badge { color:#087a6f; background:#e2f5ef; border-radius:11px; padding:4px 11px; font-size:11px; }
            QFrame#card { background:white; border:1px solid #e0e7f0; border-radius:16px; }
            QFrame#latestCard { background:#eef8f5; border:1px solid #cbe9df; border-radius:14px; }
            QFrame#versionCard { background:white; border:1px solid #e0e7f0; border-radius:14px; }
            QProgressBar { border:0; border-radius:6px; background:#e9eef4; height:12px; }
            QProgressBar::chunk { border-radius:6px; background:#16a394; }
            QPushButton { border:1px solid #d9e1ec; background:white; color:#334155; border-radius:9px; padding:10px 19px; }
            QPushButton:hover { background:#eaf0f6; }
            QPushButton:disabled { color:#a2afbe; background:#edf1f5; border-color:#e1e7ee; }
            QPushButton#primary { background:#172c49; border:1px solid #172c49; color:white; font-weight:600; }
            QPushButton#primary:hover { background:#244365; }
            QPushButton#primary:disabled { background:#b3becb; border-color:#b3becb; color:#f8fafc; }
            QPushButton#refresh { border:0; background:transparent; color:#557086; padding:4px; font-size:12px; }
        """)
        central=QWidget();self.setCentralWidget(central);layout=QVBoxLayout(central);layout.setContentsMargins(30,25,30,22);layout.setSpacing(18)
        header=QHBoxLayout();mark=QLabel('M');mark.setAlignment(Qt.AlignmentFlag.AlignCenter);mark.setFixedSize(48,48)
        mark.setStyleSheet('background:#172c49;color:white;font-size:24px;font-weight:700;border-radius:13px;');header.addWidget(mark)
        titles=QVBoxLayout();titles.setSpacing(2);titles.addWidget(self.label('MYGAME  /  MEMORY','eyebrow'));titles.addWidget(self.label('메모리 업데이트','title'));header.addLayout(titles);header.addStretch();self.badge=self.label('안전한 업데이트','badge');header.addWidget(self.badge);layout.addLayout(header)
        layout.addWidget(self.label('같은 공용 메모리로, 사용 중인 프로그램을 최신 상태로 유지하세요.','subtitle'))
        versions=QHBoxLayout();versions.setSpacing(14)
        current_box=QFrame();current_box.setObjectName('versionCard');current=QVBoxLayout(current_box);current.setContentsMargins(19,15,19,15);current.setSpacing(8)
        current.addWidget(self.label('현재 설치 버전','muted'));self.current=self.label(core.installed(self.directory) or '설치되지 않음','version');current.addWidget(self.current)
        self.current_note=self.label('이 PC의 공용 메모리','muted');current.addWidget(self.current_note)
        latest_box=QFrame();latest_box.setObjectName('latestCard');latest=QVBoxLayout(latest_box);latest.setContentsMargins(19,15,19,15);latest.setSpacing(8)
        latest.addWidget(self.label('최신 배포 버전','muted'));self.latest=self.label('확인 중','version');latest.addWidget(self.latest)
        self.date_label=self.label('최신 업데이트 날짜 확인 중','muted');latest.addWidget(self.date_label)
        versions.addWidget(current_box);versions.addWidget(latest_box);layout.addLayout(versions)
        card=QFrame();card.setObjectName('card');content=QVBoxLayout(card);content.setContentsMargins(22,20,22,21);content.setSpacing(12)
        status_line=QHBoxLayout();self.status=self.label('최신 버전을 확인합니다','status');status_line.addWidget(self.status);status_line.addStretch();self.percent=self.label('…','percent');status_line.addWidget(self.percent);content.addLayout(status_line)
        self.detail=self.label('배포 정보와 설치된 메모리를 확인하고 있습니다.','subtitle');self.detail.setWordWrap(True);self.detail.setMinimumHeight(36);content.addWidget(self.detail)
        self.bar=QProgressBar();self.bar.setTextVisible(False);self.bar.setRange(0,0);self.bar.setFixedHeight(12);content.addWidget(self.bar)
        metrics=QHBoxLayout();self.transfer=self.label('서명된 최신 배포를 조회합니다','muted');self.eta=self.label('','muted');metrics.addWidget(self.transfer);metrics.addStretch();metrics.addWidget(self.eta);content.addLayout(metrics)
        stages=QHBoxLayout();stages.setSpacing(6);self.step_labels=[]
        for index,(_,name) in enumerate(STAGES):
            if index:line=QFrame();line.setFrameShape(QFrame.Shape.HLine);line.setStyleSheet('color:#e1e8f0;');stages.addWidget(line,1)
            label=self.label(f'{index+1}  {name}','muted');self.step_labels.append(label);stages.addWidget(label)
        content.addSpacing(9);content.addLayout(stages);layout.addWidget(card)
        footer=QVBoxLayout();footer.setSpacing(5);folder=self.label('업데이트 대상  '+str(self.directory),'muted');folder.setWordWrap(True);folder.setToolTip(str(self.directory));footer.addWidget(folder)
        footer.addWidget(self.label('설정·경로·라이선스는 유지되며, 이전 메모리는 복구용으로 보관합니다.','muted'));layout.addLayout(footer)
        layout.addStretch(1);buttons=QHBoxLayout();self.refresh=QPushButton('다시 확인');self.refresh.setObjectName('refresh');self.refresh.clicked.connect(self.check);buttons.addWidget(self.refresh);buttons.addStretch()
        self.close_button=QPushButton('닫기');self.close_button.clicked.connect(self.close);buttons.addWidget(self.close_button)
        self.primary=QPushButton('확인 중…');self.primary.setObjectName('primary');self.primary.setMinimumWidth(160);self.primary.clicked.connect(self.begin);buttons.addWidget(self.primary);layout.addLayout(buttons)
        self.primary.setEnabled(False);self.refresh.setEnabled(False)
        if check_on_start:QTimer.singleShot(0,self.check)

    @staticmethod
    def label(text,style):
        label=QLabel(text);label.setObjectName(style);return label

    def launch(self,checking):
        if self.busy:return
        self.busy=True;self.primary.setEnabled(False);self.refresh.setEnabled(False)
        self.close_button.setText('취소하고 닫기');self.closing=False
        worker=Worker(self.directory,self.trust,release=self.release,checking=checking,parent=self)
        self.active=worker;self.workers.add(worker)
        worker.progressReady.connect(self.show_event);worker.result.connect(self.complete);worker.failed.connect(self.failed)
        worker.finished.connect(lambda:self.thread_finished(worker));worker.start()

    def thread_finished(self,worker):
        self.workers.discard(worker)
        if self.active is worker:self.active=None
        worker.deleteLater()
        if self.closing and not self.workers:self.close()

    def check(self):
        if self.busy:return
        self.show_event({'stage':'check','percent':None,'detail':'최신 배포 버전과 업데이트 날짜를 확인합니다.'})
        self.launch(True)

    def begin(self):
        if self.busy:return
        if self.release is None:self.check();return
        self.launch(False)

    def steps(self,stage):
        index=next((i for i,(key,_) in enumerate(STAGES) if key==stage),3 if stage=='waiting' else 4 if stage=='done' else 0)
        for i,label in enumerate(self.step_labels):
            finished=i<index or stage=='done';active=i==index
            prefix='완료' if finished else str(i+1)
            label.setText(prefix+'  '+STAGES[i][1]);label.setStyleSheet('color:'+('#0b8a7a' if finished or active else '#99a5b5')+';font-weight:'+('600' if finished or active else '400')+';font-size:12px;')

    def show_event(self,event):
        stage=event['stage'];amount=event.get('percent');self.steps(stage)
        self.badge.setText({'check':'확인 중','download':'다운로드 중','verify':'검사 중','apply':'적용 중','waiting':'종료 대기','done':'완료'}.get(stage,'업데이트'))
        names={'check':'최신 버전 확인 중','download':'메모리 다운로드 중','verify':'파일 검사 중','apply':'새 메모리 적용 중','waiting':'프로그램 종료 대기','done':'업데이트 완료'}
        self.status.setText(names.get(stage,'업데이트 진행 중'));self.detail.setText(event.get('detail') or {'download':'최신 메모리를 안전하게 다운로드하고 있습니다.','done':'프로그램을 다시 실행하면 새 메모리를 사용합니다.'}.get(stage,''))
        self.percent.setStyleSheet('color:#0c857b;')
        if amount is None:
            self.bar.setRange(0,0);self.percent.setText('대기' if stage=='waiting' else '…')
        else:
            self.bar.setRange(0,1000);self.bar.setValue(round(max(0,min(100,amount))*10));self.percent.setText(f'{math.floor(amount)}%')
        if stage=='download':
            self.transfer.setText(size_text(event.get('received'))+' / '+size_text(event.get('total')))
            speed=event.get('speed') or 0;eta=event.get('eta')
            remaining=(f'{math.ceil(eta)}초 남음' if eta is not None and eta<60 else f'{math.ceil(eta/60)}분 남음' if eta is not None else '남은 시간 계산 중')
            self.eta.setText((size_text(speed)+'/s  ·  ' if speed else '')+remaining)
        else:
            self.eta.setText('')
            self.transfer.setText({'check':'배포 서명과 설치 버전 확인','verify':'압축 해제 · 파일 무결성 · 호환성 확인','apply':'이전 버전 보관 · 새 파일 적용','done':'모든 검증 완료','waiting':', '.join(row['name'] for row in event.get('users',[]))}.get(stage,''))

    def available(self,release,metadata):
        self.release=release;self.date=metadata;self.latest.setText(release['version'])
        self.date_label.setText(('배포 준비일  ' if metadata.get('source')=='signed_package' else '최신 업데이트  ')+date_text(metadata))
        self.date_label.setToolTip('GitHub 실제 배포 시각' if metadata.get('source')=='github_release' else '서명된 배포 패키지의 준비 시각' if metadata.get('source')=='signed_package' else '날짜 조회 실패. 버전 확인과 메모리 업데이트는 계속 사용할 수 있습니다.')
        current=core.installed(self.directory)
        same=current==release['version'];newer=bool(current and core.version(current)>core.version(release['version']))
        self.show_event({'stage':'check','percent':100,'detail':'최신 버전의 파일을 검사하고, 손상된 경우 다시 받습니다.' if same else '설치된 버전이 서버보다 새 버전입니다. 이전 버전으로 변경하지 않습니다.' if newer else '다운로드부터 검사·적용까지 자동으로 진행합니다.'})
        self.status.setText('최신 버전을 사용 중입니다' if same else '더 새로운 버전이 설치되어 있습니다' if newer else '새 메모리를 설치할 수 있습니다')
        self.percent.setText('최신' if same else '준비');self.bar.setRange(0,1000);self.bar.setValue(1000 if same else 0)
        self.transfer.setText('다운로드 크기  '+size_text(release['archive']['size']))
        self.primary.setText('파일 검사 및 복구' if same else '설치 버전 확인' if newer else '업데이트 시작')
        self.badge.setText('최신 버전' if same else '업데이트 준비')

    def complete(self,result):
        self.busy=False;self.primary.setEnabled(True);self.refresh.setEnabled(True);self.close_button.setText('닫기')
        status=result['status']
        if status=='checked':
            self.available(result['release'],result['date'])
            if self.auto and not self.closing:self.auto=False;QTimer.singleShot(0,self.begin)
        elif status=='cancelled':
            self.status.setText('업데이트를 취소했습니다');self.detail.setText('기존 메모리는 그대로 유지됩니다.');self.bar.setRange(0,1000);self.percent.setText('취소')
        else:
            self.current.setText(core.installed(self.directory) or result.get('version','미설치'))
            self.show_event({'stage':'done','percent':100})
            self.status.setText('업데이트가 완료되었습니다' if status=='updated' else '이미 최신 버전입니다' if status=='up_to_date' else '설치된 버전을 유지합니다')
            self.badge.setText('적용 완료' if status=='updated' else '현재 버전 유지' if status=='newer_local' else '검사 완료');self.primary.setText('다시 검사')
            self.current_note.setText('이 PC의 공용 메모리' if status=='newer_local' else '현재 파일 검사 완료')
            if status!='updated':
                checked={'check','verify'} if status=='up_to_date' else {'check'}
                for label,(key,name) in zip(self.step_labels,STAGES):
                    label.setText(('완료' if key in checked else '—')+'  '+name)
                    label.setStyleSheet('color:'+('#0b8a7a' if key in checked else '#99a5b5')+';font-size:12px;')
                self.detail.setText('설치된 파일이 정상입니다. 다운로드하거나 교체할 파일이 없습니다.' if status=='up_to_date' else '서버보다 새로운 버전이 설치되어 있어 변경하지 않았습니다.')
                self.transfer.setText('파일 무결성 검사 완료' if status=='up_to_date' else '이전 버전으로 변경하지 않음')
        if self.closing and not self.workers:self.close()

    def failed(self,message):
        self.busy=False;self.auto=False;self.primary.setEnabled(True);self.refresh.setEnabled(True);self.close_button.setText('닫기')
        self.status.setText('업데이트를 완료하지 못했습니다');self.detail.setText(message)
        self.bar.setRange(0,1000);self.percent.setText('!');self.percent.setStyleSheet('color:#bd4747;')
        self.transfer.setText('파일을 적용하지 못한 경우 이전 버전을 복구합니다.');self.eta.setText('');self.badge.setText('확인 필요');self.primary.setText('다시 시도')
        if self.release is None:self.latest.setText('확인 실패');self.date_label.setText('최신 업데이트 날짜 확인 불가')

    def closeEvent(self,event):
        if any(worker.isRunning() for worker in self.workers):
            self.closing=True
            if self.active:self.active.cancel.set()
            self.detail.setText('진행 중인 작업을 정리한 뒤 닫습니다. 파일 적용 중에는 완료될 때까지 기다려 주세요.')
            self.primary.setEnabled(False);self.refresh.setEnabled(False);event.ignore();return
        event.accept()

    def state(self):
        return {'current':self.current.text(),'latest':self.latest.text(),'release_date':self.date_label.text(),
                'status':self.status.text(),'detail':self.detail.text(),'progress':self.bar.value()/10,
                'percent_label':self.percent.text(),'transfer':self.transfer.text(),'timing':self.eta.text()}
