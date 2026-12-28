import json,unittest
from copy_stage import compose_prompt,parse_reply,source_fields,numbered_bullets,FIELDS

P='984417764';TOKEN='a'*32
def source():return {k:'Digital Flow Meter 2 inch' if k=='txtTitle' else '' for k in FIELDS}
def reply():
    return {'product_id':P,'task_token':TOKEN,'short_title':'Digital Flow Meter','long_title':'Digital Flow Meter for Water Pipe, 2 Inch','bullet_points':['Function: Measures flow','Housing: Compact body','Display: Digital reading','Size: 2 inch','Use: For listed application'],'product_description':'Digital flow meter with a 2-inch connection.'}
def parse(d):return parse_reply(json.dumps(d),P,TOKEN)
def nodes():
    return [dict(aid=k,type='ZYing.UI.ETabMulti' if k=='lans' else 'ZYing.UI.ETextAreaMulti',visible=True,enabled=True,sale_child=True) for k in ('lans',*FIELDS)]
class CopyContract(unittest.TestCase):
    def test_title_only(self):
        p,t=compose_prompt(P,source(),'我的规则',TOKEN)
        self.assertIn('Digital Flow Meter',p);self.assertIn(TOKEN,p);self.assertIn('我的规则',p);self.assertEqual(t,TOKEN)
    def test_token_unique(self):
        self.assertNotEqual(compose_prompt(P,source(),'rules')[1],compose_prompt(P,source(),'rules')[1])
    def test_blank_title(self):
        s=source();s['txtTitle']=''
        with self.assertRaisesRegex(ValueError,'原标题'):compose_prompt(P,s,'rules')
    def test_bad_id(self):
        with self.assertRaises(ValueError):compose_prompt('123',source(),'rules')
    def test_blank_rules(self):
        with self.assertRaises(Exception):compose_prompt(P,source(),'')
    def test_correct_reply(self):
        self.assertEqual(len(parse(reply())['bullet_points']),5)
    def test_fenced_reply(self):
        self.assertEqual(parse_reply('```json\n'+json.dumps(reply())+'\n```',P,TOKEN),parse(reply()))
    def test_wrong_product(self):
        d=reply();d['product_id']='985835864'
        with self.assertRaisesRegex(ValueError,'商品编号'):parse(d)
    def test_wrong_token(self):
        d=reply();d['task_token']='stale'
        with self.assertRaisesRegex(ValueError,'任务标识'):parse(d)
    def test_missing_field(self):
        d=reply();del d['short_title']
        with self.assertRaises(ValueError):parse(d)
    def test_extra_field(self):
        d=reply();d['brand']='ABC'
        with self.assertRaises(ValueError):parse(d)
    def test_duplicate_key(self):
        with self.assertRaisesRegex(ValueError,'重复'):parse_reply(json.dumps(reply())[:-1]+',"short_title":"Other"}',P,TOKEN)
    def test_bounds(self):
        d=reply();d['short_title']='S'*75;d['long_title']='L'*125
        self.assertEqual(len(parse(d)['long_title']),125)
        for k in ('short_title','long_title'):
            bad=d.copy();bad[k]+='!'
            with self.assertRaisesRegex(ValueError,'超长'):parse(bad)
    def test_title_newline(self):
        d=reply();d['short_title']='Flow\nMeter'
        with self.assertRaisesRegex(ValueError,'单行'):parse(d)
    def test_nonenglish(self):
        d=reply();d['short_title']='English 流量计'
        with self.assertRaisesRegex(ValueError,'中文'):parse(d)
    def test_five(self):
        for n in (0,4,6):
            d=reply();d['bullet_points']=(d['bullet_points']*2)[:n]
            with self.assertRaisesRegex(ValueError,'恰好5'):parse(d)
    def test_bad_point(self):
        for s in ('Missing colon','Title:', '1. Header: Text'):
            d=reply();d['bullet_points'][0]=s
            with self.assertRaisesRegex(ValueError,'小标题'):parse(d)
    def test_duplicate_bullet(self):
        d=reply();d['bullet_points'][0]=d['bullet_points'][1]
        with self.assertRaisesRegex(ValueError,'重复'):parse(d)
    def test_numbered(self):
        s=numbered_bullets(parse(reply()));self.assertTrue(s.startswith('1. Function:'));self.assertIn('\n5. Use:',s)
    def test_source_mapping(self):
        self.assertEqual(set(source_fields(nodes())),set(FIELDS)|{'lans'})
    def test_foreign_sale(self):
        n=nodes();n[-1]['sale_child']=False
        with self.assertRaisesRegex(ValueError,'txtIntro'):source_fields(n)
    def test_duplicate(self):
        n=nodes();n.append(dict(n[-1]))
        with self.assertRaisesRegex(ValueError,'txtIntro'):source_fields(n)
    def test_ignore_brand_and_keywords(self):
        n=nodes();n.append(dict(n[-1],aid='txtKeys'));n.append(dict(n[-1],aid='txtBrand'))
        self.assertNotIn('txtKeys',source_fields(n));self.assertNotIn('txtBrand',source_fields(n))
if __name__=='__main__':unittest.main()
