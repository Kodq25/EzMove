from navapp.ui.components import StatusBadge, NeutralAction
from kivy.uix.floatlayout import FloatLayout
"""NavApp Android entry point; also runs as a desktop preview."""
import json
import logging
import os
from math import cos, radians, sin
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import certifi
os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Canvas, Color, Ellipse, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen, ScreenManager, NoTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.progressbar import ProgressBar
from navapp.ui.components import Field as TextInput
from navapp.ui.components import Card, NavButton, button, label
from navapp.ui.theme import theme
from datetime import datetime
from navapp.geometry import distance
from kivy.utils import platform
from kivy_garden.mapview import MapView, MapMarker, MapLayer, MapSource
import kivy_garden.mapview.downloader as tile_downloader

from navapp.cloud import FirebaseSync
from navapp.gps import AndroidGPS
from navapp.compass import Compass
from navapp.android_back import AndroidBack
from navapp.heading import bearing, smooth_heading
from navapp.map_orientation import OrientedMap
from navapp.models import Point, Fix, parse_coordinates
from navapp.services import RoutingService, Geocoder
from navapp.storage import Store
from navapp.viewmodel import MapViewModel

tile_downloader.USER_AGENT = "NavApp-Python/1.0 (Android navigation)"


class RouteLayer(MapLayer):
    points = ()
    host_points = ()
    viewer_routes = {}
    fix = None
    heading = None
    target = None
    sponsored_pin = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.route_canvas=Canvas()
        self.marker_canvas=Canvas()
        self.canvas.add(self.route_canvas)
        self.canvas.add(self.marker_canvas)
        self._route_signature=None
        self._route_refs=()
        self.route_rebuilds=0

    def reposition(self):
        if not self.parent:
            return
        view=self.parent
        routes=(self.host_points, *self.viewer_routes.values(), self.points)
        signature=(tuple(id(route) for route in routes),view.zoom,view.scale,
                   tuple(view.viewport_pos),tuple(view.pos),id(view.map_source))
        if signature != self._route_signature:
            self._route_signature=signature
            self._route_refs=routes # Keep identities alive until the next rebuild.
            self.route_canvas.clear()
            self.route_rebuilds+=1
            vx,vy=view.viewport_pos
            px,py=view.pos
            scale,zoom,source=view.scale,view.zoom,view.map_source
            with self.route_canvas:
                for index,route in enumerate(routes):
                    if len(route)<2: continue
                    coordinates=[]
                    for point in route:
                        coordinates.extend(((source.get_x(zoom,point.longitude)-vx)*scale+px,
                                            (source.get_y(zoom,point.latitude)-vy)*scale+py))
                    color=(.58,.20,.83,1) if index==0 else (0.08,.48,.96,1) if index==len(routes)-1 else (1,.48,.08,1)
                    Color(*color)
                    Line(points=coordinates,width=dp(3 if index==len(routes)-1 else 4),joint='none',cap='none')
        self.marker_canvas.clear()
        with self.marker_canvas:
            if self.fix:
                point = self.fix.point
                x, y = self.parent.get_window_xy_from(point.latitude, point.longitude, self.parent.zoom)
                Color(1, 1, 1, 1)
                Ellipse(pos=(x - dp(9), y - dp(9)), size=(dp(18), dp(18)))
                Color(0.05, 0.45, 1, 1)
                Ellipse(pos=(x - dp(6), y - dp(6)), size=(dp(12), dp(12)))
                direction = self.heading if self.heading is not None else self.fix.bearing
                if direction is not None:
                    angle = radians(direction)
                    tip_x, tip_y = x + sin(angle) * dp(23), y + cos(angle) * dp(23)
                    Line(points=[x, y, tip_x, tip_y], width=dp(2))

        if self.target:
            x,y=self.parent.get_window_xy_from(self.target.latitude,self.target.longitude,self.parent.zoom)
            with self.marker_canvas:
                Color(1,1,1,1)
                Ellipse(pos=(x-dp(11),y-dp(11)),size=(dp(22),dp(22)))
                Color(.05,.65,.35,1)
                Ellipse(pos=(x-dp(8),y-dp(8)),size=(dp(16),dp(16)))
                Color(1,1,1,1)
                Line(circle=(x,y,dp(3)),width=dp(1.2))
        if self.sponsored_pin:
            x,y=self.parent.get_window_xy_from(self.sponsored_pin.latitude,self.sponsored_pin.longitude,self.parent.zoom)
            with self.marker_canvas:
                Color(1,.55,.05,1)
                Ellipse(pos=(x-dp(10),y-dp(10)),size=(dp(20),dp(20)))
                Color(1,1,1,1)
                Line(points=[x,y+dp(6),x+dp(2),y+dp(1),x+dp(7),y+dp(1),x+dp(3),y-dp(2),
                             x+dp(5),y-dp(7),x,y-dp(4),x-dp(5),y-dp(7),x-dp(3),y-dp(2),
                             x-dp(7),y+dp(1),x-dp(2),y+dp(1),x,y+dp(6)],width=dp(1.2))


class NavigationMap(MapView):
    on_manual_move = None

    def on_touch_move(self, touch):
        if self.collide_point(*touch.pos) and self.on_manual_move:
            self.on_manual_move()
        return super().on_touch_move(touch)


from navapp.ui.home import HomeUI

class NavApp(HomeUI, App):
    title = "NavApp"

    def build(self):
        self.stopping = self.paused = self.syncing = False
        self.follow = True
        self.device_heading = None
        self.map_heading = None
        self.last_route = None
        self.message = ""
        self.cloud_message = "Cloud sync disabled"
        self.location_name = ''
        self.name_point = None
        self.name_requested = True
        self.name_busy = False
        self.name_error = ''
        self.name_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='address')
        self.store = Store(Path(self.user_data_dir) / "navapp.db")
        config_path = Path(__file__).with_name("config.json")
        self.config_data = json.loads(config_path.read_text()) if config_path.exists() else {}
        self.router = RoutingService(self.store.get("routing_url", self.config_data.get("routing_url", "https://router.project-osrm.org")))
        self.geocoder = Geocoder(self.store, self.store.get("geocoding_url", self.config_data.get("geocoding_url", "https://nominatim.openstreetmap.org")))
        self.vm = MapViewModel(self.store, self.router, self.geocoder, self.dispatch_ui, self.refresh)
        from navapp.circle import CircleManager
        circles_url = self.config_data.get('circles_api_url')
        self.circle_manager = CircleManager(self.store,self.dispatch_ui,circles_url,
            self.store.get('device_id'),changed=self.circle_changed) if circles_url else None
        if self.circle_manager and self.circle_manager.active_circle_id:
            try:self.circle_manager.select_circle(self.circle_manager.active_circle_id)
            except Exception:pass
        self._circle_sos_shown=set()
        self._shown_sponsored_pins=set()
        self.gps = AndroidGPS(self.dispatch_ui, self.on_fix, self.set_message)
        self.compass = Compass(self.dispatch_ui, self.on_heading)
        self.android_back = AndroidBack(self.dispatch_ui, lambda: self.on_keyboard(Window, 27))
        self.cloud_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="firebase")
        firebase = self.config_data.get("firebase", {})
        self.cloud = FirebaseSync(self.store, firebase["api_key"], firebase["project_id"]) if all(
            firebase.get(key) for key in ("api_key", "project_id")) else None

        self.follow_session = None
        follow_client = None
        if self.cloud and firebase.get('database_url'):
            from navapp.realtime_follow import RealtimeFollowClient
            follow_client = RealtimeFollowClient(firebase['database_url'], self.cloud,
                firebase.get('functions_region', 'us-central1'))
        if follow_client:
            from navapp.follow import FollowController
            self.follow_session = FollowController(follow_client, self.vm,
                self.dispatch_ui, self.refresh_follow, store=self.store,
                pending_key='follow_pending_stop:firebase',link_client=follow_client)
        theme.select(self.store.get("theme", "system"))
        Window.softinput_mode = "below_target"
        root = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6))
        self.status = StatusBadge(text="")
        self.screens = ScreenManager(transition=NoTransition())
        root.add_widget(self.screens)
        self.build_map()
        self.build_search()
        self.build_history()
        self.build_places()
        self.build_settings()
        from navapp.ui.menu import build_menu
        build_menu(self)
        nav = BoxLayout(size_hint_y=None, height=dp(64), spacing=dp(4))
        self.nav_buttons = {}
        for title, name in (("Home", "search"), ("Route", "map"), ("Menu", "menu")):
            item = NavButton(icon=name, text=title, font_size="10sp")
            item.bind(on_release=lambda _item, name=name: self.show(name))
            self.nav_buttons[name] = item
            nav.add_widget(item)
        root.add_widget(nav)
        Window.bind(on_keyboard=self.on_keyboard)
        Window.bind(size=self.update_android_insets)
        self.show("search")
        self.refresh()
        return root

    def dispatch_ui(self, callback):
        Clock.schedule_once(lambda _dt: callback() if not self.stopping else None, 0)

    def screen(self, name):
        screen = Screen(name=name)
        scroll = ScrollView()
        content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(4), size_hint_y=None)
        content.bind(minimum_height=content.setter("height"))
        scroll.add_widget(content)
        screen.add_widget(scroll)
        self.screens.add_widget(screen)
        return content

    def build_map(self):
        screen = Screen(name="map")
        box = BoxLayout(orientation="vertical", spacing=0)
        header = BoxLayout(size_hint_y=None,height=dp(56),padding=[dp(18),dp(12)],spacing=dp(12))
        title = label('Route',32)
        title.bold = True
        title.font_size = '20sp'
        header.add_widget(title)
        self.map_status = StatusBadge(text='Choose a destination', size_hint_x=None, width=dp(166))
        header.add_widget(self.map_status)
        box.add_widget(header)
        self.progress = ProgressBar(max=100, size_hint_y=None, height=0, opacity=0)
        box.add_widget(self.progress)
        tile_url = self.store.get("tile_url", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
        # MapView's shared downloader may already use a different cache directory.
        # Ensure this map's writable tile destination exists before any requests.
        tile_cache = Path(self.user_data_dir) / "tiles"
        tile_cache.mkdir(parents=True, exist_ok=True)
        self.map = NavigationMap(lat=4.9015, lon=-1.7558, zoom=14,
            map_source=MapSource(url=tile_url, attribution="© OpenStreetMap contributors"),
            cache_dir=str(tile_cache))
        self.map.on_manual_move = lambda: setattr(self, "follow", False)
        self.route_layer = RouteLayer()
        self.map.add_layer(self.route_layer)
        self.destination_marker = None
        self.oriented_map = OrientedMap(self.map)
        map_area = FloatLayout()
        self.oriented_map.pos_hint = {'x':0,'y':0}
        map_area.add_widget(self.oriented_map)
        controls = BoxLayout(size_hint=(1,None),height=dp(48),padding=[dp(12),0],spacing=dp(8),pos_hint={'x':0,'y':.025})
        from navapp.ui.follow import CenterButton, show_follow
        center = CenterButton()
        center.bind(on_release=lambda *_: self.recenter())
        controls.add_widget(center)
        controls.add_widget(button('Meet Up', lambda: show_follow(self,'meet_up'),font_size='11sp'))
        controls.add_widget(button('Follow Me', lambda: show_follow(self,'follow_me'),font_size='11sp'))
        controls.add_widget(button('Circle',self.open_circle,font_size='12sp'))
        north = NeutralAction(text='North up',size_hint_y=None,height=dp(48),bold=True)
        north.bind(on_release=lambda *_:self.north_up())
        controls.add_widget(north)
        map_area.add_widget(controls)
        self.sponsored_banner=button('★ Sponsored stop nearby',self.use_sponsored_pin,
            font_size='12sp',size_hint=(.94,None),height=dp(40),pos_hint={'center_x':.5,'top':.97})
        self.sponsored_banner.tint.rgba=(.88,.48,.04,1)
        self.sponsored_banner.opacity=0
        self.sponsored_banner.disabled=True
        map_area.add_widget(self.sponsored_banner)
        box.add_widget(map_area)
        self.map_box = map_area
        attribution = label('\u00a9 OpenStreetMap contributors \u00b7 Routing: OSRM',22)
        attribution.font_size = '9sp'
        attribution.halign = 'center'
        box.add_widget(attribution)
        panel = BoxLayout(orientation='vertical',size_hint_y=None,padding=dp(16),spacing=dp(8))
        panel.bind(minimum_height=panel.setter('height'))
        self.follow_status = label('', 0)
        self.follow_status.font_size = '11sp'
        panel.add_widget(self.follow_status)
        self.route_summary = label('No route\nChoose a destination to begin.',48)
        self.route_summary.font_size = '13sp'
        panel.add_widget(self.route_summary)
        actions = BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(10))
        self.map_primary = button('Start navigation',self.route_primary)
        self.route_actions = actions
        self.end_route_button = NeutralAction(text='\u00d7  End route',outlined=True,size_hint_y=None,height=dp(44))
        self.end_route_button.edge_color.rgba = (0.90, 0.20, 0.25, 0.85)
        self.end_route_button.edge.width = dp(1.2)
        self.end_route_button.bind(on_release=lambda *_:self.end_navigation())
        actions.add_widget(self.end_route_button)
        panel.add_widget(actions)
        box.add_widget(panel)
        screen.add_widget(box)
        self.screens.add_widget(screen)

    def build_history(self):
        self.history_box = self.screen("history")
        self.render_history()

    def render_history(self):
        from navapp.ui.history import render_history
        render_history(self)

    def delete_history(self, query=None):
        self.store.delete_history(query)
        self.render_history()

    def build_places(self):
        self.places_box = self.screen("places")
        self.render_places()

    def render_places(self):
        from navapp.ui.places import render_places
        render_places(self)

    def save_place(self):
        try:
            if self.vm.location is None:
                raise ValueError("Wait for a GPS location first")
            self.store.save_place(self.place_name.text, self.vm.location.point)
            self.place_name.text = ""
            self.render_places()
            self.set_message("Place saved on this device")
        except Exception as error:
            self.set_message(str(error))

    def build_settings(self):
        from navapp.ui.settings import build_settings
        build_settings(self)

    def back_button(self):
        from navapp.ui.navigation import BackButton
        control = BackButton()
        control.bind(on_release=lambda *_: self.go_back())
        return control

    def go_back(self):
        history = getattr(self, 'page_history', [])
        if history:
            self.show(history.pop(), remember=False)

    def show(self, name, remember=True):
        if self.screens.current == name:
            return
        nested = {'places', 'history', 'settings'}
        if remember:
            current = self.screens.current
            if name in nested:
                history = getattr(self, 'page_history', []) if current in nested else []
                self.page_history = (history + [current if current in nested else 'menu'])[-20:]
            else:
                self.page_history = []
        if name == "history":
            self.render_history()
        elif name == "places":
            self.render_places()
        # NoTransition still removes the outgoing canvas on a later clock tick.
        # Hide it synchronously so transparent screens can never overlap.
        self.screens.transition.stop()
        for screen in self.screens.screens:
            screen.opacity = 1 if screen.name == name else 0
        self.screens.current = name
        if name == 'map':
            self.refresh()
        for key, item in getattr(self, "nav_buttons", {}).items():
            item.active = key == ("menu" if name in ("places","history","settings") else name)

    def use_query(self, query, name=None):
        self.destination_input.text = name or query
        self.destination_selection = (name or query, query)
        self.show("search")

    def search(self):
        if self.follow_session and self.follow_session.role == 'follower':
            self.follow_session.stop()
        self.message = ""
        self.destination_input.focus = False
        selection = getattr(self, "destination_selection", None)
        query = selection[1] if selection and selection[0] == self.destination_input.text else self.destination_input.text
        self.vm.request_destination(query, preview=False)
        if self.vm.loading:
            self.show("map")

    def format_distance(self, meters):
        if self.store.get('units','km') == 'mi':
            return f"{meters * 3.28084:.0f} ft" if meters < 160.9344 else f"{meters / 1609.344:.2f} mi"
        return f"{meters:.0f} m" if meters < 1000 else f"{meters / 1000:.2f} km"

    def format_duration(self, seconds):
        return 'under 1 min' if seconds < 60 else f"about {round(seconds / 60)} min"

    def route_primary(self):
        # Always resolve the current field, even when another route is active.
        if not self.vm.loading:
            self.search()

    def set_theme(self, mode):
        self.store.set('theme', mode)
        theme.select(mode)
        self.update_android_insets()

    def set_units(self, units):
        self.store.set('units', units)
        self.refresh()

    def set_preview_location(self):
        try:
            point = parse_coordinates(self.preview_origin.text)
            if point is None:
                raise ValueError("Enter latitude, longitude")
            self.on_fix(Fix(point, accuracy=5))
        except ValueError as error:
            self.set_message(str(error))

    def on_fix(self, fix):
        self.message = ""
        if self.follow_session: self.follow_session.on_fix(fix)
        self.vm.update_location(fix)
        if self.circle_manager:
            route=self.vm.route.points if self.vm.session_id and self.vm.route and not self.vm.dynamic else None
            self.circle_manager.on_location(fix,self.vm.last_off_route,route)
        if self.name_requested:
            self.resolve_location_name()

    def open_circle(self):
        if not self.circle_manager:
            self.set_message('Set circles_api_url in the private app config to connect circle safety.')
            return
        from navapp.ui.circle import show_circle
        show_circle(self)

    def circle_changed(self,event=None):
        if event:
            kind=event.get('type')
            if kind=='sos' and event.get('device_id')!=getattr(self,'store',None).get('device_id'):
                identifier=event.get('id')
                if identifier and identifier not in self._circle_sos_shown:
                    self._circle_sos_shown.add(identifier)
                    from navapp.ui.circle import show_sos_received
                    show_sos_received(self,event)
                self.message=f"Circle SOS from {event.get('device_name','a member')}"
            elif kind=='trip_arrived':
                self.message=f"{event.get('device_name','A circle member')} arrived at {event.get('destination_label','their destination')}."
            elif kind=='trip_stalled':
                self.message=f"{event.get('device_name','A circle member')} has been stationary for 20 minutes."
            elif kind=='off_route':
                self.message=f"{event.get('device_name','A circle member')} may be off route."
            elif kind=='sos_acknowledged':
                self.message='A circle member acknowledged the SOS.'
            elif kind=='sos_delivery_failed':
                self.message=event.get('message','An offline SOS could not be sent.')
        if hasattr(self,'status') and not self.stopping:
            self.refresh()

    def use_sponsored_pin(self):
        manager=self.circle_manager
        if not manager or not manager.pins or not self.vm.route or not self.vm.destination or not self.vm.location:
            return
        pin=manager.pins[0]
        from navapp.models import Point
        manager.record_impression(pin['pin_id'],detoured=True)
        self.vm.request_route_via(self.vm.location.point,Point(pin['latitude'],pin['longitude']),self.vm.destination)
        self.set_message('Adding sponsored stop to route…')

    def resolve_location_name(self):
        if self.name_busy or not self.vm.location or self.stopping:
            return
        self.name_requested = False
        self.name_busy = True
        self.name_error = ''
        self.refresh()
        point = self.vm.location.point
        endpoint = self.geocoder.base_url
        future = self.name_worker.submit(self.geocoder.reverse, point)
        def complete():
            self.name_busy = False
            try:
                name = future.result()
                if self.vm.location and distance(point, self.vm.location.point) <= 50 and endpoint == self.geocoder.base_url:
                    self.location_name, self.name_point = name, point
            except Exception:
                self.name_error = 'Place name unavailable. Check internet and tap Use current location to retry.'
            self.refresh()
            if self.name_requested:
                self.resolve_location_name()
        future.add_done_callback(lambda _: self.dispatch_ui(complete))

    def on_heading(self, heading):
        self.device_heading = heading
        self.route_layer.heading = heading
        if self.screens.current == 'map':
            self.route_layer.reposition()

    def fit_route(self):
        points = self.vm.route.points if self.vm.route else ()
        if not points:
            return
        self.follow = False
        self.oriented_map.heading = 0
        self.map_heading = None
        south,north = min(p.latitude for p in points),max(p.latitude for p in points)
        west,east = min(p.longitude for p in points),max(p.longitude for p in points)
        source = self.map.map_source
        width = max(dp(80),self.oriented_map.width-dp(80))
        height = max(dp(80),self.oriented_map.height-dp(160))
        for zoom in range(min(18,source.max_zoom),source.min_zoom-1,-1):
            if (abs(source.get_x(zoom,east)-source.get_x(zoom,west)) <= width and
                    abs(source.get_y(zoom,north)-source.get_y(zoom,south)) <= height):
                break
        self.map.zoom = zoom
        self.map.center_on((south+north)/2,(west+east)/2)
        self.route_layer.reposition()

    def north_up(self):
        self.follow = False
        self.map_heading = None
        self.oriented_map.heading = 0

    def recenter(self):
        self._last_map_center = None
        self.follow = True
        self.refresh()

    def refresh_follow(self):
        session=self.follow_session
        if not session: return
        self.follow_status.text=session.status
        self.follow_status.height=dp(28) if session.role or session.link_session or session.pending_stop or session.busy else 0
        self.route_layer.target=session.target
        self.route_layer.host_points=session.host_route
        self.route_layer.viewer_routes=session.viewer_routes
        self.refresh()
        if hasattr(self,'follow_dialog_refresh'): self.follow_dialog_refresh()

    def end_navigation(self):
        if self.follow_session and self.follow_session.role == 'follower':
            self.follow_session.stop()
        elif self.follow_session and self.follow_session.link_session and self.follow_session.link_session.get('mode','meet_up')=='meet_up':
            self.follow_session.stop_link()
        try:
            if self.circle_manager and self.circle_manager.active_trip:
                self.circle_manager.cancel_trip()
            self.vm.end_navigation()
            self.set_message("Navigation ended")
        except Exception as error:
            self.set_message("Could not save session: " + str(error))

    def set_message(self, message):
        self.message = message
        self.refresh()

    def refresh(self):
        if not hasattr(self, "status") or self.stopping:
            return
        vm = self.vm
        if vm.error:
            text = vm.error
        elif vm.loading:
            text = "Finding route…"
        elif self.message:
            text = self.message
        elif vm.route:
            text = f"{self.format_distance(vm.remaining)} {'route preview' if vm.preview else 'remaining'} · {self.format_duration(vm.eta)}"
        else:
            text = "Ready to navigate" if vm.location else "Waiting for location"
        self.status.text = text
        if hasattr(self,"map_primary"):
            self.map_primary.disabled = not vm.preview
            if vm.preview and self.map_primary.parent is None:
                self.route_actions.add_widget(self.map_primary,index=1)
            elif not vm.preview and self.map_primary.parent:
                self.route_actions.remove_widget(self.map_primary)
            self.map_primary.text = "Start" if vm.preview else "Navigating" if vm.session_id else "No route"
        if hasattr(self, 'progress'):
            self.progress.value = max(0,min(100,100*(1-vm.remaining/vm.route.distance))) if vm.route and vm.route.distance and not vm.preview else 0
        if hasattr(self, "map_status"):
            self.map_status.text = 'Route unavailable' if vm.error else 'Finding route' if vm.loading else 'Ready to navigate' if vm.preview else 'Navigating' if vm.session_id or (vm.dynamic and vm.route) else 'Choose a destination'
            self.route_summary.text = (text + '\nTotal: ' + self.format_distance(vm.route.distance) + ' | ' + self.format_duration(vm.route.duration)) if vm.route and not vm.error else text if vm.loading or vm.error else 'No route\nChoose a destination to begin.'
            self.end_route_button.disabled = not bool(vm.route)
        if hasattr(self, "route_action"):
            self.route_action.disabled = vm.loading
            self.route_action.text = "Starting route..." if vm.loading else "Start route"
        if not hasattr(self, "map"):
            return
        if vm.location:
            point = vm.location.point
            named = self.name_point is not None and distance(point, self.name_point) <= 50
            location_text = self.location_name if named else ("Finding location name..." if self.name_busy else self.name_error or "Tap Use current location to find the place name")
            self.origin_label.text = location_text
            self.origin_label.height = max(dp(64), self.origin_label.texture_size[1] + dp(12))
        self.route_layer.points = vm.route_points
        self.route_layer.fix = vm.location
        self.route_layer.heading = self.device_heading
        if self.circle_manager and vm.route and vm.session_id and self.circle_manager.pins:
            pin=self.circle_manager.pins[0]
            if pin['pin_id'] not in self._shown_sponsored_pins:
                self._shown_sponsored_pins.add(pin['pin_id'])
                self.circle_manager.record_impression(pin['pin_id'],detoured=False)
            self.route_layer.sponsored_pin=Point(pin['latitude'],pin['longitude'])
            self.sponsored_banner.text=f"★ Sponsored: {pin['label']} · {max(1,round((pin.get('detour_seconds') or 180)/60))} min detour"
            self.sponsored_banner.opacity=1
            self.sponsored_banner.disabled=False
        else:
            self.route_layer.sponsored_pin=None
            if hasattr(self,'sponsored_banner'):
                self.sponsored_banner.opacity=0
                self.sponsored_banner.disabled=True
        if not vm.destination and self.destination_marker:
            self.map.remove_marker(self.destination_marker)
            self.destination_marker = None
        if self.screens.current != 'map':
            return
        if vm.route is not getattr(self, '_framed_route', None):
            self._framed_route = vm.route
            if vm.route:
                self.fit_route()
        if vm.location and self.follow:
            center = (point.latitude, point.longitude)
            if getattr(self, '_last_map_center', None) != center:
                self.map.center_on(*center)
                self._last_map_center = center
        if vm.destination:
            if self.destination_marker is None:
                self.destination_marker = MapMarker(lat=vm.destination.latitude, lon=vm.destination.longitude)
                self.map.add_marker(self.destination_marker)
            self.destination_marker.lat, self.destination_marker.lon = vm.destination.latitude, vm.destination.longitude
        elif self.destination_marker:
            self.map.remove_marker(self.destination_marker)
            self.destination_marker = None
        self.route_layer.points = vm.route_points
        self.route_layer.fix = vm.location
        self.route_layer.heading = self.device_heading
        if self.follow and len(vm.route_points) >= 2:
            first = vm.route_points[0]
            following = next((p for p in vm.route_points[1:] if p != first), None)
            if following:
                self.map_heading = smooth_heading(self.map_heading, bearing(first, following))
                self.oriented_map.heading = self.map_heading
        elif not vm.route_points:
            self.oriented_map.heading = 0
            self.map_heading = None
        self.route_layer.reposition()

    def set_cloud_enabled(self, value):
        self.store.set("cloud_enabled", value)
        self.cloud_message = "Cloud sync enabled" if value else "Cloud sync disabled"
        if value:
            self.sync_cloud()
        self.refresh()

    def sync_cloud(self, *_args):
        if self.stopping or self.paused or self.syncing:
            return
        if not self.cloud or not self.store.get("cloud_enabled", False):
            self.cloud_message = "Enable configured Firebase sync in Settings to share places."
            self.refresh()
            return
        self.syncing = True
        future = self.cloud_worker.submit(self.cloud.sync)
        future.add_done_callback(lambda result: self.dispatch_ui(lambda: self.cloud_finished(result)))

    def cloud_finished(self, future):
        self.syncing = False
        try:
            count = future.result()
            self.cloud_message = f"Cloud connected · {count} records synced"
            if self.screens.current == "places":
                self.render_places()
        except Exception as error:
            logging.exception("Cloud sync failed")
            self.cloud_message = "Cloud sync failed; changes kept for retry. " + str(error)
        self.refresh()

    def update_android_insets(self, *_args):
        if platform != "android":
            return
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def read_insets():
            try:
                activity = autoclass("org.kivy.android.PythonActivity").mActivity
                api = autoclass("android.os.Build$VERSION").SDK_INT
                if api >= 30:
                    controller = activity.getWindow().getInsetsController()
                    if controller:
                        controller.setSystemBarsAppearance(0 if theme.dark else 24, 24)
                if api < 35:
                    return
                decor = activity.getWindow().getDecorView()
                window_insets = decor.getRootWindowInsets()
                if window_insets is None:
                    return
                types = autoclass("android.view.WindowInsets$Type")
                edges = window_insets.getInsets(types.systemBars() | types.displayCutout())
                padding = [dp(8) + value for value in
                           (edges.left, edges.top, edges.right, edges.bottom)]
                self.dispatch_ui(lambda: setattr(self.root, "padding", padding))
            except Exception:
                logging.exception("Could not read Android system-bar insets")

        read_insets()

    def on_start(self):
        self.update_android_insets()
        self.android_back.start()
        self.compass.start()
        self.gps.start()
        if self.follow_session:
            self.follow_event = Clock.schedule_interval(self.follow_session.tick, 5)
        if self.circle_manager:
            self.circle_event = Clock.schedule_interval(self.circle_manager.poll,5)
        self.sync_event = Clock.schedule_interval(self.sync_cloud, 15)
        self.sync_cloud()

    def on_pause(self):
        self.paused = True
        if self.follow_session: self.follow_session.pause()
        if self.circle_manager: self.circle_manager.pause()
        self.compass.stop()
        self.gps.stop()
        return True

    def on_resume(self):
        self.paused = False
        if self.follow_session: self.follow_session.resume()
        if self.circle_manager: self.circle_manager.resume()
        theme.select(self.store.get("theme", "system"))
        self.compass.start()
        self.update_android_insets()
        self.gps.start()
        self.sync_cloud()

    def on_stop(self):
        if self.follow_session: self.follow_session.close()
        if self.circle_manager: self.circle_manager.close()
        if hasattr(self, "follow_event"): self.follow_event.cancel()
        self.stopping = True
        self.android_back.stop()
        self.compass.stop()
        self.gps.stop()
        self.vm.close()
        if hasattr(self, "sync_event"):
            self.sync_event.cancel()
        if hasattr(self, "circle_event"):
            self.circle_event.cancel()
        self.cloud_worker.shutdown(wait=False, cancel_futures=True)
        self.name_worker.shutdown(wait=False, cancel_futures=True)
        # Workers may still be finishing bounded HTTP calls using Store.
        # SQLite commits each transaction; process exit closes the connection.
        Window.unbind(on_keyboard=self.on_keyboard)
        Window.unbind(size=self.update_android_insets)

    def on_keyboard(self, _window, key, *_args):
        if key == 27:
            focused = next((widget for widget in self.root.walk() if isinstance(widget, TextInput) and widget.focus), None)
            if focused:
                focused.focus = False
                return True
        if key == 27 and getattr(self, 'page_history', []):
            self.go_back()
            return True
        if key == 27 and platform == "android":
            # Android root Back backgrounds the task; avoid tearing down SDL's
            # native window while Android's rendering threads still use it.
            from android.runnable import run_on_ui_thread
            from jnius import autoclass
            @run_on_ui_thread
            def background():
                autoclass("org.kivy.android.PythonActivity").mActivity.moveTaskToBack(True)
            background()
            return True
        return False


if __name__ == "__main__":
    NavApp().run()
