"""Route Android 13+ system Back through the Python navigation handler."""


class AndroidBack:
    def __init__(self, dispatch, callback):
        self.dispatch, self.callback = dispatch, callback
        self.listener = self.dispatcher = None
        self.active = False

    def start(self):
        from kivy.utils import platform
        if platform != 'android' or self.active:
            return
        from jnius import autoclass, PythonJavaClass, java_method
        if autoclass('android.os.Build$VERSION').SDK_INT < 33:
            return
        from android.runnable import run_on_ui_thread
        owner = self

        class Listener(PythonJavaClass):
            __javainterfaces__ = ['android/window/OnBackInvokedCallback']

            @java_method('()V')
            def onBackInvoked(self):
                owner.dispatch(lambda: owner.callback() if owner.active else None)

        self.listener = Listener()
        self.active = True

        @run_on_ui_thread
        def register():
            if not self.active:
                return
            activity = autoclass('org.kivy.android.PythonActivity').mActivity
            self.dispatcher = activity.getOnBackInvokedDispatcher()
            self.dispatcher.registerOnBackInvokedCallback(0, self.listener)

        register()

    def stop(self):
        self.active = False
        if self.dispatcher is None:
            return
        from android.runnable import run_on_ui_thread
        dispatcher, listener = self.dispatcher, self.listener
        self.dispatcher = None

        @run_on_ui_thread
        def unregister():
            dispatcher.unregisterOnBackInvokedCallback(listener)

        unregister()
