class FrameAncestorsMiddleware:
    """Only our own pages may put WorkHub in a frame (the side by side page does).
    Goes with X_FRAME_OPTIONS = "SAMEORIGIN"; nginx sends the same pair in production."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
        return response
