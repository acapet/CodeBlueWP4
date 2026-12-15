# Script to extract corresponding model output values and add it into existing ICES data tabular files (.parquet)
# => VALIDATION TABLES

# Input file format: {model}.yaml
# Output file format: VALID_{var}_{year}_{model}.parquet

# The following script links your model output file with the ICES in situ data tabular files. 
# It adds a column with the model value corresponding to each existing data in you domain.
# In {model}.yaml, you need to adapt:
# - your model name
# - the paths to your model output, place where you store ICES data .parquet files, place you want to store the final
#    validation .parquet files.
# - your model specification: corresponding variable names, coordinate names, conversion factor

# THIS SCRIPT CAN BE RUN VIA: python3 Extract_validation_tables.py -v $MOD $YEAR

# Authors: Capet A. & Denis P.
###################################################################################################################

import numpy as np
import pandas as pd
import xarray as xr
import datetime
import yaml
import argparse
import re

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  

from generic.vertical_handling import (
    interpolate_to_observation_depths,
    mask_vertical_inputs,
    observation_match_diagnostics,
    prepare_vertical_coordinates,
    vertical_input_names,
    vertical_mean,
    vertical_integral
)

from generic.irregular_grid_handling import interpolate_irregular


def _utc_naive_datetime(values):
    """Normalize timestamps to UTC-naive values for model-time matching.

    The original observation column is retained in output tables.  This helper
    is used only for year selection, time-range diagnostics, and xarray
    interpolation against timezone-naive NetCDF coordinates.
    """
    converted = pd.to_datetime(values, errors="coerce", utc=True)
    if isinstance(converted, pd.Series):
        return converted.dt.tz_localize(None)
    return converted.tz_localize(None)

def get_geometry():
    if not geometry:
        masked = mask_vertical_inputs(xmod, vertical_cfg)
        zc, zi, bottom, wet = prepare_vertical_coordinates(masked, vertical_cfg, lev_dim)
        geometry.update(z_center=zc, z_interface=zi, bottom=bottom, wet=wet)
    return geometry
        
def vmean(var, zmin, zmax):
    g = get_geometry()
    return vertical_mean(var, g["z_center"], g["z_interface"], lev_dim, zmin, zmax).where(g["wet"])

def vint(var, zmin, zmax):
    g = get_geometry()
    return vertical_integral(var, g["z_center"], g["z_interface"], lev_dim, zmin, zmax).where(g["wet"])

def vmean_bot(var, height):
    """Mean over the lowest `height` metres of the water column."""
    g = get_geometry()
    zb = g["bottom"]
    return vertical_mean(var, g["z_center"], g["z_interface"], lev_dim,
                         zb - height, zb).where(g["wet"])

def vint_all(var):
    g = get_geometry()
    return vertical_integral(var, g["z_center"], g["z_interface"], lev_dim,
                             0, g["bottom"]).where(g["wet"])

def vmean_all(var):
    g = get_geometry()
    return vertical_mean(var, g["z_center"], g["z_interface"], lev_dim,
                         0, g["bottom"]).where(g["wet"])

# Deal with arguments
parser = argparse.ArgumentParser(
    description="Extract model values at ICES observation locations."
)

parser.add_argument("modelid", type=str,
    help="Model configuration name (without .yml extension)")

parser.add_argument("modyear", type=int,
    help="Simulation year to process")

parser.add_argument("-v", "--verbose",action="store_true",
    help="Enable verbose output")

parser.add_argument("--match-diagnostics", action="store_true",
    help=("Write MATCH_STATUS sidecars and a summary without changing the "
          "VALID parquet schema or filling missing model values"))

args = parser.parse_args()
modelid = args.modelid
modyear = args.modyear
verbose = args.verbose
write_match_diagnostics = args.match_diagnostics

# Load model configuration 
with open("../modelspecifics/%s.yml"%modelid) as f:
    cfg = yaml.safe_load(f)

# grid type (default value = True):
is_regular = cfg['grid'].get('regular', True)

# Acquire coordinate dimension names 
time_dim = cfg["coordinates"]["time"]
lat_dim = cfg["coordinates"]["lat"]
lon_dim = cfg["coordinates"]["lon"]
lev_dim = cfg["coordinates"]["vertical"]

# Vertical configuration
vertical_cfg = cfg.get(
    "vertical_coordinate",
    {
        "method": "existing_z",
        "z_variable": "z",
        "positive": "down",
        "reference": "instantaneous_surface",
        "observation_reference": "instantaneous_surface",
        "outside_column": "missing",
    },
)

geometry = {}          # filled on first use

# Loading Model data    
modelfile = cfg["files"]["pattern"].format(year=modyear)
xmod = xr.open_dataset(modelfile)

if verbose: print("Read model file") 

for newvar, spec in cfg.get("derived_variables", {}).items():
    namespace = {**dict(xmod.data_vars), **dict(xmod.coords), "np": np, "xr": xr,
                     "vmean": vmean, "vint": vint}
    if verbose: print(f"  Computing {newvar} as: {spec['expression']}")
    xmod[newvar] = eval(spec["expression"], {"__builtins__": {}}, namespace)
                        
if verbose: print("Added variables") 

# Get model extent
model_lon_min = float(xmod[lon_dim].min())
model_lon_max = float(xmod[lon_dim].max())

model_lat_min = float(xmod[lat_dim].min())
model_lat_max = float(xmod[lat_dim].max())

model_times = _utc_naive_datetime(
    np.asarray(xmod[time_dim].values).reshape(-1)
)
model_times = model_times[~pd.isna(model_times)]
if len(model_times) == 0:
    raise ValueError(f"Model time coordinate {time_dim!r} has no valid timestamps")
model_time_min = model_times.min()
model_time_max = model_times.max()


layers = cfg.get("daily2D_variables", {})
if not layers:
    raise SystemExit(f"No daily2D_variables defined for {modelid}")


DEFAULT_ATTRS = {
    "time_range": "daily",
    "time_operation": "mean",
    "cell_methods": "time: mean",     # valid if the model file already holds daily means
}


# Namespace built AFTER the derived variables, so they are available to the layers
namespace = {**dict(xmod.data_vars), **dict(xmod.coords), "np": np, "xr": xr,
             "vmean": vmean, "vint": vint, "vmean_bot": vmean_bot, "vint_all": vint_all, "vmean_all": vmean_all}

out = {}
for name, spec in layers.items():
    if verbose: print(f"  Layer {name}: {spec['expression']}")
    da = eval(spec["expression"], {"__builtins__": {}}, namespace)
    if lev_dim in da.dims:
        raise ValueError(f"Layer {name!r} still has dimension {lev_dim!r}; "
                         "reduce it with vmean/vint")
    da = da.astype("float32").rename(name)

    attrs = {**DEFAULT_ATTRS, **spec.get("attrs", {}),
             "expression": " ".join(spec["expression"].split())}   # strip stray spaces
    if "units" not in attrs:
        print(f"WARNING: layer {name} has no units")
    da.attrs = attrs
    out[name] = da
        
    namespace[name] = da            # later layers may use earlier ones

ds_out = xr.Dataset(out)

ds_out.attrs = {
    "title": f"{cfg['model']['name']} 2D layers",
    "source_file": modelfile,
    "year": modyear,
    "history": f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} "
               f"created by extraction script (model {modelid})",
    **cfg.get("global_attributes", {}),
}

encoding = {v: {"zlib": True, "complevel": 4, "dtype": "float32",
                "_FillValue": np.float32(np.nan)} for v in ds_out.data_vars}

outfile = Path(cfg["files"]["outdir"]).expanduser() / f"{modelid}_2D_{modyear}.nc"
if verbose: print(f"Writing {outfile}")
ds_out.to_netcdf(outfile, unlimited_dims=[time_dim], encoding=encoding)

