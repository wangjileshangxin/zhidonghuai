"""Offline release verification. Does not open ERP, a browser, or read/alter user settings."""
import argparse, hashlib, json, os, sys, unittest, importlib.util, io
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent

def checksum(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_files(root):
    root=Path(root)
    manifest=json.loads((root/'release_manifest.json').read_text(encoding='utf-8'))
    errors=[]
    for name,expected in manifest['files'].items():
        path=root/name
        if not path.is_file():errors.append('Missing: '+name);continue
        if checksum(path)!=expected:errors.append('Changed: '+name);continue
        if path.suffix=='.py':
            try:compile(path.read_bytes(),str(path),'exec')
            except SyntaxError as e:errors.append('Syntax error: '+name+' '+str(e))
    return manifest,errors

def main():
    p=argparse.ArgumentParser();p.add_argument('--full',action='store_true');a=p.parse_args()
    info={'checked_at':datetime.now(timezone.utc).isoformat(),'mode':'full' if a.full else 'quick','status':'failed'}
    errors=[];code=1
    try:
        m,errors=verify_files(ROOT);info.update(version=m['version'],verified_file_count=len(m['files'])-len(errors))
        if not errors and 'task04b86.py' in m['files']:
            try:
                from task04b86 import verify
                info['browser_engine_sha256']=verify(ROOT)
            except Exception as e:errors.append('Browser engine contract: '+str(e))
        if os.name=='nt':
            for mod in ('win32gui','win32clipboard','win32process','pywinauto','psutil','PIL','numpy','cv2','rapidocr_onnxruntime'):
                if importlib.util.find_spec(mod) is None:errors.append('Missing dependency: '+mod)
        if not errors and a.full:
            suite=unittest.defaultTestLoader.discover(str(ROOT),pattern='test_*.py')
            stream=io.StringIO()
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
            log=stream.getvalue(); print(log, file=sys.stderr,end='')
            (ROOT/'data').mkdir(exist_ok=True)
            (ROOT/'data'/'release_full_check.log').write_text(log,encoding='utf-8')
            info['failure_details']=[{'test':str(test),'traceback':trace} for test,trace in result.failures+result.errors]
            info.update(tests_run=result.testsRun,failures=len(result.failures),test_errors=len(result.errors),skipped=len(result.skipped))
            if not result.wasSuccessful():errors.append('Offline regression tests failed.')
        if not errors:info['status']='passed';code=0
    except Exception as e:errors.append(str(e))
    info['errors']=errors
    try:
        from core import write_json
        write_json(ROOT/'data'/('release_full_check.json' if a.full else 'release_check_result.json'),info)
    except Exception as e:errors.append('Cannot save report: '+str(e));code=1
    for err in errors:print(err)
    print('Release check:',info['status'])
    return code

if __name__=='__main__':sys.exit(main())
