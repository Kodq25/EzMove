"""Android permission and lifecycle boundary. All callbacks enter the Kivy thread."""
from .models import Fix, Point


class AndroidGPS:
    def __init__(self, dispatch, location, status):
        self.dispatch, self.location, self.status = dispatch, location, status
        self.running = self.wanted = False
        self.backend = None

    def start(self):
        from kivy.utils import platform
        self.wanted = True
        if platform != "android":
            self.status("Desktop preview: enter an origin as latitude, longitude.")
            return
        from android.permissions import Permission, check_permission, request_permissions
        if check_permission(Permission.ACCESS_FINE_LOCATION):
            self._start()
        else:
            request_permissions([Permission.ACCESS_FINE_LOCATION, Permission.ACCESS_COARSE_LOCATION],
                                lambda permissions, results: self.dispatch(lambda: self._permission(results)))

    def _permission(self, results):
        if not self.wanted:
            return
        if results and all(results):
            self._start()
        else:
            self.status("Precise location permission is required for navigation. Enable it in Android settings.")

    def _start(self):
        if self.running or not self.wanted:
            return
        try:
            from .android_location import create_backend
            if self.backend is None:
                self.backend = create_backend()
            gps = self.backend
            gps.configure(on_location=self._location,
                          on_status=lambda kind, message: self.dispatch(lambda: self.status(str(message))))
            # Stationary hosts still need fresh fixes for live sharing.
            gps.start(minTime=2000, minDistance=0)
            self.running = True
            self.status("Waiting for GPS fix. Check that device location is enabled.")
        except Exception as error:
            self.status("GPS unavailable: " + str(error))

    def _location(self, **values):
        try:
            bearing = float(values["bearing"]) % 360 if "bearing" in values else None
            speed = float(values["speed"]) if "speed" in values else None
            fix = Fix(Point(float(values["lat"]), float(values["lon"])),
                      float(values.get("accuracy", 0)), bearing, speed)
        except (KeyError, TypeError, ValueError):
            return
        self.dispatch(lambda: self.location(fix) if self.running and self.wanted else None)

    def stop(self):
        self.wanted = False
        if self.running:
            self.backend.stop()
            self.running = False
