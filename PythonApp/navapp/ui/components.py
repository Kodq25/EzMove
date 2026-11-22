"""Small Kivy design system; no additional Android dependencies."""
from kivy.graphics import Color, RoundedRectangle, Line
from .theme import theme
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.textinput import TextInput

BLUE = (0.145, 0.388, 0.922, 1)
DARK = (0.043, 0.071, 0.125, 1)
SURFACE = (0.09, 0.125, 0.20, 1)
INK = (0.93, 0.96, 1, 1)
MUTED = (0.65, 0.73, 0.84, 1)

class Card(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            self.surface_color = Color(*theme.surface)
            self.shape = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(20)])
        self.bind(pos=self.draw, size=self.draw)
        theme.bind(dark=self.draw)
    def draw(self, *_):
        self.shape.pos, self.shape.size = self.pos, self.size
        self.surface_color.rgba = theme.surface

class Action(Button):
    def __init__(self, **kwargs):
        kwargs.setdefault('font_size', '14sp')
        super().__init__(background_normal='', background_down='', background_color=(0,0,0,0),
                         color=INK, **kwargs)
        with self.canvas.before:
            self.tint = Color(*BLUE)
            self.shape = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(14)])
        self.bind(pos=self.draw, size=self.draw, state=self.draw, disabled=self.draw)
    def draw(self, *_):
        self.shape.pos, self.shape.size = self.pos, self.size
        self.tint.rgba = (*BLUE[:3], .4 if self.disabled else (.7 if self.state == 'down' else 1))

class Field(TextInput):
    def __init__(self, **kwargs):
        super().__init__(background_normal='', background_active='', background_color=SURFACE,
                         foreground_color=INK, hint_text_color=MUTED, cursor_color=BLUE,
                         padding=[dp(14), dp(13)], font_size='15sp', **kwargs)
        theme.bind(dark=self.apply_theme)
        self.apply_theme()
    def apply_theme(self, *_):
        self.background_color = theme.surface
        self.foreground_color = theme.ink
        self.hint_text_color = theme.muted

def button(text, action, **kwargs):
    result = Action(text=text, size_hint_y=None, height=dp(48), **kwargs)
    result.bind(on_release=lambda *_: action())
    return result

def label(text, height=48):
    result = Label(text=text, color=theme.ink, font_size='14sp', size_hint_y=None,
                   height=dp(height), halign='left', valign='middle')
    theme.bind(dark=lambda *_: setattr(result, "color", theme.ink))
    result.bind(size=lambda obj, size: setattr(obj, 'text_size', (size[0], size[1])))
    return result

class NavButton(Action):
    """Canvas vector symbols, without external icon fonts."""
    def __init__(self, icon, **kwargs):
        self.icon = icon
        super().__init__(**kwargs)
        self.valign = 'bottom'
        self.halign = 'center'
        self.padding = (0, dp(5))
        self.bind(pos=self.draw_icon, size=self.draw_icon)
    def draw_icon(self, *_):
        self.text_size = self.size
        self.canvas.after.clear()
        x, y, r = self.center_x, self.top-dp(18), dp(8)
        with self.canvas.after:
            Color(1,1,1,1)
            if self.icon == 'search':
                Line(points=[x-r,y,x,y+r,x+r,y,x+r,y-r,x-r,y-r,x-r,y],width=1.2)
            elif self.icon == 'map':
                Line(points=[x-r,y-r,x-r,y+r,x,y+r*.6,x+r,y+r,x+r,y-r,x,y-r*.6,x-r,y-r],width=1.2)
            else:
                for offset in (-r,0,r):
                    Line(points=[x-r,y+offset,x+r,y+offset],width=1.2)
