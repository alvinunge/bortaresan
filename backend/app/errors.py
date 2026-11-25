class ServiceError(Exception):
    """Domain error carrying an HTTP-style status code; raised by services, mapped in main."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
