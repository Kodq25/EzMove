"""Circle safety, emergency alert, and local business pin controls."""
from datetime import datetime

from kivy.core.clipboard import Clipboard
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.checkbox import CheckBox
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner

from .components import Field, NeutralAction, button, label


def _share(text, status):
    try:
        from kivy.utils import platform
        if platform == 'android':
            from android.runnable import run_on_ui_thread
            from jnius import autoclass
            @run_on_ui_thread
            def launch():
                Intent = autoclass('android.content.Intent')
                intent = Intent(Intent.ACTION_SEND); intent.setType('text/plain')
                intent.putExtra(Intent.EXTRA_TEXT, text)
                autoclass('org.kivy.android.PythonActivity').mActivity.startActivity(
                    Intent.createChooser(intent, 'Share EzMove circle'))
            launch()
            return
    except Exception:
        pass
    Clipboard.copy(text)
    status.text = 'Copied. Share it only with people you trust.'


def show_sos_received(app, event):
    root = BoxLayout(orientation='vertical', spacing=dp(10), padding=dp(16))
    root.add_widget(label('Someone in your circle sent an SOS.', 48))
    root.add_widget(label(f"From: {event.get('device_name','Circle member')}\nMessage: {event.get('message','I need help')}\nLocation accuracy: {event.get('accuracy','unknown')} m", 88))
    if event.get('latitude') is not None and event.get('longitude') is not None:
        root.add_widget(button('Navigate to their last location', lambda: _navigate_to_sos(app,event)))
    popup = Popup(title='Circle SOS', content=root, size_hint=(.92,.52), auto_dismiss=False)
    root.add_widget(button('Acknowledge alert', lambda: _acknowledge(app,event,popup)))
    root.add_widget(button('Close',popup.dismiss))
    popup.open()
    return popup


def _navigate_to_sos(app, event):
    from ..models import Point
    if not app.vm.location:
        app.set_message('Waiting for your location before starting a route.')
        return
    app.vm.request_route(app.vm.location.point, Point(event['latitude'],event['longitude']))
    app.show('map')


def _acknowledge(app,event,popup):
    manager=app.circle_manager
    if manager:
        manager.acknowledge_sos(event['id'],callback=lambda _result:app.set_message('SOS acknowledged.'))
    popup.dismiss()


def show_circle(app):
    manager=getattr(app,'circle_manager',None)
    root=BoxLayout(orientation='vertical',spacing=dp(8),padding=dp(12))
    body=BoxLayout(orientation='vertical',spacing=dp(9),size_hint_y=None)
    body.bind(minimum_height=body.setter('height'))
    scroll=ScrollView();scroll.add_widget(body);root.add_widget(scroll)
    popup=Popup(title='Circle safety',content=root,size_hint=(.96,.92))
    status=label('',40);root.add_widget(status)
    root.add_widget(button('Close',popup.dismiss))
    if not manager:
        body.add_widget(label('Circle safety is unavailable. Add circles_api_url to the private app config and deploy the FastAPI service.',88))
        popup.open();return popup

    circle_spinner=Spinner(text='Choose a circle',values=(),size_hint_y=None,height=dp(46))
    body.add_widget(label('Your circles',28));body.add_widget(circle_spinner)
    circle_info=label('',62);body.add_widget(circle_info)
    state={'rendering':False,'sos_events':[],'shown_sos':set()}

    def update_circles():
        manager.circles=app.store.circle_memberships()
        values=tuple(f"{item.get('name','Circle')} · {item['circle_id'][-6:]}" for item in manager.circles)
        circle_spinner.values=values
        active=manager.active_circle
        circle_spinner.text=(f"{active.get('name','Circle')} · {active['circle_id'][-6:]}" if active else 'Choose a circle')
        if active:
            circle_info.text=f"Circle ID: {active['circle_id']}\nCircle PIN: {active.get('pin','Enter the PIN shared with you')}"
        else:
            circle_info.text='The circle ID and PIN are needed for others to join.'

    def refresh_views():
        active=manager.active_circle
        if not active:return
        manager.get_members(callback=render_members,error=lambda error:set_status(str(error)))
        manager.get_trips(callback=render_trips)
        manager.get_active_sos(callback=render_sos)

    def choose_circle(text):
        if state['rendering']:return
        item=next((entry for entry in manager.circles if text.endswith(entry['circle_id'][-6:])),None)
        if item:
            try:manager.select_circle(item['circle_id']);update_circles();refresh_views()
            except Exception as error:set_status(str(error))
    circle_spinner.bind(text=lambda _obj,value:choose_circle(value))

    def set_status(message):
        status.text=message

    def show_created(item):
        update_circles()
        set_status('Circle created. The PIN is needed to join from another device.')
        circle_info.text=f"Circle ID: {item['circle_id']}\nPIN: {item['pin']}\nLink: {item.get('link','')}"
        refresh_views()

    def show_joined(item):
        update_circles();set_status('Joined the circle.');refresh_views()

    body.add_widget(label('Create a circle',32))
    name=Field(hint_text='Circle name, for example Family',multiline=False,size_hint_y=None,height=dp(46))
    body.add_widget(name)
    ttl=Spinner(text='24 hours',values=('1 hour','6 hours','24 hours','3 days','7 days'),size_hint_y=None,height=dp(44))
    body.add_widget(ttl)
    device_name=Field(hint_text='Your display name (optional)',multiline=False,size_hint_y=None,height=dp(46))
    body.add_widget(device_name)
    create_phone=Field(hint_text='Phone for optional SMS, e.g. +233501234567',multiline=False,size_hint_y=None,height=dp(46))
    body.add_widget(create_phone)
    opt_row=BoxLayout(size_hint_y=None,height=dp(40),spacing=dp(8))
    create_opt=CheckBox(size_hint_x=None,width=dp(42));opt_row.add_widget(create_opt)
    opt_row.add_widget(label('I agree to receive circle alerts by SMS. My number is stored only if checked.',44));body.add_widget(opt_row)
    body.add_widget(button('Create circle',lambda:manager.create_circle(name.text.strip(),
        int(ttl.text.split()[0])*({'hour':60,'hours':60,'day':1440,'days':1440}[ttl.text.split()[1]]),
        device_name.text.strip() or 'Circle creator',create_phone.text.strip() or None,create_opt.active,
        callback=show_created,error=lambda error:set_status(str(error)))))

    body.add_widget(label('Join a circle',32))
    circle_id=Field(hint_text='Circle ID',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(circle_id)
    pin=Field(hint_text='4-digit circle PIN',multiline=False,input_filter='int',size_hint_y=None,height=dp(46));body.add_widget(pin)
    join_name=Field(hint_text='Your display name (optional)',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(join_name)
    join_phone=Field(hint_text='Phone for optional SMS, e.g. +233501234567',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(join_phone)
    join_row=BoxLayout(size_hint_y=None,height=dp(40),spacing=dp(8))
    join_opt=CheckBox(size_hint_x=None,width=dp(42));join_row.add_widget(join_opt)
    join_row.add_widget(label('I agree to receive circle alerts by SMS. SMS may be delayed.',44));body.add_widget(join_row)
    body.add_widget(button('Join circle',lambda:manager.join_circle(circle_id.text,pin.text,
        join_name.text.strip() or 'Circle member',join_phone.text.strip() or None,join_opt.active,
        callback=show_joined,error=lambda error:set_status(str(error)))))

    body.add_widget(label('Circle members',32))
    members_box=BoxLayout(orientation='vertical',size_hint_y=None,spacing=dp(3));members_box.bind(minimum_height=members_box.setter('height'));body.add_widget(members_box)
    def render_members(data):
        members_box.clear_widgets()
        for member in data.get('members',[]):
            label_text=member.get('device_name') or 'Circle member'
            seen=member.get('last_seen_at')
            recent=seen and time_recent(seen)
            badges=(' · online' if recent else '')+(' · SMS' if member['sms_opt_in'] else '')
            members_box.add_widget(label(label_text+badges,28))

    body.add_widget(label('Trip check-in',32))
    trip_status=label('Start a route first, then choose Start check-in.',40);body.add_widget(trip_status)
    def start_trip():
        if not app.vm.route or not app.vm.destination or app.vm.preview:
            set_status('Start navigation before enabling a trip check-in.');return
        manager.start_trip(app.vm.destination,app.destination_input.text.strip() or 'Destination',
            callback=lambda result:(set_status('Trip check-in is active.'),set_trip_status(result)),
            error=lambda error:set_status(str(error)))
    body.add_widget(button('Start trip check-in',start_trip))
    body.add_widget(button('Refresh circle status',refresh_views))
    trips_box=BoxLayout(orientation='vertical',size_hint_y=None,spacing=dp(3));trips_box.bind(minimum_height=trips_box.setter('height'));body.add_widget(trips_box)
    def render_trips(data):
        trips_box.clear_widgets()
        for trip in data.get('trips',[]):
            trips_box.add_widget(label(f"{trip['device_name']}: {trip['destination']['label']} · {trip['status']}",32))
        if manager.active_trip:
            trips_box.add_widget(button('Stop trip check-in',lambda:manager.cancel_trip(
                callback=lambda _result:(set_status('Trip check-in stopped.'),refresh_views()),
                error=lambda error:set_status(str(error)))))

    body.add_widget(label('Active SOS alerts',32))
    sos_box=BoxLayout(orientation='vertical',size_hint_y=None,spacing=dp(3));sos_box.bind(minimum_height=sos_box.setter('height'));body.add_widget(sos_box)
    def render_sos(result):
        state['sos_events']=result.get('events',[]);sos_box.clear_widgets()
        for event in state['sos_events']:
            if (event.get('device_id')!=manager.device_id and event['id'] not in state['shown_sos']
                    and not event.get('acknowledged_at')):
                state['shown_sos'].add(event['id'])
                show_sos_received(app,event)
            row=BoxLayout(size_hint_y=None,height=dp(46),spacing=dp(6))
            row.add_widget(label(f"SOS: {event['device_name']} · {event['message']}",46))
            row.add_widget(button('Acknowledge',lambda event=event:manager.acknowledge_sos(event['id'],
                callback=lambda _result:refresh_views(),error=lambda error:set_status(str(error))),size_hint_x=.4))
            sos_box.add_widget(row)
    body.add_widget(label('SOS shares your current location with circle members. SMS goes only to members who opted in. If someone is in immediate danger, contact local emergency services too; SMS may be delayed.',78))
    body.add_widget(label('Sponsored local businesses',32))
    body.add_widget(label('Business owners can claim a pin and later manage it with their one-time claim PIN.',52))
    claim_name=Field(hint_text='Business name',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(claim_name)
    claim_email=Field(hint_text='Contact email',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(claim_email)
    claim_category=Field(hint_text='Category, for example cafe',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(claim_category)
    claim_lat=Field(hint_text='Latitude',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(claim_lat)
    claim_lon=Field(hint_text='Longitude',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(claim_lon)
    body.add_widget(button('Use current location for pin',lambda:fill_pin_location(app,claim_lat,claim_lon)))
    claim_state={'pin_id':None,'claim_pin':None}
    def claimed(result):
        claim_state['pin_id']=result['pin_id'];claim_state['claim_pin']=result['claim_pin']
        set_status('Business pin claimed. Save the claim PIN; it is shown once.')
        info=Popup(title='Business claim PIN',content=label(
            f"Pin ID: {result['pin_id']}\nClaim PIN: {result['claim_pin']}\nManagement link: {result['manage_link']}\nKeep the claim PIN private.",120),size_hint=(.9,.42))
        info.open()
    body.add_widget(button('Claim business pin',lambda:claim_business(manager,claim_name,claim_email,
        claim_category,claim_lat,claim_lon,claimed,lambda error:set_status(str(error)))))
    manage_id=Field(hint_text='Pin ID to manage',multiline=False,size_hint_y=None,height=dp(46));body.add_widget(manage_id)
    manage_pin=Field(hint_text='4-digit claim PIN',multiline=False,input_filter='int',size_hint_y=None,height=dp(46));body.add_widget(manage_pin)
    deactivate=CheckBox(size_hint_x=None,width=dp(42));active_row=BoxLayout(size_hint_y=None,height=dp(40));active_row.add_widget(deactivate);active_row.add_widget(label('Deactivate this sponsored pin',38));body.add_widget(active_row)
    body.add_widget(button('Update business pin status',lambda:manager.manage_pin(manage_id.text.strip(),
        {'claim_pin':manage_pin.text,'is_active':not deactivate.active},
        callback=lambda _result:set_status('Business pin updated.'),error=lambda error:set_status(str(error)))))

    def set_trip_status(_result):
        trip_status.text='Trip check-in is active. Arrival and stopped alerts run while the trip is active.'

    def confirm_sos():
        if not manager.active_circle:
            set_status('Choose or join a circle before sending SOS.');return
        if not app.vm.location:
            set_status('Waiting for a GPS location before sending SOS.');return
        confirm_root=BoxLayout(orientation='vertical',spacing=dp(10),padding=dp(14))
        confirm_root.add_widget(label('This sends your last GPS position and message to everyone in this circle. SMS alerts go only to members who opted in. SMS may be delayed.',86))
        message=Field(text='I need help',multiline=False,size_hint_y=None,height=dp(46));confirm_root.add_widget(message)
        confirm=Popup(title='Confirm emergency SOS',content=confirm_root,size_hint=(.92,.4),auto_dismiss=False)
        def send():
            fix=app.vm.location
            manager.send_sos(fix.point.latitude,fix.point.longitude,fix.accuracy,message.text.strip() or 'I need help',
                callback=lambda result:set_status(result.get('message','SOS sent to circle members.')),
                error=lambda error:set_status(str(error)))
            confirm.dismiss()
        confirm_root.add_widget(button('Confirm and send SOS',send))
        confirm_root.add_widget(button('Cancel',confirm.dismiss));confirm.open()

    sos=button('SEND SOS',confirm_sos,size_hint_y=None,height=dp(58));sos.tint.rgba=(.78,.08,.12,1);body.add_widget(sos)

    def circle_event(event=None):
        if event and event.get('type')=='sos':
            if (not event.get('acknowledged_at') and event.get('device_id')!=manager.device_id
                    and event.get('id') not in state['shown_sos']):
                state['shown_sos'].add(event.get('id'))
                app.dispatch_ui(lambda:show_sos_received(app,event))
            set_status(f"SOS alert from {event.get('device_name','Circle member')}")
        elif event and event.get('type')=='sos_delivery_failed':
            set_status(event.get('message','SOS was not sent. Check connection and try again.'))
        elif event and event.get('type')=='trip_arrived':
            set_status(f"{event.get('device_name','Member')} arrived at {event.get('destination_label','their destination')}.")
        elif event and event.get('type')=='trip_stalled':
            set_status(f"{event.get('device_name','Member')} has been stationary for 20 minutes.")
        elif event and event.get('type')=='off_route':
            set_status(f"{event.get('device_name','Member')} may be off route.")
        refresh_views()
    manager.changed=circle_event
    popup.bind(on_dismiss=lambda *_:setattr(manager,'changed',app.circle_changed))
    update_circles()
    refresh_views()
    popup.open()
    return popup


def time_recent(stamp):
    import time
    return time.time()-stamp < 90


def fill_pin_location(app,latitude,longitude):
    if not app.vm.location:
        app.set_message('Wait for GPS before using the current location.')
        return
    latitude.text=f'{app.vm.location.point.latitude:.6f}'
    longitude.text=f'{app.vm.location.point.longitude:.6f}'


def claim_business(manager,name,email,category,latitude,longitude,success,failure):
    try:
        details={'business_name':name.text.strip(),'contact_email':email.text.strip(),
            'latitude':float(latitude.text),'longitude':float(longitude.text),
            'category':category.text.strip() or None,'label':name.text.strip() or None,'detour_seconds':180}
        manager.claim_pin(details,callback=success,error=failure)
    except (TypeError,ValueError):
        failure(ValueError('Enter a business name, email, and valid latitude/longitude.'))
