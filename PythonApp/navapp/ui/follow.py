"""Follow Me dialogs with explicit duration choice and high-contrast surfaces."""
from datetime import datetime
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import platform
from .typography import FONT
from .theme import theme
from .location_controls import LocateButton

BG = (.114, .133, .157, 1)
SURFACE = (.141, .169, .204, 1)
EDGE = (.23, .28, .33, 1)
INK = (.94, .95, .97, 1)
MUTED = (.67, .71, .76, 1)
BLUE = (.145, .388, .922, 1)
CYAN = (.35, .87, .96, 1)
RED = (1, .59, .59, 1)


def rounded(widget, fill, edge=None, radius=12):
    edge = EDGE if edge is None else edge
    with widget.canvas.before:
        tint = Color(*fill)
        shape = RoundedRectangle(radius=[dp(radius)])
        stroke = Color(*edge)
        line = Line(width=1)
        Color(1, 1, 1, 1)
    def draw(*_):
        shape.pos, shape.size = widget.pos, widget.size
        line.rounded_rectangle = (*widget.pos, *widget.size, dp(radius))
    widget.bind(pos=draw, size=draw)
    draw()
    return tint, stroke


def text(value, size=14, color=None, bold=False):
    color = MUTED if color is None else color
    result = Label(text=value, font_name=FONT, font_size=f'{size}sp', color=color,
                   bold=bold, size_hint_y=None, halign='left', valign='middle')
    result.bind(width=lambda w, v: setattr(w, 'text_size', (v, None)),
                texture_size=lambda w, v: setattr(w, 'height', max(dp(20), v[1])))
    return result


class DialogAction(Button):
    def __init__(self, caption, callback, style='secondary', **kwargs):
        super().__init__(text=caption, font_name=FONT, font_size='14sp', bold=True,
                         color=INK, disabled_color=MUTED, background_normal='',
                         background_down='', background_disabled_normal='',
                         background_color=(0, 0, 0, 0), size_hint_y=None,
                         height=dp(48), **kwargs)
        self.style = style
        self.tint, self.stroke = rounded(self, SURFACE)
        self.bind(on_release=lambda *_: callback(), state=self.paint, disabled=self.paint)
        self.paint()
    def paint(self, *_):
        fill = BLUE if self.style == 'primary' else BG if self.style == 'danger' else SURFACE
        self.tint.rgba = (*fill[:3], .45 if self.disabled else .75 if self.state == 'down' else 1)
        self.stroke.rgba = (.46, .29, .31, 1) if self.style == 'danger' else BLUE if self.style == 'primary' else EDGE
        self.color = RED if self.style == 'danger' else (1,1,1,1) if self.style == 'primary' else INK


class DialogField(TextInput):
    def __init__(self, **kwargs):
        super().__init__(font_name=FONT, font_size='14sp', multiline=False,
                         size_hint_y=None, height=dp(50), padding=[dp(14), dp(15)],
                         background_normal='', background_active='',
                         background_color=(0, 0, 0, 0), foreground_color=INK,
                         hint_text_color=MUTED, cursor_color=CYAN, **kwargs)
        rounded(self, SURFACE)
        self.foreground_color = theme.ink
        self.hint_text_color = theme.muted
        # TextInput glyphs inherit the final canvas-before tint.
        with self.canvas.before:
            Color(*theme.ink)


class DurationChoice(BoxLayout):
    def __init__(self, value, changed):
        super().__init__(size_hint_y=None, height=dp(44), spacing=dp(6))
        self.options = {}
        for minutes in (15, 30, 60, 120):
            item = DialogAction(f'{minutes} min', lambda m=minutes: self.choose(m, changed))
            item.height = dp(44); item.font_size = '12sp'
            self.options[minutes] = item; self.add_widget(item)
        self.select(value)
    def select(self, value):
        for minutes, item in self.options.items():
            item.style = 'primary' if minutes == value else 'secondary'; item.paint()
    def choose(self, value, changed):
        self.select(value); changed(value)


class CenterButton(LocateButton):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.text = 'Center'; self.font_size = '12sp'


def show_follow(app, mode="meet_up"):
    global BG, SURFACE, EDGE, INK, MUTED, CYAN, RED
    BG, SURFACE, INK, MUTED = theme.surface, theme.background, theme.ink, theme.muted
    EDGE = (.23,.28,.33,1) if theme.dark else (.85,.89,.95,1)
    CYAN = (.35,.87,.96,1) if theme.dark else (.02,.40,.52,1)
    RED = (1,.59,.59,1) if theme.dark else (.78,.12,.16,1)
    existing = getattr(app, 'follow_popup', None)
    if existing is not None:
        return existing
    session = app.follow_session
    popup = ModalView(size_hint=(None, None), background='', background_color=(0,0,0,0),
                      overlay_color=(0,0,0,.55), auto_dismiss=False)
    root = BoxLayout(orientation='vertical', spacing=dp(18), padding=dp(24))
    rounded(root, BG, radius=24)
    popup.add_widget(root)
    app.follow_popup = popup
    title=text('Follow Me' if mode=='follow_me' else 'Meet Up',22,INK,True)
    root.add_widget(title)
    accent = Widget(size_hint_y=None, height=dp(3))
    with accent.canvas:
        Color(*CYAN)
        dash = RoundedRectangle(radius=[dp(2)])
    accent.bind(pos=lambda w,v: setattr(dash,'pos',v),
                size=lambda w,v: setattr(dash,'size',(dp(32),dp(3))))
    root.add_widget(accent)
    scroll = ScrollView(do_scroll_x=False, bar_width=dp(3))
    body = BoxLayout(orientation='vertical', spacing=dp(16), size_hint_y=None)
    body.bind(minimum_height=body.setter('height'))
    scroll.add_widget(body); root.add_widget(scroll)
    status_box = BoxLayout(size_hint_y=None, padding=[dp(12),dp(10)])
    status_fill = (.12,.21,.25,1) if theme.dark else (.91,.96,.98,1)
    rounded(status_box, status_fill, status_fill, 10)
    status = text(session.status if session else 'Sharing unavailable', 13, CYAN)
    status_box.add_widget(status)
    status.bind(height=lambda w,v: setattr(status_box,'height',v+dp(20)))
    root.add_widget(status_box)
    root.add_widget(DialogAction('Close', popup.dismiss))
    def resize(*_):
        popup.width = min(dp(440), Window.width-dp(24))
        # Content determines height; long follower/link sections scroll on phones.
        popup.height = min(Window.height*.9, max(dp(260), body.height+dp(260)))
    body.bind(height=resize); Window.bind(size=resize); resize()
    state = {'signature':None, 'minutes':None, 'entry':''}
    guarded = []
    def action(caption, callback, style='secondary', enabled=lambda:True):
        item = DialogAction(caption, callback, style)
        guarded.append((item, enabled)); return item
    def row(*items):
        result = BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(10))
        for item in items: result.add_widget(item)
        body.add_widget(result)
    def update_buttons():
        for item, enabled in guarded:
            item.disabled = bool(getattr(session,'busy',False)) or not enabled()
    def copy(value, message):
        Clipboard.copy(value); status.text = message
    def send(value, title):
        if platform == 'android':
            from android.runnable import run_on_ui_thread
            from jnius import autoclass
            @run_on_ui_thread
            def launch():
                Intent = autoclass('android.content.Intent')
                intent = Intent(Intent.ACTION_SEND); intent.setType('text/plain')
                intent.putExtra(Intent.EXTRA_TEXT, value)
                autoclass('org.kivy.android.PythonActivity').mActivity.startActivity(Intent.createChooser(intent,title))
            launch()
        else: copy(value, 'Copied. Send it only to someone you trust.')
    def choose_duration(key):
        def changed(value): state[key]=value; update_buttons()
        body.add_widget(text('Choose sharing duration', 14, INK, True))
        body.add_widget(DurationChoice(state[key], changed))
        body.add_widget(text('Select a duration before generating. The timer starts immediately.',12))
    def refresh():
        if not session: return
        status.text = session.status
        link = getattr(session,'link_session',None)
        active_mode=link.get('mode','meet_up') if link else getattr(session,'mode',mode) if session.role else mode
        name='Follow Me' if active_mode=='follow_me' else 'Meet Up'
        title.text=name
        allowed=getattr(session,'can_generate_follow',False) if mode=='follow_me' else session.can_generate_link
        signature = (active_mode,session.role, link and (link['session_id'],link['key']),
                     allowed)
        if signature == state['signature']:
            update_buttons(); return
        state['signature'] = signature
        body.clear_widgets(); guarded.clear()
        body.add_widget(text('Share your live location so others can navigate to you. Updates pause in the background.' if active_mode=='follow_me' else 'Meet at one destination, each with your own route. Location updates pause in the background.'))
        if session.role == 'follower':
            body.add_widget(text('Your route leads to the host live location and updates as they move.' if active_mode=='follow_me' else 'Purple shows the host planned route. Blue shows your route to the meeting point.'))
            body.add_widget(DialogAction('Stop Following' if active_mode=='follow_me' else 'Leave Meet Up',session.stop,'danger'))
        elif link:
            body.add_widget(text('Your private '+name+' link',14,INK,True))
            body.add_widget(text('Viewer routes appear in orange on your map.',12))
            body.add_widget(DialogField(text=link['link'],readonly=True))
            body.add_widget(text('Expires at '+datetime.fromtimestamp(link['expires_at']).strftime('%H:%M'),12))
            row(action('Copy Link',lambda:copy(link['link'],'Private link copied.')),
                action('Share Link',lambda:send(name+' with me in EzMove: '+link['link'],'Share private link'),'primary'))
            body.add_widget(text('Anyone with this private link can see your live location'+(' and meeting destination' if active_mode=='meet_up' else '')+' until it expires or you stop sharing.',12))
            body.add_widget(DialogAction('Stop Sharing',session.stop_link,'danger'))
        else:
            body.add_widget(text('Share a private '+name+' link for the EzMove app and web viewer.'))
            choose_duration('minutes')
            body.add_widget(action('Generate Private Link',lambda:session.generate_link(state['minutes'],mode),'primary',
                lambda:state['minutes'] is not None and allowed))
            if not allowed:
                status.text = 'Use current location and wait for an accurate fix to start Follow Me.' if mode=='follow_me' else 'Choose a destination on Home and tap Start route before starting Meet Up.'
            if session.role:
                body.add_widget(DialogAction('Stop Existing Mobile Session',session.stop,'danger'))
            body.add_widget(text('Have a private link?',14,INK,True))
            entry = DialogField(text=state['entry'],hint_text='Paste private sharing link')
            entry.bind(text=lambda w,v: (state.update(entry=v),update_buttons()))
            body.add_widget(entry)
            body.add_widget(text('Joining shares your calculated route with the host until you stop following.',12))
            body.add_widget(action('Follow Private Link',lambda:session.join(state['entry']),
                enabled=lambda:bool(state['entry'].strip()) and not session.role and not getattr(session,'pending_stop',None)))
        update_buttons(); resize()
    if session:
        app.follow_dialog_refresh = refresh; refresh()
    else:
        body.add_widget(text('Live sharing is not configured on this build. Center and normal navigation still work.'))
    def dismissed(*_):
        Window.unbind(size=resize)
        if getattr(app,"follow_popup",None) is popup:
            del app.follow_popup
        if getattr(app,'follow_dialog_refresh',None) == refresh:
            del app.follow_dialog_refresh
    popup.bind(on_dismiss=dismissed)
    popup.open(); return popup
