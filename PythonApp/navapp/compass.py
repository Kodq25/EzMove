"""Foreground compass sensor lifecycle with rotation-vector and magnetic fallback."""
import logging
import time
from .heading import magnetic_heading, smooth_heading, vector_heading


class Compass:
    def __init__(self, dispatch, callback):
        self.dispatch, self.callback = dispatch, callback
        self.manager = self.listener = None
        self.thread = None
        self.sources = []
        self.running = False
        self.heading = None
        self.last_update = 0
        self.generation = 0

    def start(self):
        from kivy.utils import platform
        if platform != 'android' or self.running:
            return
        from jnius import autoclass, PythonJavaClass, java_method
        sensor = autoclass('android.hardware.Sensor')
        activity = autoclass('org.kivy.android.PythonActivity').mActivity
        manager = activity.getSystemService('sensor')
        owner = self

        class Listener(PythonJavaClass):
            __javainterfaces__ = ['android/hardware/SensorEventListener']
            gravity = magnetic = None
            last_samples = None

            @java_method('(Landroid/hardware/SensorEvent;)V')
            def onSensorChanged(self, event):
                if not owner.running:
                    return
                stamp=time.monotonic()
                kind = event.sensor.getType()
                if self.last_samples is None: self.last_samples={}
                if stamp-self.last_samples.get(kind,0) < 0.1:
                    return
                self.last_samples[kind]=stamp
                values = list(event.values)
                rotation = 0 # This application locks Android to portrait.
                heading = None
                if kind == sensor.TYPE_ROTATION_VECTOR:
                    heading = vector_heading(values, rotation)
                else:
                    if kind == sensor.TYPE_ACCELEROMETER:
                        self.gravity = values[:3]
                    elif kind == sensor.TYPE_MAGNETIC_FIELD:
                        self.magnetic = values[:3]
                    if self.gravity and self.magnetic:
                        heading = magnetic_heading(self.gravity, self.magnetic, rotation)
                if heading is None or time.monotonic() - owner.last_update < 0.2:
                    return
                owner.last_update = time.monotonic()
                owner.heading = smooth_heading(owner.heading, heading)
                value, generation = owner.heading, owner.generation
                owner.dispatch(lambda: owner.callback(value) if owner.running and
                               owner.generation == generation else None)

            @java_method('(Landroid/hardware/Sensor;I)V')
            def onAccuracyChanged(self, source, accuracy):
                pass

        try:
            listener = Listener()
            primary = manager.getDefaultSensor(sensor.TYPE_ROTATION_VECTOR)
            sources = [primary] if primary else [
                manager.getDefaultSensor(sensor.TYPE_ACCELEROMETER),
                manager.getDefaultSensor(sensor.TYPE_MAGNETIC_FIELD)]
            if any(source is None for source in sources):
                return
            self.manager, self.listener = manager, listener
            self.sources = sources
            self.thread = autoclass('android.os.HandlerThread')('NavAppCompass')
            self.thread.start()
            handler = autoclass('android.os.Handler')(self.thread.getLooper())
            self.running = True
            for source in sources:
                # Sensor delivery must not compete with Android input dispatch.
                if not manager.registerListener(listener, source, 200000, handler):
                    self.stop()
                    return
        except Exception:
            self.stop()
            logging.exception('Compass unavailable; using GPS bearing')

    def stop(self):
        self.running = False
        self.generation += 1
        if self.manager and self.listener:
            # Pass the Sensor to select SensorEventListener's overload. The
            # one-argument overload can resolve to obsolete SensorListener in
            # PyJNIus and Android aborts the process (not a catchable exception).
            for source in self.sources:
                self.manager.unregisterListener(self.listener, source)
        self.sources = []
        if self.thread:
            self.thread.quitSafely()
            self.thread = None
        self.listener = self.manager = None
