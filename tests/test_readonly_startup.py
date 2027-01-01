"""Import failure regression. pandas may share read-only NumPy views even on a local machine."""
from contextlib import nullcontext

import numpy as np
import pandas as pd
from calc.beta_more import snapshots, _extreme
from calc.templates import catalog


def _copy_on_write():
    # pandas 3 always uses Copy-on-Write. The option is deprecated there.
    return pd.option_context("mode.copy_on_write", True) if int(pd.__version__.split(".")[0]) < 3 else nullcontext()


def test_catalog_rebuild_on_readonly_pandas():
    with _copy_on_write():
        formulas = catalog.__wrapped__()
        ids = {row["id"] for row in formulas}
        assert "B16" in ids and "B18" not in ids
        for item in formulas:
            if item["one_stream"]:
                assert len(item["demo"]["output"]) == 120, item["id"]


def test_gap_and_warmup_masks_do_not_mutate_shared_input():
    x = np.random.default_rng(205).normal(size=576)
    x[466] = np.nan
    model_input = x.copy()
    x.setflags(write=False)
    with _copy_on_write():
        drift = snapshots(x)[3]
        extreme = _extreme(x)
    assert np.isnan(drift[:383]).all() and np.isnan(drift[466])
    assert np.isnan(extreme[:96]).all() and np.isnan(extreme[466])
    np.testing.assert_array_equal(x, model_input)
