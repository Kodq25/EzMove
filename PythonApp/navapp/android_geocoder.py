"""Bounded Android geocoder lookup, called only from the address worker."""
import threading

_legacy_slot = threading.Lock()


def reverse(point, timeout=3, query=None):
    from jnius import autoclass, PythonJavaClass, java_method
    if autoclass('android.os.Build$VERSION').SDK_INT < 33:
        return legacy_lookup(point, query, timeout)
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
                    if query is not None:
                        from .models import Point
                        result.append(Point(address.getLatitude(), address.getLongitude()))
                        return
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
    geocoder = Geocoder(context, autoclass('java.util.Locale').getDefault())
    if query is None:
        geocoder.getFromLocation(point.latitude, point.longitude, 1, listener)
    else:
        geocoder.getFromLocationName(query, 1, listener)
    finished.wait(timeout)
    return result[0] if result else None


def search(query, timeout=10):
    return reverse(None, timeout=timeout, query=query)


def legacy_lookup(point, query, timeout):
    """Android 12 and earlier: bounded background call, at most one pending."""
    if not _legacy_slot.acquire(blocking=False):
        return None
    finished = threading.Event()
    result = []
    def work():
        try:
            from jnius import autoclass
            from .models import Point
            Geocoder = autoclass('android.location.Geocoder')
            if not Geocoder.isPresent():
                return
            context = autoclass('org.kivy.android.PythonActivity').mActivity
            geocoder = Geocoder(context, autoclass('java.util.Locale').getDefault())
            addresses = (geocoder.getFromLocationName(query, 1) if query is not None
                         else geocoder.getFromLocation(point.latitude, point.longitude, 1))
            if addresses and addresses.size():
                address = addresses.get(0)
                if query is not None:
                    result.append(Point(address.getLatitude(), address.getLongitude()))
                else:
                    parts = []
                    for value in (address.getFeatureName(),address.getThoroughfare(),
                                  address.getSubLocality(),address.getLocality()):
                        if value and str(value) not in parts:
                            parts.append(str(value))
                    if parts:
                        result.append(', '.join(parts))
        except Exception:
            pass  # The caller continues with the online fallback.
        finally:
            _legacy_slot.release()
            finished.set()
    threading.Thread(target=work, name='legacy-geocoder', daemon=True).start()
    finished.wait(timeout)
    return result[0] if result else None
