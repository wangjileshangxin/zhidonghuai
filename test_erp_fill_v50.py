"""Regression: actual anonymized character-counter crops and safe recovery."""
import base64,io,json,unittest
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw,ImageFont
from erp_empty_counter import zero_shape,counter_area
from copy_native_v39 import ERP
from amazon_copy_flow import resume,REPORT
from test_amazon_copy_v39 import FakeERP,reply,PID,URL,TOKEN
from core import write_json

# These are the tiny gray counter areas from the four blank text boxes in
# the reported screenshot. No product image, title, or other UI is included.
COUNTER_PNGS=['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']

def crop(index=0):
    return Image.open(io.BytesIO(base64.b64decode(COUNTER_PNGS[index]))).convert('L')

class CounterTests(unittest.TestCase):
    def test_screenshot_all_four_zeros(self):
        for i in range(4):
            with self.subTest(i=i):self.assertTrue(zero_shape(crop(i)))
    def test_blank_missing_counter(self):
        self.assertFalse(zero_shape(Image.new('L',(75,24),255)))
    def test_clipped_or_extra_character(self):
        im=crop()
        ImageDraw.Draw(im).rectangle((55,7,56,14),fill=120)
        self.assertFalse(zero_shape(im))
        im=crop()
        ImageDraw.Draw(im).line((0,0,74,0),fill=100)
        self.assertFalse(zero_shape(im))
    def test_two_digits_never_zero(self):
        im=crop()
        # Add another identical digit immediately before the native zero.
        im.paste(im.crop((57,3,69,18)),(45,3))
        self.assertFalse(zero_shape(im))
    def test_synthetic_other_digits(self):
        # PIL's bundled default font is available on Windows and Linux.
        try:f=ImageFont.load_default(size=13)
        except TypeError:f=ImageFont.load_default()
        for v in ('1','2','3','4','5','6','7','8','9','10','20','50','99','100','1000'):
            with self.subTest(v=v):
                im=Image.new('L',(75,24),255)
                ImageDraw.Draw(im).text((68,19),v,font=f,fill=100,anchor='rb')
                self.assertFalse(zero_shape(im))
    def test_relative_capture_not_desktop_coordinates(self):
        self.assertEqual(counter_area((100,200,800,300)),(722,273,797,297))
        self.assertEqual(counter_area((300,100,1000,200)),(922,173,997,197))

class ReadTests(unittest.TestCase):
    def make(self,zeros,value):
        e=ERP.__new__(ERP);e.uia_value=Mock(return_value=None);e.focus_field=Mock();e.focused=Mock()
        e.zero_counter=Mock(side_effect=zeros);e.clip=Mock();e.clip.capture.return_value=value
        e.field_diagnostics={};e.field_progress=Mock();e.keyboard=Mock()
        return e
    def test_blank_clipboard_with_two_verified_zeros(self):
        e=self.make([True,True],None)
        self.assertEqual(e.read_field({'aid':'txtBullet'},True),'')
        self.assertEqual(e.field_diagnostics['txtBullet']['method'],'isolated_zero_counter_twice')
        self.assertEqual(e.clip.capture.call_args.kwargs['attempts'],12)
    def test_zero_changed_no_overwrite(self):
        e=self.make([True,False],None)
        with self.assertRaisesRegex(RuntimeError,'txtBullet'):e.read_field({'aid':'txtBullet'},True)
        self.assertEqual(e.field_diagnostics['txtBullet']['state'],'unreadable')
    def test_no_zero_or_text_no_overwrite(self):
        e=self.make([False,False],None)
        with self.assertRaisesRegex(RuntimeError,'txtTitle'):e.read_field({'aid':'txtTitle'},True)
    def test_new_clipboard_text_takes_priority(self):
        e=self.make([True],'Actual old text')
        self.assertEqual(e.read_field({'aid':'txtTitle'},True),'Actual old text')
        self.assertEqual(e.field_diagnostics['txtTitle']['method'],'fresh_clipboard')
    def test_uia_read_does_not_click(self):
        e=self.make([],None);e.uia_value.return_value='Existing field'
        self.assertEqual(e.read_field({'aid':'txtIntro'},True),'Existing field');e.focus_field.assert_not_called()
    def test_nonblank_required_never_zero_fallback(self):
        e=self.make([],None)
        with self.assertRaisesRegex(RuntimeError,'txtTitle'):e.read_field({'aid':'txtTitle'},False)
        self.assertEqual(e.zero_counter.call_count,0)

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.root=Path(d.name)
        self.erp=FakeERP()
        data=reply();data.pop('product_id');data.pop('task_token')
        self.saved={'version':'V0.49C','run_id':'a'*32,'product_id':PID,'amazon_url':URL,'task_token':TOKEN,
            'stage':'amazon_copy','status':'ai_outcome_unverified','phase':'return_erp','prompt':'original prompt',
            'send_intent':True,'write_started':False,'submit_intent':False,'format_validated':True,'result':data}
        write_json(self.root/'data'/REPORT,self.saved)
    def test_reuse_validated_reply_no_ai(self):
        r=resume(self.root,run_id='b'*32,reply_text='',erp_factory=lambda root:self.erp)
        self.assertEqual(r['status'],'submission_ui_completed');self.assertFalse(r['ai_regenerated'])
        self.assertEqual(r['version'],'V0.55C');self.assertEqual(len(self.erp.writes),5);self.assertEqual(self.erp.clicks,1)
    def test_wrong_product_refused(self):
        self.erp.product_id='111111111'
        r=resume(self.root,run_id='b'*32,reply_text='',erp_factory=lambda root:self.erp)
        self.assertEqual(r['status'],'no_recoverable_task');self.assertFalse(self.erp.writes);self.assertEqual(self.erp.clicks,0)
    def test_preflight_failure_never_writes(self):
        self.erp.inspect_all=Mock(side_effect=RuntimeError('unreadable txtBullet'))
        r=resume(self.root,run_id='b'*32,reply_text='',erp_factory=lambda root:self.erp)
        self.assertEqual(r['status'],'stopped_before_erp_write');self.assertFalse(r['write_started'])
        self.assertFalse(self.erp.writes);self.assertEqual(self.erp.clicks,0)
    def test_existing_submit_never_repeated(self):
        self.saved['submit_intent']=True;write_json(self.root/'data'/REPORT,self.saved)
        r=resume(self.root,run_id='b'*32,reply_text='',erp_factory=lambda root:self.erp)
        self.assertEqual(r['status'],'blocked_previous_task')
        self.assertEqual(self.erp.clicks,0)
if __name__=='__main__':unittest.main()
