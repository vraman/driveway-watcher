from shapely.geometry import Polygon, box

# Example driveway polygon
driveway_coords = [(960, 540), (1920, 540), (1920, 1080), (960, 1080)]
driveway_poly = Polygon(driveway_coords)

def is_over_driveway(bbox):
    """bbox = [x1,y1,x2,y2]"""
    vehicle_box = box(*bbox)
    return driveway_poly.intersects(vehicle_box)

