"""本机工作台回归测试。仅操作临时项目。"""
import json
from pathlib import Path
import re
import tempfile
import unittest

from server import create_app


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.project=base/'示例'
        self.project.mkdir()
        (self.project/'文案.md').write_text('# 测试项目\n## 中文版\n- 标题：测试片\n')
        self.local='http://127.0.0.1:8765'
        self.url=self.local+'/p/示例/'
        self.client=create_app(base).test_client()
        body=self.client.get(self.url).get_data(as_text=True)
        boot=json.loads(re.search(r'<script id="session" type="application/json">(.*?)</script>',body)[1])
        self.headers={'Origin':self.local,'X-Make-Video':boot['token']}

    def test_save_conflict(self):
        payload={'rev':0,'fields':{'memo':{'text':'先看开头'}}}
        first=self.client.post(self.url+'save',json=payload,headers=self.headers)
        self.assertEqual(first.json['rev'],1)
        stale=self.client.post(self.url+'save',json={'rev':0,'fields':{}},headers=self.headers)
        self.assertEqual(stale.status_code,409)
        saved=json.loads((self.project/'工作台/草稿.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['fields'],payload['fields'])
        self.assertIn('先看开头',self.client.get(self.url).get_data(as_text=True))
        self.assertNotIn('先看开头',(self.project/'文案.md').read_text(encoding='utf-8'))

    def test_local_authorization(self):
        self.assertEqual(self.client.post(self.url+'save',json={}).status_code,403)
        self.assertEqual(self.client.post(self.url+'preview',json={},headers={**self.headers,'Origin':'https://example.org'}).status_code,403)
        self.assertEqual(self.client.get(self.url,headers={'Host':'example.org'}).status_code,403)
        self.assertFalse((self.project/'工作台').exists())

    def test_streams_only_output_files(self):
        f=self.project/'剪辑/审片/V1/片段.mp4'
        f.parent.mkdir(parents=True)
        f.write_bytes(b'preview')
        with self.client.get(self.url+'审片/V1/片段.mp4',headers={'Range':'bytes=0-2'}) as response:
            self.assertEqual(response.status_code,206)
            self.assertEqual(response.data,b'pre')
        for path in ['文案.md','素材/实拍/1.mp4','审片/../../文案.md']:
            self.assertEqual(self.client.get(self.url+path).status_code,404)

    def test_offline_shell(self):
        from layout import planning
        html=planning(self.project)
        self.assertIn('测试片',html)
        self.assertNotIn('id="session"',html)
        self.assertEqual(html.count('class="page"'),12)


if __name__=='__main__':
    unittest.main()
