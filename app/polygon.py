import os
from shapely.geometry import Polygon, box

# Driveway polygon from env: comma-separated x,y pairs e.g. "960,865,1920,865,1920,1295,960,1295"
_default = "1160,950,2120,950,2120,1350,1160,1350"
_raw = os.getenv("DRIVEWAY_POLYGON", _default)
_nums = [int(n) for n in _raw.split(",")]
driveway_coords = list(zip(_nums[0::2], _nums[1::2]))
driveway_poly = Polygon(driveway_coords)

def is_over_driveway(bbox):
    """bbox = [x1,y1,x2,y2]"""
    vehicle_box = box(*bbox)
    return driveway_poly.intersects(vehicle_box)
