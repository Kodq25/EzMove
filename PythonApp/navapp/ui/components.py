"""Small Kivy design system; no additional Android dependencies."""
from kivy.graphics import Color, RoundedRectangle, Line
from kivy.properties import BooleanProperty
from .theme import theme
from .typography import FONT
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
        kwargs.setdefault('font_name', FONT)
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
                         padding=[dp(14), dp(13)], font_size='15sp', font_name=FONT, **kwargs)
        theme.bind(dark=self.apply_theme)
        self.apply_theme()
    def apply_theme(self, *_):
        self.background_color = theme.surface
        self.foreground_color = theme.ink
        self.hint_text_color = theme.muted

def button(text, action, **kwargs):
    kwargs.setdefault('size_hint_y', None)
    kwargs.setdefault('height', dp(48))
    result = Action(text=text, **kwargs)
    result.bind(on_release=lambda *_: action())
    return result

def label(text, height=48):
    result = Label(text=text, font_name=FONT, color=theme.ink, font_size='14sp', size_hint_y=None,
                   height=dp(height), halign='left', valign='middle')
    theme.bind(dark=lambda *_: setattr(result, "color", theme.ink))
    result.bind(size=lambda obj, size: setattr(obj, 'text_size', (size[0], size[1])))
    return result

class NavButton(Action):
    """Canvas vector symbols, without external icon fonts."""
    active = BooleanProperty(False)

    def draw(self, *_):
        self.shape.pos = (self.center_x-dp(28), self.top-dp(35))
        self.shape.size = (dp(56), dp(32))
        self.tint.rgba = (*BLUE[:3], .12 if self.active else 0)
        self.color = BLUE if self.active else theme.muted
        if hasattr(self, "icon"):
            self.draw_icon()

    def __init__(self, icon, **kwargs):
        self.icon = icon
        super().__init__(**kwargs)
        self.valign = 'bottom'
        self.halign = 'center'
        self.padding = (0, dp(5))
        self.bind(pos=self.draw_icon, size=self.draw_icon, active=self.draw)
        theme.bind(dark=self.draw)
    def draw_icon(self, *_):
        self.text_size = self.size
        self.canvas.after.clear()
        x, y, r = self.center_x, self.top-dp(18), dp(8)
        with self.canvas.after:
            Color(*(BLUE if self.active else theme.muted))
            if self.icon == 'search':
                Line(points=[x-r,y,x,y+r,x+r,y,x+r,y-r,x-r,y-r,x-r,y],width=1.2)
            elif self.icon == 'map':
                Line(circle=(x-r*.65,y+r,dp(2)),width=1.2)
                Line(points=[x-r*.3,y+r,x+r*.6,y+r,x+r,y+r*.5,x+r*.6,y,x-r*.6,y,x-r,y-r*.5,x-r*.6,y-r,x+r*.3,y-r],width=1.2)
                Line(circle=(x+r*.65,y-r,dp(2)),width=1.2)
            else:
                for offset in (-r,0,r):
                    Line(points=[x-r,y+offset,x+r,y+offset],width=1.2)


class StatusBadge(Label):
    """Compact status pill with a canvas dot and border."""
    def __init__(self, **kwargs):
        super().__init__(font_size='11sp', color=(.05,.48,.34,1),
                         size_hint_y=None, height=dp(30), **kwargs)
        from kivy.graphics import Ellipse
        with self.canvas.before:
            Color(.06,.65,.43,.09)
            self.badge = RoundedRectangle(radius=[dp(15)])
            Color(.06,.65,.43,.25)
            self.border = Line(rounded_rectangle=(0,0,1,1,dp(15)),width=1)
            Color(.05,.55,.36,1)
            self.dot = Ellipse(size=(dp(5),dp(5)))
        self.bind(pos=self.update_badge,size=self.update_badge)
    def update_badge(self,*_):
        self.badge.pos,self.badge.size=self.pos,self.size
        self.border.rounded_rectangle=(*self.pos,*self.size,dp(15))
        self.dot.pos=(self.x+dp(10),self.center_y-dp(2.5))
        self.text_size=(max(0,self.width-dp(30)),self.height)
        self.halign='center'
        self.valign='middle'


class NeutralAction(Action):
    def __init__(self, outlined=False, **kwargs):
        self.outlined = outlined
        super().__init__(**kwargs)
        with self.canvas.after:
            self.edge_color = Color(*theme.muted[:3], .65)
            self.edge = Line(rounded_rectangle=(*self.pos,*self.size,dp(12)),width=1)
        self.bind(pos=self.update_edge,size=self.update_edge)
        theme.bind(dark=self.draw)
    def update_edge(self,*_):
        self.edge.rounded_rectangle=(*self.pos,*self.size,dp(12))
    def draw(self,*_):
        self.shape.pos,self.shape.size=self.pos,self.size
        self.tint.rgba=theme.background if self.outlined else theme.surface
        self.color=theme.muted if self.disabled else theme.ink
        self.disabled_color=theme.muted
