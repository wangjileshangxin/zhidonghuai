"""Safe multi-file selection in the already verified Windows Open dialog.

Navigate its actual address Edit to the batch directory, independently read
the current folder after navigation, then enter short quoted basenames.
Never use the dialog's Open button to navigate, nor paste via global clipboard.
"""
import hashlib, time
from pathlib import Path
from image_stage import require

def plan(paths):
    paths=tuple(Path(p) for p in paths)
    require(2<=len(paths)<=200 and all(p.is_absolute() for p in paths),'批量添加文件路径无效。')
    directory=paths[0].parent
    require(directory.is_dir() and all(p.parent==directory and p.is_file() for p in paths),'精修图不在同一个完整归档目录。')
    names=[p.name for p in paths]
    require(len(set(names))==len(names) and all(n and not any(c in n for c in ('"', '\r','\n','\\','/')) for n in names),'批量文件名不唯一或无效。')
    return directory,' '.join('"'+n+'"' for n in names)

def address_edit(nodes):
    candidates=[n for n in nodes if n.get('class')=='Edit' and n.get('id')==41477 and n.get('address_parent') is True
                and n.get('visible') and n.get('enabled') and not n.get('filename_parent')]
    require(len(candidates)<=1,'打开窗口存在多个地址栏，未操作。')
    return candidates[0] if candidates else None

def same_folder(value,directory):
    try:
        p=Path(value)
        return p.is_absolute() and p.resolve(strict=True)==directory.resolve(strict=True)
    except (OSError,ValueError,TypeError):return False

def measurement(expected,observed):
    # Report readback length and digest without recording arbitrary user text.
    return {'expected_length':len(expected),'observed_length':len(observed),
            'exact_match':observed==expected,
            'observed_sha256':hashlib.sha256(observed.encode('utf-8',errors='replace')).hexdigest()}

class BatchDialog:
    def __init__(self,guard,nodes,focus,activate_address,write,read,enter,focus_filename,publish,*,clock=time.monotonic,sleep=time.sleep):
        self.guard=guard;self.nodes=nodes;self.focus=focus;self.activate_address=activate_address
        self.write=write;self.read=read;self.enter=enter;self.focus_filename=focus_filename
        self.publish=publish;self.clock=clock;self.sleep=sleep
    def address(self):
        self.guard();self.activate_address();deadline=self.clock()+5
        while self.clock()<deadline:
            self.guard();n=address_edit(self.nodes())
            if n and self.focus()==n['hwnd']:return n['hwnd']
            self.sleep(.15)
        require(False,'未识别并聚焦打开窗口的真实地址栏。')
    def focused_address(self,h):
        self.guard();n=address_edit(self.nodes())
        require(n and n['hwnd']==h and self.focus()==h,'打开窗口地址栏焦点或身份变化。')
    def verify_folder(self,directory):
        h=self.address();self.focused_address(h)
        actual=self.read(h);self.focused_address(h)
        match=same_folder(actual,directory)
        self.publish({'folder_verified':match,'folder_readback_length':len(actual)})
        require(match,'打开窗口当前目录与本批归档目录不符。')
    def navigate(self,directory):
        h=self.address();self.focused_address(h)
        if not same_folder(self.read(h),directory):
            text=str(directory);self.write(h,text);self.focused_address(h)
            actual=self.read(h);self.publish({'address_input':measurement(text,actual)})
            require(actual==text,'归档目录地址填写未完整核实。')
            # Enter only while the genuine address Edit, not filename or Open, has focus.
            self.focused_address(h);self.enter()
            deadline=self.clock()+15;closed=False
            while self.clock()<deadline:
                self.guard()
                if address_edit(self.nodes()) is None:
                    closed=True;break
                self.sleep(.2)
            require(closed,'目录导航未返回地址面包屑状态，未点击打开。')
            self.publish({'folder_navigation_dispatched':True})
        # Read the actual current folder independently, not the just typed value.
        self.verify_folder(directory)
    def fill(self,paths,filename):
        directory,text=plan(paths);self.publish({'filename_strategy':'verified_folder_short_basenames','filename_count':len(paths),'filename_expected_length':len(text)})
        self.navigate(directory)
        self.guard();self.focus_filename(filename);self.guard()
        require(self.focus()==filename,'文件名输入框未取得焦点。')
        had_text=bool(self.read(filename).strip())
        self.write(filename,text);self.guard()
        actual=self.read(filename);self.publish({'filename_readback':measurement(text,actual)})
        require(actual==text,'短文件名列表未完整核实。')
        return directory,text,had_text
    def final_check(self,directory,text,filename):
        self.verify_folder(directory);self.guard();self.focus_filename(filename);self.guard()
        require(self.focus()==filename and self.read(filename)==text,'打开前文件名列表再次变化。')
        self.publish({'folder_and_names_rechecked':True})
