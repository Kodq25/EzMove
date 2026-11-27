"""Simple Home search screen matching the original three-tab navigation."""
from kivy.metrics import dp
from kivy.utils import platform
from kivy.uix.boxlayout import BoxLayout
from .components import Field as TextInput, button, label, Card, BLUE, NeutralAction
from .location_controls import LocationCard, LocationPin, LocateButton

class HomeUI:
    def build_search(self):
        box = self.screen("search")
        box.padding = [dp(20), dp(12), dp(20), dp(24)]
        box.spacing = dp(14)
        title = label("Home", 48)
        title.font_size = '20sp'
        title.bold = True
        box.add_widget(title)
        self.status.font_size = '12sp'
        self.status.height = dp(32)
        box.add_widget(self.status)
        heading = label("Where do you\nwant to go?", 94)
        heading.font_size = '30sp'
        heading.bold = True
        box.add_widget(heading)
        location_card = LocationCard(orientation='horizontal', padding=dp(16), spacing=dp(14),
                             size_hint_y=None)
        location_card.bind(minimum_height=location_card.setter('height'))
        location_card.add_widget(LocationPin(size_hint=(None,None),size=(dp(40),dp(40)),pos_hint={'center_y':.5}))
        location_text = BoxLayout(orientation='vertical',size_hint_y=None,spacing=dp(4))
        location_text.bind(minimum_height=location_text.setter('height'))
        location_card.add_widget(location_text)
        caption = label('Current location', 20)
        caption.font_size = '12sp'
        location_text.add_widget(caption)
        self.origin_label = label("Waiting for your location", 48)
        self.origin_label.bind(texture_size=lambda obj, size: setattr(obj,"height",max(dp(64),size[1]+dp(12))))
        self.origin_label.bind(size=lambda obj,size:setattr(obj,"text_size",(size[0],None)))
        location_text.add_widget(self.origin_label)
        box.add_widget(location_card)
        destination_title = label('Destination', 24)
        destination_title.bold = True
        box.add_widget(destination_title)
        self.destination_input = TextInput(hint_text="Where do you want to go?", multiline=False,
                                           size_hint_y=None, height=dp(48))
        self.destination_input.bind(on_text_validate=lambda *_:self.search(),text=self.suggest)
        box.add_widget(self.destination_input)
        self.suggestions = BoxLayout(orientation='vertical',size_hint_y=None,height=0,spacing=dp(4))
        box.add_widget(self.suggestions)
        if platform != 'android':
            self.preview_origin = TextInput(hint_text='Preview origin: latitude, longitude',multiline=False,
                                            size_hint_y=None,height=dp(48))
            self.preview_origin.bind(on_text_validate=lambda *_:self.set_preview_location())
            box.add_widget(self.preview_origin)
        self.route_action = button('Start route', self.route_primary)
        box.add_widget(self.route_action)
        locate_button = LocateButton()
        locate_button.bind(on_release=lambda *_: self.locate())
        box.add_widget(locate_button)
    def locate(self):
        self.name_requested = True
        if platform != "android" and self.preview_origin.text.strip():
            self.set_preview_location()
        else:
            self.gps.start()
        self.recenter()
        self.resolve_location_name()

    def suggest(self, *_):
        if not hasattr(self, "suggestions"):
            return
        self.suggestions.clear_widgets()
        query = self.destination_input.text.strip().casefold()
        values = [(p["name"], f"{p['latitude']}, {p['longitude']}") for p in self.store.places()]
        values += [(q,q) for q in self.store.history()]
        matches = [(name,value) for name,value in values if query and query in name.casefold()][:3]
        self.suggestions.height = dp(8 + 52*len(matches)) if matches else 0
        self.suggestions.opacity = 1 if matches else 0
        for name,value in matches:
            row = NeutralAction(text=name, outlined=True, size_hint_y=None, height=dp(44), font_size='13sp')
            row.bind(on_release=lambda _,value=value,name=name:self.choose_suggestion(value,name))
            self.suggestions.add_widget(row)

    def choose_suggestion(self, value, name=None):
        self.destination_input.text = name or value
        self.destination_selection = (name or value, value)
        self.suggestions.clear_widgets()
        self.suggestions.height = 0
        self.destination_input.focus = False
