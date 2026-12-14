"""What urllib raises when the server can't be reached or the connection breaks.

urllib wraps only a failure to *send* in URLError. Reading the answer
(getresponse(), response.read()) happens outside that wrapper, so
http.client's own errors come through unwrapped. RemoteDisconnected and
ConnectionResetError are OSErrors, but IncompleteRead (the connection cut
partway through the body) and BadStatusLine (something other than HTTP
answered) are not, so `except (URLError, OSError)` lets them past. Catch
NETWORK_ERRORS instead.
"""

import http.client
import urllib.error

NETWORK_ERRORS = (urllib.error.URLError, OSError, http.client.HTTPException)
