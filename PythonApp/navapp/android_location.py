"""Plyer adapter covering modern Android LocationListener callbacks."""


def create_backend():
    from jnius import java_method
    from plyer.platforms.android.gps import AndroidGPS, _LocationListener

    class LocationListener(_LocationListener):
        @java_method('(Landroid/location/Location;)V')
        def onLocationChanged(self, location):
            values = dict(lat=location.getLatitude(), lon=location.getLongitude(),
                          accuracy=location.getAccuracy() if location.hasAccuracy() else 10000)
            if location.hasBearing():
                values['bearing'] = location.getBearing()
            if location.hasSpeed():
                values['speed'] = location.getSpeed()
            self.root.on_location(**values)

        @java_method('(Ljava/util/List;)V', name='onLocationChanged')
        def onLocationBatch(self, locations):
            for index in range(locations.size()):
                self.onLocationChanged(locations.get(index))

        @java_method('(I)V')
        def onFlushComplete(self, request_code):
            pass

    class Backend(AndroidGPS):
        def _configure(self):
            super()._configure()
            self._location_listener = LocationListener(self)

    return Backend()
