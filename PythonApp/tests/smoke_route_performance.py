"""Offline route-render regression: full geometry, stationary compass updates, pan/zoom."""
import sys,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from main import RouteLayer,NavigationMap
from navapp.models import Point,Fix
from kivy_garden.mapview.downloader import Downloader
with patch.object(Downloader,'download_tile'):
    view=NavigationMap(lat=5,lon=-1,zoom=14,size=(420,800))
    layer=RouteLayer();view.add_layer(layer)
    points=tuple(Point(5+i/1000000,-1+i/2000000) for i in range(12000))
    layer.points=points;layer.host_points=points;layer.viewer_routes={'viewer':points}
    layer.fix=Fix(points[0],5)
    start=time.perf_counter();layer.reposition();initial=time.perf_counter()-start
    count=layer.route_rebuilds;start=time.perf_counter()
    for i in range(120):
        layer.heading=i*3;layer.reposition()
    elapsed=time.perf_counter()-start
    assert layer.route_rebuilds==count,'Compass updates rebuilt route geometry'
    view.x+=10;layer.reposition();assert layer.route_rebuilds>count
    count=layer.route_rebuilds;layer.viewer_routes={};layer.reposition();assert layer.route_rebuilds>count
    print(f'RENDER_PERF_OK: 36000 points initial={initial:.3f}s; 120 compass updates={elapsed:.3f}s; no geometry rebuilds')
