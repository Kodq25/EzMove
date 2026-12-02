"""Explicit graphical check of Follow Me controls; no Firebase or network calls."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.widget import Widget
from navapp.ui.follow import show_follow, DialogAction, DialogField, DurationChoice

class Check(App):
    failure=None
    def build(self):
        Window.size=(390,720)
        self.follow_session=SimpleNamespace(role=None,key=None,expires=2000000000,
            status='Not sharing',followers=[],busy=False,pending_stop=None,
            generate=Mock(),join=Mock(),stop=Mock(),revoke=Mock(),link_client=None,
            can_generate_link=True,link_session=None,generate_link=Mock(),stop_link=Mock())
        return Widget()
    def on_start(self):
        Clock.schedule_once(self.open_dialog,.5)
    def open_dialog(self,*_):
        self.popup=show_follow(self)
        Clock.schedule_once(self.initial,1.0)
    def buttons(self):
        return {w.text:w for w in self.popup.walk() if isinstance(w,DialogAction)}
    def initial(self,*_):
        try:
            self.popup.export_to_png(str(Path(__file__).resolve().parents[1]/'bin/follow-dialog-generate.png'))
            b=self.buttons();assert b['Generate 4-digit Code'].disabled
            b['60 min'].dispatch('on_release');assert not b['Generate 4-digit Code'].disabled
            b['Generate 4-digit Code'].dispatch('on_release');self.follow_session.generate_link.assert_called_once_with(60)
            self.follow_session.busy=True;self.follow_dialog_refresh();assert b['Generate 4-digit Code'].disabled
            self.follow_session.busy=False
            self.follow_session.link_session=dict(session_id='test',pin='1234',link='https://example.com/join',expires_at=2000000000)
            self.follow_session.status='Waiting for accurate GPS';self.follow_dialog_refresh()
            Clock.schedule_once(self.host,.5)
        except BaseException as e:self.finish(e)
    def host(self,*_):
        try:
            b=self.buttons();assert {'Copy Code','Share Code','Stop Sharing','Close'} <= b.keys()
            assert b['Stop Sharing'].style=='danger'
            self.popup.export_to_png(str(Path(__file__).resolve().parents[1]/'bin/follow-dialog-host.png'))
            b['Stop Sharing'].dispatch('on_release');self.follow_session.stop_link.assert_called_once()
            self.follow_session.link_session=None
            self.follow_session.can_generate_link=False;self.follow_dialog_refresh()
            assert self.buttons()['Generate 4-digit Code'].disabled
            self.follow_session.can_generate_link=True;self.follow_dialog_refresh()
            self.follow_session.pending_link_stop=True;self.follow_dialog_refresh()
            assert self.buttons()['Generate 4-digit Code'].disabled
            assert 'Generate Key' not in self.buttons()
            Window.size=(320,568)
            Clock.schedule_once(self.small,.5)
        except BaseException as e:self.finish(e)
    def small(self,*_):
        try:
            assert self.popup.width<=Window.width and self.popup.height<=Window.height
            assert not self.buttons()['Close'].disabled
            self.popup.export_to_png(str(Path(__file__).resolve().parents[1]/'bin/follow-dialog-small.png'))
            self.popup.dismiss();assert not hasattr(self,'follow_dialog_refresh')
            print('FOLLOW_UI_OK: duration selection, callbacks, busy state, PIN actions, active route requirement, pending stop, small screen, cleanup')
            self.finish()
        except BaseException as e:self.finish(e)
    def finish(self,error=None):
        self.failure=error
        if error:
            import traceback;traceback.print_exception(error)
        self.stop()

if __name__=='__main__':
    app=Check();app.run()
    if app.failure:raise SystemExit(1)
