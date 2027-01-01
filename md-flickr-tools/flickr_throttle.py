"""
flickr_throttle.py
------------------
Shared pacing for the Flickr download scripts. Every request to Flickr, API or
image file, goes through polite().

The pacing is per running script, so run one download script at a time.
"""

import re
import time

MIN_INTERVAL = 1.1                   # seconds between requests: under 3600/hour
BACKOFF      = [60, 120, 300, 600]   # pauses after "429 Too Many Requests"

# Match the status only: a photo ID in a URL can contain "429"
RATE_LIMITED = re.compile(r'Status code 429|429 Client Error')

_last_request = 0.0


def polite(call, *args, **kwargs):
    """Run a Flickr request, evenly spaced, retrying on a 429."""
    global _last_request
    for pause in BACKOFF + [None]:
        time.sleep(max(0, _last_request + MIN_INTERVAL - time.monotonic()))
        _last_request = time.monotonic()
        try:
            return call(*args, **kwargs)
        except Exception as e:
            if not RATE_LIMITED.search(str(e)) or pause is None:
                raise
            print(f"    Flickr says too many requests. Waiting {pause // 60} min...")
            time.sleep(pause)
