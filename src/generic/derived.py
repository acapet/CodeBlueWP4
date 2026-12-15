import numpy as np, xarray as xr
from .vertical_handling import (mask_vertical_inputs, prepare_vertical_coordinates,
                                vertical_mean, vertical_integral)

class VerticalOps:
    """Vertical operations bound to ONE dataset; geometry is built on first use."""
    def __init__(self, ds, vertical_cfg, lev_dim):
        self.ds, self.cfg, self.lev = ds, vertical_cfg, lev_dim
        self._g = None

    def geometry(self):
        if self._g is None:
            zc, zi, bottom, wet = prepare_vertical_coordinates(
                mask_vertical_inputs(self.ds, self.cfg), self.cfg, self.lev)
            self._g = dict(z_center=zc, z_interface=zi, bottom=bottom, wet=wet)
        return self._g

    def _mean(self, var, zmin, zmax):
        g = self.geometry()
        return vertical_mean(var, g["z_center"], g["z_interface"], self.lev, zmin, zmax).where(g["wet"])

    def _int(self, var, zmin, zmax):
        g = self.geometry()
        return vertical_integral(var, g["z_center"], g["z_interface"], self.lev, zmin, zmax).where(g["wet"])

    def functions(self):
        zb = lambda: self.geometry()["bottom"]
        return {
            "vmean": self._mean,
            "vint": self._int,
            "vmean_bot": lambda v, h: self._mean(v, zb() - h, zb()),
            "vint_bot":  lambda v, h: self._int(v, zb() - h, zb()),
            "vmean_all": lambda v: self._mean(v, 0, zb()),
            "vint_all":  lambda v: self._int(v, 0, zb()),
        }


def evaluate(ds, specs, ops, verbose=False):
    """Evaluate expression specs in order, adding each result to ds in place."""
    for name, spec in specs.items():
        namespace = {**dict(ds.data_vars), **dict(ds.coords),
                     "np": np, "xr": xr, **ops.functions()}
        if verbose: print(f"  Computing {name}: {spec['expression']}")
        ds[name] = eval(spec["expression"], {"__builtins__": {}}, namespace)
    return ds


def evaluate_layers(ds, specs, ops, lev_dim, default_attrs=None, verbose=False):
    """Evaluate 2D layer expressions (after derived variables) into a new Dataset."""
    namespace = {**dict(ds.data_vars), **dict(ds.coords),
                 "np": np, "xr": xr, **ops.functions()}
    out = {}
    for name, spec in specs.items():
        if verbose: print(f"  Layer {name}: {spec['expression']}")
        da = eval(spec["expression"], {"__builtins__": {}}, namespace)
        if lev_dim in da.dims:
            raise ValueError(f"Layer {name!r} still has dimension {lev_dim!r}; "
                             "reduce it with vmean/vint")
        attrs = {**(default_attrs or {}), **spec.get("attrs", {}),
                 "expression": " ".join(spec["expression"].split())}
        if "units" not in attrs:
            print(f"WARNING: layer {name} has no units")
        da = da.astype("float32").rename(name)
        da.attrs = attrs
        out[name] = da
        namespace[name] = da          # later layers may use earlier ones
    return xr.Dataset(out)