import sys
import types
import unittest
from unittest.mock import Mock, patch
from navapp.android_geocoder import legacy_lookup
from navapp.models import Point

class LegacyGeocoderTests(unittest.TestCase):
    def test_old_android_resolves_name_using_locale(self):
        address=Mock()
        address.getLatitude.return_value=4.9
        address.getLongitude.return_value=-1.75
        addresses=Mock()
        addresses.size.return_value=1
        addresses.get.return_value=address
        provider=Mock()
        provider.isPresent.return_value=True
        provider.return_value.getFromLocationName.return_value=addresses
        locale=Mock()
        locale.getDefault.return_value='locale'
        activity=types.SimpleNamespace(mActivity='context')
        classes={'android.location.Geocoder':provider,'java.util.Locale':locale,
                 'org.kivy.android.PythonActivity':activity}
        with patch.dict(sys.modules,{'jnius':types.SimpleNamespace(autoclass=classes.__getitem__)}):
            self.assertEqual(legacy_lookup(None,'Test junction',1),Point(4.9,-1.75))
        provider.assert_called_once_with('context','locale')
        provider.return_value.getFromLocationName.assert_called_once_with('Test junction',1)
