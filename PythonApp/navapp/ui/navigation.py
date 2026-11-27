"""Canvas controls with consistent touch targets."""
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.widget import Widget
from kivy.graphics import Color, Line, RoundedRectangle, Ellipse
from kivy.properties import BooleanProperty
from kivy.metrics import dp
from .theme import theme
from .components import BLUE

class BackButton(ButtonBehavior, Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(40), dp(44)), **kwargs)
        self.bind(pos=self.draw, size=self.draw, state=self.draw)
        theme.bind(dark=self.draw)
    def draw(self, *_):
        self.canvas.clear()
        x, y = self.center
        with self.canvas:
            Color(*BLUE[:3], .12 if self.state == 'down' else .06)
            RoundedRectangle(pos=(x-dp(16), y-dp(16)), size=(dp(32),dp(32)),radius=[dp(10)])
            Color(*BLUE)
            Line(points=[x+dp(7),y,x-dp(7),y,x-dp(1),y+dp(6)],width=dp(1.2))
            Line(points=[x-dp(7),y,x-dp(1),y-dp(6)],width=dp(1.2))

class Toggle(ButtonBehavior, Widget):
    active = BooleanProperty(False)
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(pos=self.draw,size=self.draw,active=self.draw)
        theme.bind(dark=self.draw)
    def on_release(self):
        self.active = not self.active
    def draw(self, *_):
        self.canvas.clear()
        x,y=self.center_x-dp(22),self.center_y-dp(13)
        with self.canvas:
            Color(*(BLUE if self.active else theme.muted))
            RoundedRectangle(pos=(x,y),size=(dp(44),dp(26)),radius=[dp(13)])
            Color(1,1,1,1)
            Ellipse(pos=(x+dp(21 if self.active else 3),y+dp(3)),size=(dp(20),dp(20)))
