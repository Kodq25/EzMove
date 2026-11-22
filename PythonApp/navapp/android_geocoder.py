"""Bounded Android geocoder lookup, called only from the address worker."""
import threading


def reverse(point, timeout=3):
    from jnius import autoclass, PythonJavaClass, java_method
    if autoclass('android.os.Build$VERSION').SDK_INT < 33:
        return None
    Geocoder = autoclass('android.location.Geocoder')
    if not Geocoder.isPresent():
        return None
    finished = threading.Event()
    result = []

    class Listener(PythonJavaClass):
        __javainterfaces__ = ['android/location/Geocoder$GeocodeListener']
        __javacontext__ = 'app'

        @java_method('(Ljava/util/List;)V')
        def onGeocode(self, addresses):
            try:
                if addresses.size():
                    address = addresses.get(0)
                    parts = []
                    for value in (address.getFeatureName(), address.getThoroughfare(),
                                  address.getSubLocality(), address.getLocality()):
                        if value and str(value).casefold() not in [p.casefold() for p in parts]:
                            parts.append(str(value))
                    if parts:
                        result.append(', '.join(parts))
            finally:
                finished.set()

        @java_method('(Ljava/lang/String;)V')
        def onError(self, message):
            finished.set()

    listener = Listener()
    context = autoclass('org.kivy.android.PythonActivity').mActivity
    geocoder = Geocoder(context)
    geocoder.getFromLocation(point.latitude, point.longitude, 1, listener)
    finished.wait(timeout)
    return result[0] if result else None
