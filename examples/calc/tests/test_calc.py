import unittest

import calc


class TestCalc(unittest.TestCase):
    def test_average(self):
        self.assertEqual(calc.average([0, 3, 6]), 3)


if __name__ == "__main__":
    unittest.main()
