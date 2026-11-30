"""Follow Me controls: explicit consent, key exchange and session management."""
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.core.clipboard import Clipboard
from kivy.utils import platform
from .components import button, label, Field, NeutralAction
from .location_controls import LocateButton


class CenterButton(LocateButton):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.text='Center'
        self.font_size='12sp'


def show_follow(app):
    session=app.follow_session
    root=BoxLayout(orientation='vertical',spacing=dp(10),padding=dp(12))
    scroll=ScrollView()
    body=BoxLayout(orientation='vertical',spacing=dp(10),size_hint_y=None)
    body.bind(minimum_height=body.setter('height'))
    scroll.add_widget(body);root.add_widget(scroll)
    popup=Popup(title='Follow Me',content=root,size_hint=(.94,.88))
    root.add_widget(button('Close',popup.dismiss))
    if not session:
        body.add_widget(label('Live sharing is not available on this build yet. No location is being shared. Center and normal navigation still work.',110))
        popup.open();return popup
    state={'signature':None}
    status=label(session.status,60)
    root.add_widget(status,index=1)
    def share():
        if not session.key: return
        if platform=='android':
            from android.runnable import run_on_ui_thread
            from jnius import autoclass
            key=session.key
            @run_on_ui_thread
            def launch():
                Intent=autoclass('android.content.Intent')
                intent=Intent(Intent.ACTION_SEND)
                intent.setType('text/plain')
                intent.putExtra(Intent.EXTRA_TEXT,'Follow me in EzMove. Session key: '+key)
                autoclass('org.kivy.android.PythonActivity').mActivity.startActivity(Intent.createChooser(intent,'Share session key'))
            launch()
        else:
            Clipboard.copy(session.key)
            status.text='Key copied. Send it only to someone you trust.'
    def refresh():
        status.text=session.status
        signature=(session.role,session.key,tuple((f['id'],f['connected']) for f in session.followers))
        if signature==state['signature']: return
        state['signature']=signature
        body.clear_widgets()
        if session.role=='host':
            body.add_widget(label('Sharing your location while this app is open. Only give this key to people you trust.',76))
            key=Field(text=session.key or '',readonly=True,multiline=False,size_hint_y=None,height=dp(48))
            body.add_widget(key)
            from datetime import datetime
            body.add_widget(label('Expires at '+datetime.fromtimestamp(session.expires).strftime('%H:%M'),28))
            row=BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(10))
            row.add_widget(button('Copy',lambda:Clipboard.copy(session.key or '')))
            row.add_widget(button('Share',share));body.add_widget(row)
            body.add_widget(label('Revoking a follower also replaces the sharing key.',52))
            for index,follower in enumerate(session.followers,1):
                text=f"Follower {index} · {'connected' if follower['connected'] else 'disconnected'}"
                row=BoxLayout(size_hint_y=None,height=dp(48))
                row.add_widget(label(text,48))
                row.add_widget(button('Revoke',lambda uid=follower['id']:session.revoke(uid),size_hint_x=.4))
                body.add_widget(row)
            body.add_widget(button('Stop Sharing',session.stop))
        elif session.role=='follower':
            body.add_widget(label('Following the green target marker. Your position is blue. Route and ETA update as the target moves.',100))
            body.add_widget(label('Driving route estimates; no spoken turn instructions. Location sharing pauses in the background.',80))
            body.add_widget(button('Stop Following',session.stop))
        else:
            body.add_widget(label('Generate a key to let someone follow you, or enter their key to follow them.',76))
            duration=Spinner(text='30 minutes',values=('15 minutes','30 minutes','60 minutes'),size_hint_y=None,height=dp(44))
            body.add_widget(duration)
            body.add_widget(label('By tapping Generate Key, you agree to share your live location with key holders until you stop or the session expires. Updates pause in the background.',116))
            body.add_widget(button('Generate Key',lambda:session.generate(int(duration.text.split()[0]))))
            entry=Field(hint_text='Enter session key',multiline=False,size_hint_y=None,height=dp(48))
            body.add_widget(entry)
            body.add_widget(button('Enter Key / Follow',lambda:session.join(entry.text)))
    app.follow_dialog_refresh=refresh
    def dismissed(*_):
        if getattr(app,'follow_dialog_refresh',None)==refresh:
            del app.follow_dialog_refresh
    popup.bind(on_dismiss=dismissed)
    refresh();popup.open()
    return popup
