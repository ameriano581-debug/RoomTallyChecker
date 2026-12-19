"""Technical log. Never writes guest names - only counts, room numbers and error types."""
import logging, os, sys

def _base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_logger():
    lg = logging.getLogger('room_tally')
    if lg.handlers:
        return lg
    lg.setLevel(logging.INFO)
    try:
        d = os.path.join(_base_dir(), 'logs')
        os.makedirs(d, exist_ok=True)
        h = logging.FileHandler(os.path.join(d, 'room_tally.log'), encoding='utf-8')
    except OSError:
        h = logging.NullHandler()
    h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    lg.addHandler(h)
    return lg
