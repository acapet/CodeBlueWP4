import argparse, yaml
from dataclasses import dataclass
from pathlib import Path
import numpy as np, xarray as xr
import pandas as pd


DEFAULT_VERTICAL = {"method": "existing_z", "z_variable": "z", "positive": "down",
                    "reference": "instantaneous_surface",
                    "observation_reference": "instantaneous_surface",
                    "outside_column": "missing"}

@dataclass
class Model:
    cfg: dict
    time: str
    lat: str
    lon: str
    lev: str
    vertical: dict
    regular: bool

def load_model(modelid):
    # assumes modelspecifics/ sits next to generic/ (src/modelspecifics)
    path = Path(__file__).resolve().parents[1] / "modelspecifics" / f"{modelid}.yml"
    cfg = yaml.safe_load(open(path))
    c = cfg["coordinates"]
    return Model(cfg, c["time"], c["lat"], c["lon"], c["vertical"],
                 cfg.get("vertical_coordinate", DEFAULT_VERTICAL),
                 cfg.get("grid", {}).get("regular", True))

def base_parser(description, *, scenario=False):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("modelid", help="Model configuration name (without .yml)")
    p.add_argument("modyear", type=int, help="Simulation year to process")
    if scenario:
        p.add_argument("scenario", help="Scenario name")
    p.add_argument("-v", "--verbose", action="store_true")
    return p

def open_model(cfg, year, scenario=None, chunks=None):
    path = cfg["files"]["pattern"].format(year=year, scenario=scenario)   # extra kwargs are ignored
    return xr.open_dataset(path, chunks=chunks), path

def write_netcdf(ds, path, time_dim):
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = {v: {"zlib": True, "complevel": 4, "dtype": "float32", "_FillValue": np.float32(np.nan)}
           for v in ds.data_vars if np.issubdtype(ds[v].dtype, np.floating)}
    ds.to_netcdf(path, unlimited_dims=[time_dim], encoding=enc)

def utc_naive_datetime(values):
    """Normalize timestamps to UTC-naive values for model-time matching."""
    converted = pd.to_datetime(values, errors="coerce", utc=True)
    if isinstance(converted, pd.Series):
        return converted.dt.tz_localize(None)
    return converted.tz_localize(None)

CF_OPS = {"mean": "mean", "min": "minimum", "max": "maximum",
          "sum": "sum", "median": "median", "std": "standard_deviation"}

def time_aggregate(ds, specs, time_dim, rule="1MS", label="monthly"):
    """Aggregate each variable over time (default: monthly, labelled at month start).

    The operation comes from specs[name]["attrs"]["time_operation"] (default: mean).
    """
    out = {}
    for name, da in ds.data_vars.items():
        op = specs[name].get("attrs", {}).get("time_operation", "mean")
        if op not in CF_OPS:
            raise ValueError(f"Layer {name!r}: unsupported time_operation {op!r}; "
                             f"choose from {sorted(CF_OPS)}")
        agg = getattr(da.resample({time_dim: rule}), op)(keep_attrs=True)
        agg.attrs.update(time_range=label, time_operation=op,
                         cell_methods=f"time: {CF_OPS[op]}")
        out[name] = agg
    return xr.Dataset(out)