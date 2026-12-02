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
    def share_link():
        link=getattr(session,'link_session',None)
        if not link: return
        text='Follow my route in EzMove: '+link['link']+' Code: '+link['pin']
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
            Clipboard.copy(text);status.text='Web link and 4-digit code copied.'
    def refresh():
        status.text=session.status
        link=getattr(session,'link_session',None)
        signature=(link and (link['session_id'],link['pin']),
                   getattr(session,'can_generate_link',False),session.busy,session.role)
        if signature==state['signature']: return
        state['signature']=signature
        body.clear_widgets()
        body.add_widget(label('Generate a 4-digit code, then enter it on the EzMove web app to view this route. Share your live location only with people you trust.',104))
        if link:
            from datetime import datetime
            body.add_widget(label('Your 4-digit Follow Me code',34))
            body.add_widget(label(link['pin'],72))
            url=Field(text=link['link'],readonly=True,multiline=False,size_hint_y=None,height=dp(48))
            body.add_widget(url)
            body.add_widget(label('Anyone with this code can see your live location until it expires or you stop sharing.',66))
            body.add_widget(label('Expires at '+datetime.fromtimestamp(link['expires_at']).strftime('%H:%M'),28))
            row=BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(10))
            row.add_widget(button('Copy Code',lambda:Clipboard.copy(link['pin'])))
            row.add_widget(button('Share Code',share_link));body.add_widget(row)
            body.add_widget(button('Stop Sharing',session.stop_link))
        else:
            body.add_widget(label('Start an active navigation route before creating a web code.',54))
            body.add_widget(label('By creating a code, you agree to share your live location and destination with anyone who enters it on the web app, until you stop sharing or it expires.',88))
            duration=Spinner(text='30 minutes',values=('5 minutes','15 minutes','30 minutes','60 minutes','120 minutes'),size_hint_y=None,height=dp(44))
            body.add_widget(duration)
            generate=button('Generate 4-digit Code',lambda:session.generate_link(int(duration.text.split()[0])))
            generate.disabled=not session.can_generate_link
            body.add_widget(generate)
            if session.role:
                body.add_widget(button('Stop Existing Mobile Session',session.stop))
    app.follow_dialog_refresh=refresh
    def dismissed(*_):
        if getattr(app,'follow_dialog_refresh',None)==refresh:
            del app.follow_dialog_refresh
    popup.bind(on_dismiss=dismissed)
    refresh();popup.open()
    return popup
