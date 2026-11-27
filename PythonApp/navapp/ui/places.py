"""Places form and saved destinations."""
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from .components import Card, Field, NeutralAction, button, label, BLUE
from .menu import BorderedCard, Icon, MenuRow
from .theme import theme
from ..geometry import distance
from ..models import Point


class SaveCard(Card):
    def draw(self, *_):
        super().draw()
        self.surface_color.rgba = theme.surface if theme.dark else (.93, .95, 1, 1)


def render_places(app):
    draft = getattr(getattr(app, 'place_name', None), 'text', '')
    box = app.places_box
    box.clear_widgets()
    box.padding = [dp(18), dp(12), dp(18), dp(24)]
    box.spacing = dp(16)
    header = BoxLayout(size_hint_y=None, height=dp(54), spacing=dp(8))
    header.add_widget(app.back_button())
    title = label('Your places', 44)
    title.bold = True
    title.font_size = '20sp'
    header.add_widget(title)
    header.add_widget(Icon('places', size_hint=(None, None), size=(dp(36), dp(36))))
    box.add_widget(header)
    heading = label('Keep the places\nyou love close.', 90)
    heading.bold = True
    heading.font_size = '26sp'
    box.add_widget(heading)
    box.add_widget(label('Save your current location below.', 32))
    card = SaveCard(orientation='vertical', padding=dp(18), spacing=dp(14), size_hint_y=None)
    card.bind(minimum_height=card.setter('height'))
    caption = label('Place name', 24)
    caption.bold = True
    caption.font_size = '12sp'
    card.add_widget(caption)
    field = BorderedCard(padding=[dp(10), dp(2)])
    app.place_name = Field(text=draft, hint_text='Name for your current location',
                           multiline=False, size_hint_y=None, height=dp(48))
    app.place_name.font_size = '13sp'
    app.place_name.bind(on_text_validate=lambda *_: app.save_place())
    field.add_widget(app.place_name)
    card.add_widget(field)
    card.add_widget(button('Save current location', app.save_place))
    box.add_widget(card)
    refresh = NeutralAction(text='Refresh shared places', outlined=True,
                            size_hint_y=None, height=dp(48))
    refresh.bind(on_release=lambda *_: app.sync_cloud() if app.cloud and app.store.get('cloud_enabled', False)
                 else app.set_message('Shared places are unavailable. Your saved places stay on this device.'))
    box.add_widget(refresh)
    for place in app.store.places():
        query = f"{place['latitude']}, {place['longitude']}"
        detail = (app.format_distance(distance(app.vm.location.point,
                  Point(place['latitude'], place['longitude']))) + ' away'
                  if app.vm.location else 'Saved location')
        saved = BorderedCard()
        saved.add_widget(MenuRow(place['name'], detail, 'places',
                         lambda value=query, name=place['name']: app.use_query(value, name)))
        box.add_widget(saved)
