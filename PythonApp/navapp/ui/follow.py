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
    def share_link():
        link=getattr(session,'link_session',None)
        if not link: return
        text='Follow my route in EzMove: '+link['link']+' PIN: '+link['pin']
        if platform=='android':
            from android.runnable import run_on_ui_thread
            from jnius import autoclass
            @run_on_ui_thread
            def launch():
                Intent=autoclass('android.content.Intent')
                intent=Intent(Intent.ACTION_SEND);intent.setType('text/plain')
                intent.putExtra(Intent.EXTRA_TEXT,text)
                autoclass('org.kivy.android.PythonActivity').mActivity.startActivity(
                    Intent.createChooser(intent,'Share destination link'))
            launch()
        else:
            Clipboard.copy(text);status.text='Link and PIN copied.'
    def refresh():
        status.text=session.status
        link=getattr(session,'link_session',None)
        signature=(session.role,session.key,tuple((f['id'],f['connected']) for f in session.followers),
                   link and (link['session_id'],link['pin']),getattr(session,'can_generate_link',False))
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
        if getattr(session,'link_client',None):
            body.add_widget(label('Destination link sharing',34))
            if link:
                from datetime import datetime
                destination=link['destination']
                body.add_widget(label('PIN: '+link['pin'],52))
                url=Field(text=link['link'],readonly=True,multiline=False,size_hint_y=None,height=dp(48))
                body.add_widget(url)
                body.add_widget(label('Destination: %.5f, %.5f' %
                    (destination['latitude'],destination['longitude']),32))
                body.add_widget(label('Expires at '+datetime.fromtimestamp(link['expires_at']).strftime('%H:%M'),28))
                row=BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(10))
                row.add_widget(button('Copy Link',lambda:Clipboard.copy(link['link'])))
                row.add_widget(button('Copy PIN',lambda:Clipboard.copy(link['pin'])))
                row.add_widget(button('Share Link + PIN',share_link));body.add_widget(row)
                body.add_widget(label('Anyone with this link and PIN can see your live location until you stop sharing.',74))
                body.add_widget(button('Stop Link Sharing',session.stop_link))
            else:
                body.add_widget(label('Creates a link for your current active route destination.',54))
                body.add_widget(label('By creating a link, you agree to share your live location and destination with anyone who has the link and PIN, until you stop sharing or it expires.',88))
                duration=Spinner(text='30 minutes',values=('5 minutes','15 minutes','30 minutes','60 minutes','120 minutes'),size_hint_y=None,height=dp(44))
                body.add_widget(duration)
                generate=button('Generate Destination Link',lambda:session.generate_link(int(duration.text.split()[0])))
                generate.disabled=not session.can_generate_link
                body.add_widget(generate)
    app.follow_dialog_refresh=refresh
    def dismissed(*_):
        if getattr(app,'follow_dialog_refresh',None)==refresh:
            del app.follow_dialog_refresh
    popup.bind(on_dismiss=dismissed)
    refresh();popup.open()
    return popup
