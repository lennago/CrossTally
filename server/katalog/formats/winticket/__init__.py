"""WinTICKET by Compeso: the inventory management system of the cinemas.

'adapter' is the format the register knows. The other modules read and
convert the article stock list behind it.
"""

from .adapter import WinTicket

__all__ = ["WinTicket"]
