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
from kivy.graphics import Color, Ellipse, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.checkbox import CheckBox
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
from navapp.migration import import_legacy
from navapp.models import Point, Fix, parse_coordinates
from navapp.services import RoutingService, Geocoder, secure_url
from navapp.storage import Store
from navapp.viewmodel import MapViewModel

tile_downloader.USER_AGENT = "NavApp-Python/1.0 (Android navigation)"


class RouteLayer(MapLayer):
    points = ()
    fix = None
    heading = None

    def reposition(self):
        self.canvas.clear()
        if not self.parent:
            return
        coordinates = []
        for point in self.points:
            coordinates.extend(self.parent.get_window_xy_from(point.latitude, point.longitude, self.parent.zoom))
        with self.canvas:
            if len(coordinates) >= 4:
                Color(0.08, 0.48, 0.96, 0.95)
                Line(points=coordinates, width=dp(3))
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
        self.gps = AndroidGPS(self.dispatch_ui, self.on_fix, self.set_message)
        self.compass = Compass(self.dispatch_ui, self.on_heading)
        self.android_back = AndroidBack(self.dispatch_ui, lambda: self.on_keyboard(Window, 27))
        self.cloud_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="firebase")
        firebase = self.config_data.get("firebase", {})
        self.cloud = FirebaseSync(self.store, firebase["api_key"], firebase["project_id"]) if all(
            firebase.get(key) for key in ("api_key", "project_id")) else None

        theme.select(self.store.get("theme", "system"))
        Window.softinput_mode = "below_target"
        root = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6))
        self.status = label("", 42)
        self.screens = ScreenManager(transition=NoTransition())
        root.add_widget(self.screens)
        self.build_map()
        self.build_search()
        self.build_history()
        self.build_places()
        self.build_settings()
        menu = self.screen("menu")
        menu.add_widget(label("Menu",48))
        for title, target in (("Places","places"),("History","history"),("Settings","settings")):
            menu.add_widget(button(title,lambda target=target:self.show(target)))
        nav = BoxLayout(size_hint_y=None, height=dp(64), spacing=dp(4))
        self.nav_buttons = {}
        for title, name in (("HOME", "search"), ("ROUTE", "map"), ("MENU", "menu")):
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
        box = BoxLayout(orientation="vertical", spacing=dp(5))
        self.map_status = label("Explore the map", 48)
        box.add_widget(self.map_status)
        self.progress = ProgressBar(max=100, size_hint_y=None, height=dp(5))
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
        box.add_widget(self.oriented_map)
        self.map_box = box
        box.add_widget(label("© OpenStreetMap contributors · Routing: OSRM", 24))
        actions = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(5))
        actions.add_widget(button("Follow me", self.recenter))
        actions.add_widget(button("North up", self.north_up))
        self.map_primary = button("Start navigation",self.route_primary)
        actions.add_widget(self.map_primary)
        actions.add_widget(button("End route", self.end_navigation))
        box.add_widget(actions)
        screen.add_widget(box)
        self.screens.add_widget(screen)

    def build_history(self):
        self.history_box = self.screen("history")
        self.render_history()

    def render_history(self):
        box = self.history_box
        box.clear_widgets()
        box.add_widget(label("Your journeys", 52))
        if not self.store.history():
            box.add_widget(label("Your recent destinations will appear here.", 72))
        with self.store.lock:
            entries = list(self.store.db.execute("SELECT query,ts FROM history ORDER BY ts DESC"))
        last_day = None
        for query, stamp in entries:
            date = datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone()
            day = date.strftime('%d %b %Y')
            if day != last_day:
                box.add_widget(label(day, 30))
                last_day = day
            row = Card(size_hint_y=None, height=dp(64), padding=dp(8), spacing=dp(8))
            row.add_widget(button(date.strftime("%H:%M") + "  " + query, lambda value=query: self.use_query(value), font_size="13sp"))
            row.add_widget(button("Delete", lambda value=query: self.delete_history(value), size_hint_x=0.25))
            box.add_widget(row)
        box.add_widget(button("Clear history", self.delete_history))

    def delete_history(self, query=None):
        self.store.delete_history(query)
        self.render_history()

    def build_places(self):
        self.places_box = self.screen("places")
        self.render_places()

    def render_places(self):
        box = self.places_box
        box.clear_widgets()
        box.add_widget(label("Your places", 52))
        if not self.store.places():
            box.add_widget(label("Keep the places you love close. Save your current location below.", 72))
        self.place_name = TextInput(hint_text="Name for your current location", multiline=False,
                                    size_hint_y=None, height=dp(48))
        box.add_widget(self.place_name)
        box.add_widget(button("Save current location", self.save_place))
        box.add_widget(button("Refresh shared places", self.sync_cloud))
        for place in self.store.places():
            query = f"{place['latitude']}, {place['longitude']}"
            card = Card(orientation='vertical',padding=dp(12),spacing=dp(6),size_hint_y=None,height=dp(110))
            detail = self.format_distance(distance(self.vm.location.point, Point(place['latitude'],place['longitude']))) + ' away' if self.vm.location else 'Saved location'
            card.add_widget(label(detail,24))
            card.add_widget(button(place["name"], lambda value=query, name=place["name"]: self.use_query(value, name)))
            box.add_widget(card)

    def save_place(self):
        try:
            if self.vm.location is None:
                raise ValueError("Wait for a GPS location first")
            self.store.save_place(self.place_name.text, self.vm.location.point)
            self.render_places()
            self.set_message("Place saved on this device")
        except Exception as error:
            self.set_message(str(error))

    def build_settings(self):
        box = self.screen("settings")
        box.add_widget(label("Make it yours", 52))
        box.add_widget(label("APPEARANCE", 28))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        for mode in ('light','dark','system'):
            row.add_widget(button(mode.title(),lambda mode=mode:self.set_theme(mode)))
        box.add_widget(row)
        box.add_widget(label("DISTANCE UNITS", 28))
        row = BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(8))
        for unit in ('km','mi'):
            row.add_widget(button(unit,lambda unit=unit:self.set_units(unit)))
        box.add_widget(row)
        box.add_widget(label("NAVIGATION & PRIVACY", 32))
        box.add_widget(label("Driving routes ? shortest available route. Location updates pause when the app is in the background.", 70))
        row = BoxLayout(size_hint_y=None, height=dp(48))
        row.add_widget(label("Reroute when off route"))
        auto = CheckBox(active=self.store.get("auto_reroute", True), size_hint_x=0.2)
        self.auto_reroute_checkbox = auto
        auto.bind(active=lambda _obj, value: self.store.set("auto_reroute", value))
        row.add_widget(auto)
        box.add_widget(row)
        row = BoxLayout(size_hint_y=None, height=dp(48))
        row.add_widget(label("Sync routes, GPS logs and places to Firebase", 48))
        sync = CheckBox(active=self.store.get("cloud_enabled", False), size_hint_x=0.2,
                        disabled=self.cloud is None)
        sync.bind(active=lambda _obj, value: self.set_cloud_enabled(value))
        row.add_widget(sync)
        box.add_widget(row)
        self.cloud_status = label("", 60)
        box.add_widget(self.cloud_status)
        box.add_widget(label("ADVANCED SERVICES (HTTPS)", 32))
        self.routing_input = TextInput(text=self.router.base_url, multiline=False, size_hint_y=None, height=dp(48))
        self.geocoding_input = TextInput(text=self.geocoder.base_url, multiline=False, size_hint_y=None, height=dp(48))
        self.tile_input = TextInput(text=self.map.map_source.url, multiline=False, size_hint_y=None, height=dp(48))
        for title, widget in (("Driving routes", self.routing_input), ("Place search", self.geocoding_input), ("Map tiles", self.tile_input)):
            box.add_widget(label(title, 28))
            box.add_widget(widget)
        box.add_widget(button("Save service endpoints", self.save_endpoints))
        box.add_widget(label("Import Java search history and settings", 40))
        self.legacy_input = TextInput(hint_text="Paste exported JSON, or leave empty to use a staged export",
                                     size_hint_y=None, height=dp(100))
        box.add_widget(self.legacy_input)
        box.add_widget(button("Import Java history and settings", self.import_java_data))
        box.add_widget(label("NavApp 1.0.0 ? OpenStreetMap / OSRM. Cloud sync is optional and uploads routes and location logs only when enabled.", 90))
        box.add_widget(label("Help: enable precise location, search a destination, then open Map. "
                             "Drag to browse; Follow me resumes tracking. GPS pauses while the app is in the background. "
                             "Internet is needed for new routes and map tiles.", 130))

    def import_java_data(self):
        try:
            raw = self.legacy_input.text.strip()
            if not raw:
                source = Path(self.user_data_dir) / "legacy-import.json"
                if source.stat().st_size > 256_000:
                    raise ValueError("Legacy export is too large")
                raw = source.read_text(encoding="utf-8")
            count = import_legacy(self.store, raw)
            self.auto_reroute_checkbox.active = self.store.get("auto_reroute", True)
            self.render_history()
            self.set_message(f"Import complete: {count} history entries processed; newer data preserved")
        except FileNotFoundError:
            self.set_message("Paste an export or stage one with tools/export_java_data.py first")
        except (ValueError, OSError) as error:
            self.set_message("Import failed: " + str(error))

    def save_endpoints(self):
        try:
            route_url, geocode_url, tile_url = [secure_url(widget.text.strip()) for widget in (
                self.routing_input, self.geocoding_input, self.tile_input)]
            if not all(key in tile_url for key in ("{z}", "{x}", "{y}")):
                raise ValueError("Tile URL needs {z}, {x} and {y}")
            for key, value in (("routing_url", route_url), ("geocoding_url", geocode_url), ("tile_url", tile_url)):
                self.store.set(key, value)
            self.router.base_url = route_url
            self.geocoder.base_url = geocode_url
            self.map.map_source = MapSource(url=tile_url, attribution="© OpenStreetMap contributors")
            self.set_message("Service endpoints saved")
        except ValueError as error:
            self.set_message(str(error))

    def show(self, name):
        if name == "history":
            self.render_history()
        elif name == "places":
            self.render_places()
        self.screens.current = name
        for key, item in getattr(self, "nav_buttons", {}).items():
            item.opacity = 1 if key == ("menu" if name in ("places","history","settings") else name) else .6

    def use_query(self, query, name=None):
        self.destination_input.text = name or query
        self.destination_selection = (name or query, query)
        self.show("search")

    def search(self):
        self.message = ""
        self.destination_input.focus = False
        selection = getattr(self, "destination_selection", None)
        query = selection[1] if selection and selection[0] == self.destination_input.text else self.destination_input.text
        self.vm.request_destination(query, preview=True)
        if self.vm.loading:
            self.show("map")

    def format_distance(self, meters):
        return f"{meters / 1609.344:.2f} mi" if self.store.get('units','km') == 'mi' else f"{meters / 1000:.2f} km"

    def route_primary(self):
        if self.vm.preview:
            try:
                self.vm.start_navigation()
                self.show('map')
            except Exception as error:
                self.set_message(str(error))
        elif self.vm.session_id:
            self.show('map')
        else:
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
        self.vm.update_location(fix)
        if self.name_requested:
            self.resolve_location_name()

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
        self.route_layer.reposition()

    def north_up(self):
        self.follow = False
        self.map_heading = None
        self.oriented_map.heading = 0

    def recenter(self):
        self.follow = True
        self.refresh()

    def end_navigation(self):
        try:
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
            text = f"{self.format_distance(vm.remaining)} {'route preview' if vm.preview else 'remaining'} · about {max(1, round(vm.eta / 60))} min"
        else:
            text = "Ready to navigate" if vm.location else "Waiting for location"
        self.status.text = text
        if hasattr(self,"map_primary"):
            self.map_primary.disabled = not vm.preview
            self.map_primary.text = "Start" if vm.preview else "Navigating" if vm.session_id else "No route"
        if hasattr(self, 'progress'):
            self.progress.value = max(0,min(100,100*(1-vm.remaining/vm.route.distance))) if vm.route and vm.route.distance and not vm.preview else 0
        if hasattr(self, "map_status"):
            self.map_status.text = text
        if hasattr(self, "route_action"):
            self.route_action.disabled = vm.loading
            self.route_action.text = "Finding route?" if vm.loading else ("Start navigation" if vm.preview else ("View navigation" if vm.session_id else "Preview driving route"))
        if hasattr(self, "cloud_status"):
            self.cloud_status.text = self.cloud_message if self.cloud else "Firebase is not configured; data stays on this device."
        if not hasattr(self, "map"):
            return
        if vm.location:
            point = vm.location.point
            named = self.name_point is not None and distance(point, self.name_point) <= 50
            location_text = self.location_name if named else ("Finding location name..." if self.name_busy else self.name_error or "Tap Use current location to find the place name")
            self.origin_label.text = f"Current location: {location_text}\nAccuracy: {vm.location.accuracy:.0f} m"
            self.origin_label.height = max(dp(64), self.origin_label.texture_size[1] + dp(12))
            if self.follow:
                self.map.center_on(point.latitude, point.longitude)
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
        self.sync_event = Clock.schedule_interval(self.sync_cloud, 15)
        self.sync_cloud()

    def on_pause(self):
        self.paused = True
        self.compass.stop()
        self.gps.stop()
        return True

    def on_resume(self):
        self.paused = False
        theme.select(self.store.get("theme", "system"))
        self.compass.start()
        self.update_android_insets()
        self.gps.start()
        self.sync_cloud()

    def on_stop(self):
        self.stopping = True
        self.android_back.stop()
        self.compass.stop()
        self.gps.stop()
        self.vm.close()
        if hasattr(self, "sync_event"):
            self.sync_event.cancel()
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
        if key == 27 and self.screens.current in ("places", "history", "settings"):
            self.show("menu")
            return True
        if key == 27 and self.screens.current != "search":
            self.show("search")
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
