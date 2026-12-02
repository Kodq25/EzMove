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
from .location_controls import LocateButton

BG = (.114, .133, .157, 1)
SURFACE = (.141, .169, .204, 1)
EDGE = (.23, .28, .33, 1)
INK = (.94, .95, .97, 1)
MUTED = (.67, .71, .76, 1)
BLUE = (.145, .388, .922, 1)
CYAN = (.35, .87, .96, 1)
RED = (1, .59, .59, 1)


def rounded(widget, fill, edge=EDGE, radius=12):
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


def text(value, size=14, color=MUTED, bold=False):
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
        self.color = RED if self.style == 'danger' else INK


class DialogField(TextInput):
    def __init__(self, **kwargs):
        super().__init__(font_name=FONT, font_size='14sp', multiline=False,
                         size_hint_y=None, height=dp(50), padding=[dp(14), dp(15)],
                         background_normal='', background_active='',
                         background_color=(0, 0, 0, 0), foreground_color=INK,
                         hint_text_color=MUTED, cursor_color=CYAN, **kwargs)
        rounded(self, SURFACE)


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


def show_follow(app):
    session = app.follow_session
    popup = ModalView(size_hint=(None, None), background='', background_color=(0,0,0,0),
                      overlay_color=(0,0,0,.55), auto_dismiss=False)
    root = BoxLayout(orientation='vertical', spacing=dp(18), padding=dp(24))
    rounded(root, BG, radius=24)
    popup.add_widget(root)
    root.add_widget(text('Follow Me', 22, INK, True))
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
    rounded(status_box, (.12,.21,.25,1), (.12,.21,.25,1), 10)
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
    state = {'signature':None, 'minutes':None, 'link_minutes':None, 'entry':''}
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
        signature = (session.role,session.key,session.expires,
                     tuple((f['id'],f['connected']) for f in session.followers),
                     link and (link['session_id'],link['pin']),getattr(session,'can_generate_link',False))
        if signature == state['signature']:
            update_buttons(); return
        state['signature'] = signature
        body.clear_widgets(); guarded.clear()
        if session.role == 'host':
            body.add_widget(text('Sharing your location while this app is open.\nOnly give this key to people you trust.'))
            body.add_widget(DialogField(text=session.key or '',readonly=True))
            body.add_widget(text('Expires at '+datetime.fromtimestamp(session.expires).strftime('%H:%M'),12))
            row(action('Copy',lambda:copy(session.key or '', 'Key copied. Send it only to someone you trust.')),
                action('Share',lambda:send('Follow me in EzMove. Session key: '+session.key,'Share session key'),'primary'))
            body.add_widget(text('Revoking a follower also replaces the sharing key.',12))
            for index,follower in enumerate(session.followers,1):
                row(text(f"Follower {index} · {'connected' if follower['connected'] else 'disconnected'}",12),
                    action('Revoke',lambda uid=follower['id']:session.revoke(uid),'danger'))
            # Stopping remains available during an in-flight network request.
            body.add_widget(DialogAction('Stop Sharing',session.stop,'danger'))
        elif session.role == 'follower':
            body.add_widget(text('Following the green target marker. Your position is blue.'))
            body.add_widget(text('Route and arrival estimates update as the target moves. Sharing pauses in the background.'))
            body.add_widget(text('Session expires at '+datetime.fromtimestamp(session.expires).strftime('%H:%M'),12))
            body.add_widget(DialogAction('Stop Following',session.stop,'danger'))
        else:
            body.add_widget(text('Let someone follow your location, or enter their key to follow them.'))
            choose_duration('minutes')
            body.add_widget(text('Generate a key to share your live location with key holders for the selected time. Updates pause when this app is in the background.',12))
            body.add_widget(action('Generate Key',lambda:session.generate(state['minutes']),'primary',
                                   lambda:state['minutes'] is not None and not getattr(session,'pending_stop',None)))
            body.add_widget(text('Have a sharing key?',14,INK,True))
            entry = DialogField(text=state['entry'],hint_text='Enter session key')
            entry.bind(text=lambda w,v: (state.update(entry=v), update_buttons()))
            body.add_widget(entry)
            body.add_widget(action('Enter Key / Follow',lambda:session.join(state['entry']),
                                   enabled=lambda:bool(state['entry'].strip()) and not getattr(session,'pending_stop',None)))
        if getattr(session,'link_client',None):
            body.add_widget(text('Destination link sharing',16,INK,True))
            if link:
                body.add_widget(text('PIN: '+link['pin'],16,INK,True))
                body.add_widget(DialogField(text=link['link'],readonly=True))
                body.add_widget(text('Expires at '+datetime.fromtimestamp(link['expires_at']).strftime('%H:%M'),12))
                row(action('Copy Link',lambda:copy(link['link'],'Link copied.')),
                    action('Copy PIN',lambda:copy(link['pin'],'PIN copied.')))
                body.add_widget(action('Share Link + PIN',lambda:send('Follow my route in EzMove: '+link['link']+' PIN: '+link['pin'],'Share destination link'),'primary'))
                body.add_widget(text('Anyone with this link and PIN can see your location and destination until you stop sharing or it expires.',12))
                body.add_widget(DialogAction('Stop Link Sharing',session.stop_link,'danger'))
            else:
                body.add_widget(text('Share your active route destination with someone using a browser.'))
                choose_duration('link_minutes')
                body.add_widget(text('Generating a link shares your live location and destination with anyone who has the link and PIN for the chosen time.',12))
                body.add_widget(action('Generate Destination Link',lambda:session.generate_link(state['link_minutes']),'primary',
                    lambda:state['link_minutes'] is not None and session.can_generate_link))
                if not session.can_generate_link:
                    body.add_widget(text('Start a route to enable destination link sharing.',12))
        update_buttons(); resize()
    if session:
        app.follow_dialog_refresh = refresh; refresh()
    else:
        body.add_widget(text('Live sharing is not configured on this build. Center and normal navigation still work.'))
    def dismissed(*_):
        Window.unbind(size=resize)
        if getattr(app,'follow_dialog_refresh',None) == refresh:
            del app.follow_dialog_refresh
    popup.bind(on_dismiss=dismissed)
    popup.open(); return popup
