import unittest
import numpy as np
from train_lstm import labels


class LabelTests(unittest.TestCase):
    def test_future_onset_and_right_censoring(self):
        t = np.arange(10, dtype=float)
        fog = np.array([0,0,0,0,1,1,0,0,0,0])
        np.testing.assert_array_equal(labels(t, fog, 2),
                                      [0,0,1,1,2,2,0,0,-1,-1])

    def test_no_known_onset_at_segment_start(self):
        np.testing.assert_array_equal(labels(np.arange(5.), np.array([1,1,0,0,0]), 2),
                                      [2,2,0,-1,-1])

    def test_close_episodes_keep_current_fog_label(self):
        np.testing.assert_array_equal(labels(np.arange(6.), np.array([0,1,0,1,0,0]), 2),
                                      [1,2,1,2,-1,-1])


if __name__ == "__main__":
    unittest.main()
