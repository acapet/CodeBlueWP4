import numpy as np
import xarray as xr

from scipy.spatial import Delaunay
from scipy.interpolate import LinearNDInterpolator


def interpolate_irregular(
    ds,
    grid_lat,
    grid_lon,
    grid_time,
    lon,
    lat,
    times
):
    """
    Perform spatial and temporal interpolation on a 2D irregular grid.

    For each target point, interpolate spatially at (lon, lat),
    then temporally at the corresponding date in times.

    Returns
    -------
    xarray.Dataset
        Dataset with dimensions (points, vertical levels, etc.).
        The grid_time dimension is replaced by points.
    """

    # --------------------------------------------------
    # 1. Retrieve source and target coordinates
    # --------------------------------------------------

    lon_src = ds[grid_lon].values
    lat_src = ds[grid_lat].values

    lon_dst = np.asarray(lon)
    lat_dst = np.asarray(lat)
    times_dst = np.asarray(times)

    if lon_src.ndim != 2 or lat_src.ndim != 2:
        raise ValueError("Source coordinates must be 2D.")

    if lon_src.shape != lat_src.shape:
        raise ValueError("Source longitude and latitude must have the same shape.")

    if lon_dst.ndim != 1 or lat_dst.ndim != 1 or times_dst.ndim != 1:
        raise ValueError("lon, lat and times must be 1D arrays.")

    if not (len(lon_dst) == len(lat_dst) == len(times_dst)):
        raise ValueError("lon, lat and times must have the same length.")

    spatial_dims = ds[grid_lon].dims

    if grid_time not in ds.dims:
        raise ValueError(f"Time dimension '{grid_time}' is missing.")

    if grid_time not in ds.coords:
        raise ValueError(f"'{grid_time}' must be a coordinate of the Dataset.")

    # --------------------------------------------------
    # 2. Build the Delaunay triangulation
    # --------------------------------------------------

    points_src = np.column_stack((
        lon_src.ravel(),
        lat_src.ravel()
    ))

    valid = np.isfinite(points_src).all(axis=1)
    points_valid = points_src[valid]

    tri = Delaunay(points_valid)

    points_dst = np.column_stack((
        lon_dst,
        lat_dst
    ))

    # --------------------------------------------------
    # 3. Spatial interpolation
    # --------------------------------------------------

    result = {}

    for var_name, da in ds.data_vars.items():

        if not all(dim in da.dims for dim in spatial_dims):
            continue

        other_dims = [
            dim for dim in da.dims
            if dim not in spatial_dims
        ]

        da_ordered = da.transpose(
            *spatial_dims,
            *other_dims
        )

        values = da_ordered.values

        values = values.reshape(
            len(points_src),
            -1
        )

        values = values[valid, :]

        interpolator = LinearNDInterpolator(
            tri,
            values,
            fill_value=np.nan
        )

        interp_values = interpolator(points_dst)

        output_shape = (
            len(lon_dst),
            *[ds.sizes[d] for d in other_dims]
        )

        interp_values = interp_values.reshape(output_shape)

        coords = {
            dim: ds.coords[dim]
            for dim in other_dims
            if dim in ds.coords
        }

        coords["points"] = np.arange(len(lon_dst))

        da_interp = xr.DataArray(
            interp_values,
            dims=("points", *other_dims),
            coords=coords,
            attrs=da.attrs,
            name=var_name
        )

        # --------------------------------------------------
        # 4. Temporal interpolation at each target point
        # --------------------------------------------------

        if grid_time in other_dims:

            target_times = xr.DataArray(
                times_dst,
                dims="points",
                coords={"points": np.arange(len(lon_dst))}
            )

            da_interp = da_interp.interp(
                {grid_time: target_times}
            )

        result[var_name] = da_interp

    # --------------------------------------------------
    # 5. Build the final Dataset
    # --------------------------------------------------

    tmp = xr.Dataset(
        result,
        attrs=ds.attrs
    )

    tmp = tmp.assign_coords(
        lon=("points", lon_dst),
        lat=("points", lat_dst),
        observation_time=("points", times_dst)
    )

    return tmp
