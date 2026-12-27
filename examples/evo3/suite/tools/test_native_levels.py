"""Native levels, old aliases and OpenCode variants for each template family."""
from pathlib import Path
import sys
import unittest

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import local_models
import models
import settings
import suite_links
from api_activity import reasoning_info


class NativeLevels(unittest.TestCase):
    def test_native_variants(self):
        for family,default,levels in [
            ('qwen4_35b_a3b','high',('low','high','xhigh')),
            ('qwen38_27b','xhigh',('low','medium','xhigh')),
            ('qwen38_flash_next','xhigh',('low','medium','xhigh')),
            ('inkling_2_mini','high',('minimal','low','medium','high','xhigh')),
            ('deepseek_v4_flash','high',('low','high','max')),
            ('nemochonk_nano','high',('low','high','max')),
        ]:
            with self.subTest(family=family):
                self.assertEqual(models.MODEL_FAMILIES[family]['reasoning_effort'],('auto',*levels))
                profile=suite_links.reasoning_profile(dict(model_family=family,think='on'))
                options=suite_links.reasoning_variants('template-opaque',profile)
                self.assertEqual([x['id'] for x in options],['Default (Template)','auto',*levels])
                self.assertEqual(options[1]['body']['reasoning_effort'],default)
                legacy=suite_links.reasoning_variants('template-opaque',profile,False)
                self.assertEqual(list(legacy),['Default (Template)','auto',*levels])
                self.assertEqual(legacy['auto']['reasoningEffort'],default)
                off=suite_links.reasoning_profile(dict(model_family=family,think='off'))
                self.assertEqual(len(suite_links.reasoning_variants('opaque',off)),1)

    def test_aliases(self):
        for family,old,native in [
            ('qwen4_35b_a3b','minimal','low'),('qwen4_35b_a3b','medium','high'),
            ('qwen4_35b_a3b','max','xhigh'),('qwen38_27b','high','xhigh'),
            ('inkling_2_mini','max','xhigh'),('deepseek_v4_flash','xhigh','high'),
            ('nemochonk_nano','xhigh','max')]:
            values=dict(model_family=family,reasoning_effort=old,think='on')
            self.assertEqual(settings.validate_settings(values)['reasoning_effort'],native)
            self.assertEqual(values['reasoning_effort'],old)
            usage=reasoning_info(dict(reasoning_effort=old),'messages',values)
            self.assertEqual((usage['requested'],usage['effective']),(old,native))

    def test_legacy_and_no_reasoning(self):
        self.assertEqual([x['id'] for x in suite_links.reasoning_variants('IronClad-Qwen4-35B')],
                         ['Default (Template)','auto','low','high','xhigh'])
        p=suite_links.reasoning_profile(dict(model_family='qwen3moe_42b',think='auto'))
        self.assertEqual(len(suite_links.reasoning_variants('template-opaque',p)),1)
        self.assertEqual(models.native_efforts('generic'),models.EFFORTS)


if __name__=='__main__':unittest.main()
