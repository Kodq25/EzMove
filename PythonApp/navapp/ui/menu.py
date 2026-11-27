"""Menu cards and vector icons matching the navigation reference."""
from kivy.metrics import dp
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.widget import Widget
from .components import label, Card, BLUE
from .theme import theme

class Icon(Widget):
    def __init__(self, kind, **kwargs):
        super().__init__(**kwargs)
        self.kind=kind
        self.bind(pos=self.draw,size=self.draw)
        self.draw()
    def draw(self,*_):
        self.canvas.clear()
        x,y,r=self.center_x,self.center_y,dp(8)
        with self.canvas:
            Color(*BLUE[:3],.08)
            RoundedRectangle(pos=self.pos,size=self.size,radius=[dp(12)])
            Color(*BLUE)
            if self.kind=='places':
                Line(points=[x-r*.65,y-r,x-r*.65,y+r,x+r*.65,y+r,x+r*.65,y-r,x,y-r*.5,x-r*.65,y-r],width=dp(1))
            elif self.kind=='history':
                Line(circle=(x,y,r),width=dp(1))
                Line(points=[x,y+r*.6,x,y,x+r*.5,y-r*.3],width=dp(1))
            elif self.kind=='settings':
                for offset,knob in ((r*.5,-r*.3),(-r*.5,r*.3)):
                    Line(points=[x-r,y+offset,x+r,y+offset],width=dp(1))
                    Line(circle=(x+knob,y+offset,dp(2)),width=dp(1))
            else:
                for offset in (-r*.6,0,r*.6):
                    Line(points=[x-r,y+offset,x+r,y+offset],width=dp(1))

class MenuRow(ButtonBehavior,BoxLayout):
    def __init__(self,title,subtitle,kind,action,**kwargs):
        super().__init__(size_hint_y=None,height=dp(86),padding=dp(14),spacing=dp(14),**kwargs)
        self.add_widget(Icon(kind,size_hint=(None,None),size=(dp(44),dp(44)),pos_hint={'center_y':.5}))
        text=BoxLayout(orientation='vertical',spacing=dp(2))
        name=label(title,27); name.bold=True; name.font_size='16sp'
        detail=label(subtitle,24); detail.font_size='12sp'
        text.add_widget(name); text.add_widget(detail)
        self.add_widget(text)
        arrow=label('\u203a',44); arrow.size_hint_x=None; arrow.width=dp(14); arrow.font_size='25sp'
        self.add_widget(arrow)
        self.bind(on_release=lambda *_:action())

class BorderedCard(Card):
    def __init__(self,**kwargs):
        super().__init__(orientation='vertical',size_hint_y=None,**kwargs)
        self.bind(minimum_height=self.setter('height'))
        with self.canvas.after:
            Color(.65,.72,.83,.55)
            self.edge=Line(rounded_rectangle=(*self.pos,*self.size,dp(16)),width=dp(.7))
        self.bind(pos=self.draw_edge,size=self.draw_edge)
    def draw_edge(self,*_):
        self.edge.rounded_rectangle=(*self.pos,*self.size,dp(16))

class Divider(Widget):
    def __init__(self,**kwargs):
        super().__init__(size_hint_y=None,height=dp(1),**kwargs)
        with self.canvas:
            Color(.65,.72,.83,.55)
            self.rule=Line(points=[0,0,1,0],width=dp(.5))
        self.bind(pos=self.draw,size=self.draw)
    def draw(self,*_):
        self.rule.points=[self.x+dp(72),self.y,self.right-dp(16),self.y]

def build_menu(app):
    box=app.screen('menu'); box.padding=[dp(18),dp(12),dp(18),dp(24)]; box.spacing=dp(14)
    header=BoxLayout(size_hint_y=None,height=dp(54))
    title=label('Menu',44); title.bold=True; title.font_size='20sp'; header.add_widget(title)
    header.add_widget(Icon('menu',size_hint=(None,None),size=(dp(36),dp(36))))
    box.add_widget(header)
    heading=label('Your navigation',48); heading.bold=True; heading.font_size='26sp'; box.add_widget(heading)
    box.add_widget(label('Places, activity and preferences.',26))
    section=label('Your activity',40); section.bold=True; box.add_widget(section)
    activity=BorderedCard()
    activity.add_widget(MenuRow('Places','Your saved destinations','places',lambda:app.show('places')))
    divider=Divider()
    activity.add_widget(divider)
    activity.add_widget(MenuRow('History','Revisit your recent journeys','history',lambda:app.show('history')))
    box.add_widget(activity)
    section=label('Preferences',40); section.bold=True; box.add_widget(section)
    prefs=BorderedCard(); prefs.add_widget(MenuRow('Settings','Personalize your navigation','settings',lambda:app.show('settings')))
    box.add_widget(prefs)
