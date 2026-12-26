from gunicorn.glogging import Logger


class QuerylessLogger(Logger):
    def exception(self, msg, *args, **kwargs):
        """
        Args:
            msg: the text of the line.
            args: its values, a request target loses its query string.
            kwargs: the options of ``logging.Logger.exception``.
        """
        super().exception(msg, *(str(arg).partition("?")[0] for arg in args), **kwargs)
