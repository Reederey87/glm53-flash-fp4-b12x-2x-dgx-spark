import unittest


class NegativeControl(unittest.TestCase):
    def test_ci_failure_detection(self):
        self.fail("Intentional CI negative control")
