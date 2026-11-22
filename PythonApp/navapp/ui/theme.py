"""Shared reactive palette and persisted light/dark/system preference."""
from kivy.event import EventDispatcher
from kivy.properties import BooleanProperty
from kivy.core.window import Window
from kivy.utils import platform

class Theme(EventDispatcher):
    dark = BooleanProperty(True)
    @property
    def background(self): return (.043,.071,.125,1) if self.dark else (.973,.98,.988,1)
    @property
    def surface(self): return (.09,.125,.20,1) if self.dark else (1,1,1,1)
    @property
    def ink(self): return (.93,.96,1,1) if self.dark else (.06,.10,.18,1)
    @property
    def muted(self): return (.65,.73,.84,1) if self.dark else (.32,.40,.50,1)
    def select(self, mode):
        dark = mode != 'light'
        if mode == 'system' and platform == 'android':
            from jnius import autoclass
            activity = autoclass('org.kivy.android.PythonActivity').mActivity
            dark = (activity.getResources().getConfiguration().uiMode & 48) == 32
        self.dark = dark
        Window.clearcolor = self.background

theme = Theme()
