import unittest
import script_probe
class RetiredSchemeTests(unittest.TestCase):
    def test_scheme_a_inactive(self):self.assertFalse(script_probe.ACTIVE)
