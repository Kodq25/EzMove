"""Errors shared by Firebase transports and the Follow Me controller."""


class FollowError(RuntimeError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status
