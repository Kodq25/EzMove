"""Everyday navigation preferences, kept separate from service configuration."""
from kivy.metrics import dp
from kivy.properties import BooleanProperty
from kivy.uix.boxlayout import BoxLayout
from .navigation import Toggle
from .components import NeutralAction, BLUE, label
from .menu import BorderedCard, Icon
from .theme import theme


class Choice(NeutralAction):
    selected = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(outlined=False, **kwargs)
        self.bind(selected=self.draw)

    def draw(self, *_):
        super().draw()
        self.tint.rgba = (*BLUE[:3], .13) if self.selected else theme.surface
        self.color = BLUE if self.selected else theme.ink
        self.bold = False
        if hasattr(self, 'edge_color'):
            self.edge_color.a = 0


def build_settings(app):
    box = app.screen('settings')
    box.padding = [dp(18), dp(12), dp(18), dp(24)]
    box.spacing = dp(16)
    header = BoxLayout(size_hint_y=None, height=dp(54))
    header.add_widget(app.back_button())
    title = label('Settings', 44)
    title.bold = True
    title.font_size = '20sp'
    header.add_widget(title)
    header.add_widget(Icon('settings', size_hint=(None, None), size=(dp(36), dp(36))))
    box.add_widget(header)
    intro = label('Make it yours', 40)
    intro.bold = True
    intro.font_size = '26sp'
    box.add_widget(intro)
    box.add_widget(label('Your preferences for every journey.', 32))

    def choices(title, key, default, options, callback):
        caption = label(title, 28)
        caption.bold = True
        box.add_widget(caption)
        card = BorderedCard(padding=dp(3))
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(3))
        buttons = {}
        def select(value):
            callback(value)
            for option, control in buttons.items():
                control.selected = option == value
        for value, text in options:
            control = Choice(text=text, selected=app.store.get(key, default) == value)
            control.bind(on_release=lambda _, value=value: select(value))
            buttons[value] = control
            row.add_widget(control)
        card.add_widget(row)
        box.add_widget(card)

    choices('Appearance', 'theme', 'system',
            [('light', 'Light'), ('dark', 'Dark'), ('system', 'System')], app.set_theme)
    choices('Distance units', 'units', 'km',
            [('km', 'Kilometres'), ('mi', 'Miles')], app.set_units)
    heading = label('Navigation', 28)
    heading.bold = True
    box.add_widget(heading)
    card = BorderedCard(padding=dp(14), spacing=dp(6))
    row = BoxLayout(size_hint_y=None, height=dp(48))
    row.add_widget(label('Automatic rerouting', 48))
    toggle = Toggle(active=app.store.get('auto_reroute', True),
                    size_hint_x=None, width=dp(48))
    toggle.bind(active=lambda _, value: app.store.set('auto_reroute', value))
    app.auto_reroute_checkbox = toggle
    row.add_widget(toggle)
    card.add_widget(row)
    detail = label('Find a new route when you leave the planned route.', 38)
    detail.font_size = '12sp'
    card.add_widget(detail)
    box.add_widget(card)
