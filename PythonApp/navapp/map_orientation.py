"""Rotate the complete map while keeping touch coordinates and clipping aligned."""
from math import hypot
from kivy.properties import NumericProperty
from kivy.graphics import Color, Rectangle
from kivy.uix.scatter import Scatter
from kivy.uix.stencilview import StencilView


class OrientedMap(StencilView):
    heading = NumericProperty(0)

    def __init__(self, map_view, **kwargs):
        super().__init__(**kwargs)
        self.map_view = map_view
        # This wrapper clips the rotated map. MapView's own oversized stencil
        # interferes with the outer mask on Android and obscures the header.
        map_view.canvas.before.clear()
        map_view.canvas.after.clear()
        with map_view.canvas.before:
            self.background_color = Color(*map_view.background_color)
            self.background = Rectangle(pos=map_view.pos, size=map_view.size)
        map_view.bind(pos=self.update_background, size=self.update_background,
                      background_color=self.update_background)
        self.transform = Scatter(size_hint=(None, None), do_rotation=False,
                                 do_translation=False, do_scale=False,
                                 auto_bring_to_front=False)
        map_view.size_hint = (None, None)
        map_view.pos = (0, 0)
        self.transform.add_widget(map_view)
        self.add_widget(self.transform)
        self.bind(pos=self.layout_map, size=self.layout_map, heading=self.rotate_map)
        self.layout_map()

    def layout_map(self, *_args):
        # An oversized square covers every viewport corner at any orientation.
        side = hypot(self.width, self.height)
        self.transform.rotation = 0
        self.transform.size = self.map_view.size = (side, side)
        self.transform.center = self.center
        self.transform.rotation = self.heading
        self.transform.center = self.center

    def rotate_map(self, *_args):
        self.layout_map()

    def update_background(self, *_args):
        self.background.pos = self.map_view.pos
        self.background.size = self.map_view.size
        self.background_color.rgba = self.map_view.background_color
