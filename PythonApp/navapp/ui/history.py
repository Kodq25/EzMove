"""Date-grouped journey history with restrained destructive actions."""
from datetime import datetime
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from .components import label, NeutralAction
from .menu import BorderedCard, Icon, Divider
from .theme import theme

class TextAction(Button):
    def __init__(self, danger=False, **kwargs):
        self.danger = danger
        super().__init__(background_normal='', background_down='', background_color=(0,0,0,0),
                         font_size='13sp', **kwargs)
        theme.bind(dark=self.apply_theme)
        self.apply_theme()
    def apply_theme(self,*_):
        self.color = (1,.4,.45,1) if self.danger and theme.dark else ((.8,.12,.2,1) if self.danger else theme.ink)

class ClearAction(NeutralAction):
    def draw(self,*_):
        super().draw()
        self.tint.rgba = (.8,.12,.2,.07)
        self.color = (1,.4,.45,1) if theme.dark else (.8,.12,.2,1)
        if hasattr(self,'edge_color'):
            self.edge_color.a = 0


def render_history(app):
    box=app.history_box
    box.clear_widgets()
    box.padding=[dp(18),dp(12),dp(18),dp(24)]
    box.spacing=dp(18)
    header=BoxLayout(size_hint_y=None,height=dp(54),spacing=dp(8))
    header.add_widget(app.back_button())
    title=label('Your journeys',44); title.font_size='20sp'; title.bold=True
    header.add_widget(title)
    header.add_widget(Icon('history',size_hint=(None,None),size=(dp(36),dp(36))))
    box.add_widget(header)
    with app.store.lock:
        entries=list(app.store.db.execute('SELECT query,ts FROM history ORDER BY ts DESC'))
    groups={}
    for query,stamp in entries:
        date=datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone()
        groups.setdefault(date.strftime('%d %b %Y'),[]).append((query,date.strftime('%H:%M')))
    if not groups:
        box.add_widget(label('Your recent destinations will appear here.',72))
    for day,items in groups.items():
        heading=BoxLayout(size_hint_y=None,height=dp(36))
        date_label=label(day,36);date_label.bold=True;heading.add_widget(date_label)
        count=label(f"{len(items)} {'journey' if len(items)==1 else 'journeys'}",36)
        count.halign='right';count.font_size='11sp';heading.add_widget(count)
        box.add_widget(heading)
        card=BorderedCard(padding=[dp(14),dp(4)])
        for index,(query,time) in enumerate(items):
            if index: card.add_widget(Divider())
            row=BoxLayout(size_hint_y=None,height=dp(72),spacing=dp(10))
            content=BoxLayout(orientation='vertical')
            stamp=label(time,22);stamp.font_size='11sp';content.add_widget(stamp)
            destination=TextAction(text=query,halign='left',valign='middle')
            destination.bind(size=lambda obj,value:setattr(obj,'text_size',value))
            destination.bind(on_release=lambda _,value=query:app.use_query(value))
            content.add_widget(destination);row.add_widget(content)
            remove=TextAction(text='Delete',danger=True,size_hint_x=None,width=dp(52))
            remove.bind(on_release=lambda _,value=query:app.delete_history(value))
            row.add_widget(remove);card.add_widget(row)
        box.add_widget(card)
    if groups:
        clear=ClearAction(text='Clear history',size_hint_y=None,height=dp(46))
        clear.bind(on_release=lambda *_:app.delete_history())
        box.add_widget(clear)
