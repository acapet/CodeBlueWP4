# Extract 2D layers (daily2D_variables or monthly2D_variables in the model YAML)
# into one netCDF file.
# Usage: python Extract_layers.py -v $MOD $YEAR $SCENARIO [--freq daily|monthly]

import sys
import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from generic.common import base_parser, load_model, open_model, write_netcdf, time_aggregate
from generic.derived import VerticalOps, evaluate, evaluate_layers

DEFAULT_ATTRS = {
    "time_range": "daily",
    "time_operation": "mean",
    "cell_methods": "time: mean",   # valid if the model file already holds daily means
}

parser = base_parser("Extract 2D layers from model output.", scenario=True)
parser.add_argument("--freq", choices=["daily", "monthly"], default="daily",
                    help="Temporal resolution of the output layers (default: daily)")
args = parser.parse_args()
modelid, modyear, verbose, scenario, freq = (
    args.modelid, args.modyear, args.verbose, args.scenario, args.freq)

m = load_model(modelid)
cfg = m.cfg

# Chunk along time only; keep the vertical dimension whole
xmod, modelfile = open_model(cfg, modyear, scenario=scenario, chunks={m.time: 1, m.lev: -1})
if verbose: print("Read model file")

ops = VerticalOps(xmod, m.vertical, m.lev)
evaluate(xmod, cfg.get("derived_variables", {}), ops, verbose)
if verbose: print("Added variables")

block = f"{freq}2D_variables"
layers = cfg.get(block, {})
if not layers:
    raise SystemExit(f"No {block} defined for {modelid}")

# Layers are evaluated at the model's native (daily) resolution...
ds_out = evaluate_layers(xmod, layers, ops, m.lev, DEFAULT_ATTRS, verbose)

# ...then aggregated in time for monthly output (cheap: 2D fields only)
if freq == "monthly":
    if verbose: print("Aggregating to monthly")
    ds_out = time_aggregate(ds_out, layers, m.time, rule="1MS", label="monthly")

# Curvilinear grids: carry the 2D lon/lat along if they are not already coordinates
for c in (m.lon, m.lat):
    if c not in ds_out.coords:
        ds_out = ds_out.assign_coords({c: xmod[c]})

ds_out.attrs = {
    "title": f"{cfg['model']['name']} {freq} 2D layers",
    "source_file": modelfile,
    "year": modyear,
    "history": f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} "
               f"created by extraction script (model {modelid}, {freq})",
    **cfg.get("global_attributes", {}),
}

outfile = Path(cfg["files"]["outdir"]).expanduser() / f"{freq.upper()}_{scenario}_{modyear}_{modelid}.nc"
if verbose: print(f"Writing {outfile}")
write_netcdf(ds_out, outfile, m.time)