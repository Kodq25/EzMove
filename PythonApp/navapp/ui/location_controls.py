"""Location card and font-independent location symbols."""
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.widget import Widget
from kivy.uix.button import Button
from .components import Card, BLUE
from .theme import theme

class LocationCard(Card):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.after:
            Color(*BLUE[:3], .18)
            self.edge = Line(rounded_rectangle=(*self.pos, *self.size, dp(20)), width=dp(.8))
        self.bind(pos=self.update_edge, size=self.update_edge)
    def update_edge(self, *_):
        self.edge.rounded_rectangle = (*self.pos, *self.size, dp(20))
    def draw(self, *_):
        super().draw()
        self.surface_color.rgba = theme.surface if theme.dark else (.94,.96,1,1)

class LocationPin(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(pos=self.draw, size=self.draw)
    def draw(self, *_):
        self.canvas.clear()
        x,y=self.center
        with self.canvas:
            Color(*BLUE[:3], .08)
            RoundedRectangle(pos=self.pos,size=self.size,radius=[dp(12)])
            Color(*BLUE)
            Line(circle=(x,y+dp(2),dp(6),-65,245),width=dp(1.1))
            Line(points=[x-dp(5.4),y-dp(.5),x,y-dp(9),x+dp(5.4),y-dp(.5)],width=dp(1.1))
            Line(circle=(x,y+dp(2),dp(2)),width=dp(1))

class LocateButton(Button):
    def __init__(self, **kwargs):
        super().__init__(text='Use current location',size_hint_y=None,height=dp(48),
                         background_normal='',background_down='',background_color=(0,0,0,0),
                         color=BLUE,font_size='14sp',bold=True,**kwargs)
        self.bind(pos=self.draw_icon,size=self.draw_icon,texture_size=self.draw_icon)
    def draw_icon(self,*_):
        self.canvas.after.clear()
        x=self.center_x-self.texture_size[0]/2-dp(19)
        y=self.center_y
        with self.canvas.after:
            Color(*BLUE)
            Line(circle=(x,y,dp(6)),width=dp(1.1))
            Line(circle=(x,y,dp(2)),width=dp(1))
            for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
                Line(points=[x+dx*dp(6),y+dy*dp(6),x+dx*dp(9),y+dy*dp(9)],width=dp(1.1))
