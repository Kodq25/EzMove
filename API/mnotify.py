"""Small MNotify BMS SMS client. SMS is disabled unless an API key is configured."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


class MNotifyError(RuntimeError):
    pass


class MNotifyClient:
    """Send one consented recipient at a time so every attempt is auditable.

    MNotify's Quick SMS API only sends local-country numbers. Ghana E.164
    numbers are converted to the local 0-prefixed form. Other destinations
    require an approved international template configured in MNotify.
    """
    def __init__(self, api_key=None, sender_id=None, base_url=None, international_template_id=None,
                 opener=urlopen):
        self.api_key = api_key if api_key is not None else os.environ.get('MNOTIFY_API_KEY', '')
        self.sender_id = sender_id if sender_id is not None else os.environ.get('MNOTIFY_SENDER_ID', 'EZMOVE')
        self.base_url = (base_url or os.environ.get('MNOTIFY_BASE_URL', 'https://api.mnotify.com/api')).rstrip('/')
        self.international_template_id = (international_template_id if international_template_id is not None
                                         else os.environ.get('MNOTIFY_INTL_TEMPLATE_ID', ''))
        self.opener = opener

    @staticmethod
    def _phone(phone):
        if not isinstance(phone, str) or not phone.startswith('+') or not phone[1:].isdigit():
            raise MNotifyError('Phone number must be in E.164 format')
        digits = phone[1:]
        if len(digits) < 8 or len(digits) > 15 or digits.startswith('0'):
            raise MNotifyError('Phone number must be in E.164 format')
        if digits.startswith('233') and len(digits) == 12:
            return 'local', '0' + digits[3:]
        return 'international', digits

    def send_sms(self, phone, message):
        if not self.api_key:
            raise MNotifyError('MNotify is not configured')
        if not isinstance(message, str) or not message.strip() or len(message) > 480:
            raise MNotifyError('SMS message is empty or too long')
        kind, recipient = self._phone(phone)
        if kind == 'local':
            if not self.sender_id or len(self.sender_id) > 11:
                raise MNotifyError('MNOTIFY_SENDER_ID must be 1 to 11 characters')
            endpoint = self.base_url + '/sms/quick?' + urlencode({'key': self.api_key})
            payload = {'recipient': [recipient], 'sender': self.sender_id, 'message': message,
                       'is_schedule': False, 'schedule_date': ''}
        else:
            if not self.international_template_id:
                raise MNotifyError('International SMS needs an approved MNotify template')
            endpoint = self.base_url + '/template/send/' + quote(self.international_template_id, safe='') + '?' + urlencode({'key': self.api_key})
            payload = {'recipient': [recipient], 'value': message}
        request = Request(endpoint, data=json.dumps(payload).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'Accept': 'application/json'}, method='POST')
        try:
            with self.opener(request, timeout=12) as response:
                data = json.loads(response.read(262145))
        except HTTPError as error:
            raise MNotifyError(f'MNotify returned HTTP {error.code}') from None
        except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
            raise MNotifyError('MNotify request failed') from None
        if not isinstance(data, dict) or str(data.get('status', '')).lower() != 'success':
            raise MNotifyError('MNotify did not accept the SMS')
        summary = data.get('summary') if isinstance(data.get('summary'), dict) else {}
        message_id = summary.get('_id') or summary.get('message_id')
        return {'message_id': str(message_id) if message_id is not None else None,
                'status': 'sent', 'response': data}

    def send_bulk_sms(self, phones, message):
        results = []
        for phone in phones:
            try:
                results.append({'phone': phone, **self.send_sms(phone, message)})
            except MNotifyError as error:
                results.append({'phone': phone, 'status': 'failed', 'error': str(error)})
        return results
