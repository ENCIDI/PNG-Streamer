import golden_params_update
from golden_util import compare


def test_param_update_matches_recording():
    compare("params_update", golden_params_update.run())
