"""Run explicitly with a graphical desktop; uses fake routing and no tile requests."""
import sys
import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import NavApp
from kivy.clock import Clock
from kivy.core.window import Window
from kivy_garden.mapview.downloader import Downloader
from navapp.models import Route, Point


class SmokeApp(NavApp):
    failure = None

    @property
    def user_data_dir(self):
        return self.temp_dir

    def on_start(self):
        assert Path(self.map.cache_dir).is_dir(), "Map tile cache must exist on first launch"
        Window.size = (420, 800)
        self.geocoder.reverse = lambda point: "Test address"
        self.vm.router.route = lambda a, b: Route((a, Point(4.899, -1.755), b), 950, 180)
        self.preview_origin.text = "4.9015, -1.7558"
        self.set_preview_location()
        self.destination_input.text = "4.895, -1.752"
        self.search()
        self.attempts = 0
        Clock.schedule_interval(self.check, 0.1)

    def check(self, _dt):
        self.attempts += 1
        if self.vm.loading and self.attempts < 100:
            return
        try:
            from types import SimpleNamespace
            from navapp.ui.follow import show_follow
            original_follow = self.follow_session
            try:
                for role in (None, 'host', 'follower'):
                    self.follow_session = SimpleNamespace(role=role, status='Connected', busy=False,
                        link_session=None, can_generate_link=True,
                        generate_link=lambda *_:None, stop_link=lambda:None, stop=lambda:None)
                    popup=show_follow(self)
                    texts=[getattr(widget,'text','') for widget in popup.walk()]
                    assert ('Stop Following' if role == 'follower' else 'Generate Private Link') in texts
                    popup.dismiss()
            finally:
                self.follow_session=original_follow
            assert self.vm.route is not None, self.status.text
            from navapp.ui.typography import FONT
            assert self.destination_input.font_name == FONT
            assert self.place_name.font_name == FONT
            assert self.origin_label.font_name == FONT
            assert not self.vm.preview and self.vm.session_id is not None
            with patch.object(self.vm, 'request_destination') as request:
                self.destination_input.text = 'Different destination'
                self.route_primary()
                request.assert_called_once_with('Different destination', preview=False)
            self.show("map")
            assert self.vm.session_id is not None and not self.vm.preview
            assert len(self.route_layer.points) >= 2
            self.follow_session.host_route=(Point(4.9015,-1.7558),Point(4.899,-1.756),Point(4.895,-1.752))
            self.refresh_follow()
            self.follow_session.viewer_routes={"viewer":self.vm.route.points}
            self.refresh_follow()
            assert self.route_layer.viewer_routes
            self.route_layer.reposition()
            assert len(self.route_layer.host_points)==3
            self.follow_session.host_route=()
            self.refresh_follow()
            assert not self.route_layer.host_points
            assert self.destination_marker is not None
            self.map_box.do_layout()
            self.oriented_map.layout_map()
            for angle in (0, 45, 90, 180, 359):
                self.oriented_map.heading = angle
                center = self.oriented_map.transform.to_parent(*self.map.center)
                assert abs(center[0] - self.oriented_map.center_x) < 1
                assert abs(center[1] - self.oriented_map.center_y) < 1
            for target in ('menu', 'search', 'map', 'menu', 'map'):
                self.show(target)
                assert all(screen.opacity == (1 if screen.name == target else 0)
                           for screen in self.screens.screens)
            self.north_up()
            assert self.oriented_map.heading == 0
            self.on_heading(90)
            assert self.route_layer.heading == 90
            assert not hasattr(self, 'routing_input')
            assert not hasattr(self, 'legacy_input')
            self.auto_reroute_checkbox.active = False
            assert self.store.get('auto_reroute') is False
            self.auto_reroute_checkbox.active = True
            for name in ("history", "places", "settings", "search", "map"):
                self.show(name)
            assert not self.page_history
            self.show('menu')
            self.show('settings')
            assert self.on_keyboard(Window, 27) is True
            assert self.screens.current == 'menu'
            self.show('menu')
            self.show('places')
            self.go_back()
            assert self.screens.current == 'menu'
            assert self.oriented_map.parent is self.map_box
            assert set(self.nav_buttons) == {"search","map","menu"}
            self.destination_input.text = "4.895"
            assert len(self.suggestions.children) >= 1
            self.destination_input.text = ""
            from navapp.ui.theme import theme
            for mode in ('light','dark','system'):
                self.set_theme(mode)
                assert self.store.get('theme') == mode
                assert tuple(self.destination_input.foreground_color) == theme.ink
            self.set_units('mi')
            assert 'mi' in self.format_distance(1609.344)
            self.set_units('km')
            assert self.suggestions.height == 0
            self.place_name.text = "Test place"
            self.save_place()
            assert len(self.store.places()) == 1
            assert len(self.store.history()) == 1
            self.on_pause()
            assert self.vm.session_id is not None
            self.end_navigation()
            assert self.vm.session_id is None
            assert self.destination_marker is None
            print("UI_SMOKE_OK: screens, route rendering, history, places, pause and end navigation")
        except BaseException as error:
            self.failure = error
            traceback.print_exc()
        finally:
            self.stop()
        return False


with tempfile.TemporaryDirectory() as temp, patch.object(Downloader, "download_tile"):
    app = SmokeApp()
    app.temp_dir = temp
    try:
        app.run()
    finally:
        app.vm.close()
        app.vm.executor.shutdown(wait=True)
        app.cloud_worker.shutdown(wait=True)
        app.name_worker.shutdown(wait=True)
        app.store.close()
    if app.failure:
        raise SystemExit(1)
